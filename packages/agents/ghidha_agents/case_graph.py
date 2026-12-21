"""The Case graph: evidence intake → rules → regulation ‖ evidence gaps → draft ⇄ verify
→ human approval → (second sign-off) → signed record.

Patterns used (see docs/production-concepts.md):
- supervisor: deterministic code edges decide every step (no LLM supervisor)
- parallel: one parser per file via `Send`; regulation and evidence-gap agents in parallel
- reflection: draft → verify → redraft, at most two rounds
- human-in-the-loop: H1-H4 are LangGraph `interrupt()`s; a case resumes with
  `Command(resume=...)` on any replica because state lives in the checkpointer
- write-once outcome: the rules engine's assessment cannot be changed for the same
  evidence; a model never produces or edits it
"""

from __future__ import annotations

import hashlib
import json
import operator
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any, TypedDict

from ghidha_domain.budget import CASE_LIMITS, Budget
from ghidha_domain.rules_engine import CATALOG, PRECEDENCE, Reading, Shipment
from ghidha_ports.ports import ChatModel
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt
from pydantic import BaseModel, Field

from . import prompts
from .context_builder import ContextBuilder, Section
from .fallback import AllModelsFailed, Timeouts, call_with_fallback
from .harness import AgentHarness, AgentSpec
from .intake import (
    EvidenceFile,
    parse_document,
    parse_logger_csv,
    parse_manifest,
    parse_note,
)
from .long_term_memory import LongTermMemory, MemoryItem, MemoryRejected
from .resilience import Breakers
from .tools import ToolFailed, ToolRegistry

GRAPH_VERSION = "case-1.0.0"
CONFIDENCE_FLOOR = 0.8
MAX_ROUNDS = 2
OUTCOME_WORDS = {
    "accept": r"\b(accept(ed|able)?|release[sd]?)\b|قبول|الإفراج",
    "reject": r"\b(reject(ed)?|destroy|destruction)\b|رفض|إتلاف",
    "hold": r"\b(hold|detain(ed)?)\b|حجز|تعليق",
}


class OutcomeLocked(Exception):
    """Something tried to change the rules-engine outcome for the same evidence."""


def write_once(old: dict[str, Any] | None, new: dict[str, Any] | None) -> dict[str, Any] | None:
    if new is None:
        return old
    if old is None or old.get("evidence_hash") != new.get("evidence_hash"):
        return new
    if old.get("outcome") != new.get("outcome"):
        raise OutcomeLocked("assessment is write-once for the same evidence")
    return old


class CaseState(TypedDict, total=False):
    graph_version: str
    case_id: str
    tenant_id: str
    created_by: str
    files: list[dict[str, Any]]
    evidence: Annotated[list[dict[str, Any]], operator.add]
    evidence_counted: int
    facts: dict[str, Any]
    low_confidence: list[str]
    conflicts: list[str]
    assessment: Annotated[dict[str, Any], write_once]
    passages: list[dict[str, Any]]
    gaps: list[str]
    questions: list[str]
    h2_asked: bool
    draft: dict[str, Any]
    verdicts: Annotated[list[dict[str, Any]], operator.add]
    rounds: int
    reviewer_comment: str | None
    signoff_reasons: list[str]
    h3: dict[str, Any] | None
    h4: dict[str, Any] | None
    human_actions: Annotated[list[dict[str, Any]], operator.add]
    budget: dict[str, Any]
    trace: Annotated[list[dict[str, Any]], operator.add]
    stage: str
    final: dict[str, Any] | None


@dataclass
class CaseDeps:
    models: dict[str, ChatModel]
    tools: ToolRegistry
    breakers: Breakers = field(default_factory=Breakers)
    timeouts: Timeouts = field(default_factory=lambda: Timeouts(first_token_s=None, total_s=45))
    judge_threshold: float = 0.9
    harness: AgentHarness | None = None
    research_agent: bool = False  # let a bounded tool-using agent pick the regulations
    memory: LongTermMemory | None = None
    context_budget_tokens: int = 7000


class Selection(BaseModel):
    citation_key: str
    why: str = Field(max_length=300)


class ResearchResult(BaseModel):
    selected: list[Selection] = Field(max_length=4)


RESEARCH_SPEC = AgentSpec(
    name="regulation",
    instructions=(
        "You are the regulation research agent for a GCC cold-chain shipment review. Find the legal "
        "requirements that apply to this product in this jurisdiction: storage temperature, expiry and "
        "shelf life, import clearance documents, halal where relevant. Search, read what you need, then "
        "select at most 4 passages by citation key with a one-line reason each. Never decide the outcome."
    ),
    final_model=ResearchResult,
    max_steps=5,
)


DRAFT_SCHEMA: dict[str, Any] = {
    "name": "memo",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["summary_en", "summary_ar", "points"],
        "properties": {
            "summary_en": {"type": "string"},
            "summary_ar": {"type": "string"},
            "points": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["text_en", "text_ar", "citations"],
                    "properties": {
                        "text_en": {"type": "string"},
                        "text_ar": {"type": "string"},
                        "citations": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
        },
    },
}


def _evidence_hash(facts: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _budget(state: CaseState) -> Budget:
    return Budget.model_validate(state["budget"]) if state.get("budget") else Budget(limits=CASE_LIMITS)


def _sources(state: CaseState) -> dict[str, str]:
    """Keys the memo may cite → the text the judge checks against."""
    src = {f"RULE:{f['rule_id']}": f["detail"] for f in state["assessment"]["findings"]}
    src.update({p["citation_key"]: p["text"] for p in state.get("passages", [])})
    return src


def code_memo(state: CaseState) -> dict[str, Any]:
    """Fallback memo built from the findings when no model is available."""
    a = state["assessment"]
    pts = [
        {"text_en": f["detail"], "text_ar": f["detail"], "citations": [f"RULE:{f['rule_id']}"]}
        for f in a["findings"]
    ]
    return {
        "summary_en": f"Rules-engine findings for this shipment ({len(pts)}).",
        "summary_ar": f"نتائج محرك القواعد لهذه الشحنة ({len(pts)}).",
        "points": pts,
        "generated_by": "code",
    }


def contradicts_outcome(memo: dict[str, Any], outcome: str) -> bool:
    text = " ".join(
        [memo.get("summary_en", ""), memo.get("summary_ar", "")]
        + [p.get("text_en", "") + " " + p.get("text_ar", "") for p in memo.get("points", [])]
    )
    for other, pattern in OUTCOME_WORDS.items():
        if other == outcome or (outcome == "insufficient_data" and other == "hold"):
            continue
        for m in re.finditer(pattern, text, re.I):
            window = text[max(0, m.start() - 30) : m.start()]
            if not re.search(
                r"\b(not|no|cannot|never|without|whether|if|officer)\b|لا |ليس|لن |قبل ", window, re.I
            ):
                return True
    return False


def build_case_graph(deps: CaseDeps, checkpointer: Any) -> Any:
    draft_prompt = prompts.load("case_draft")
    judge_prompt = prompts.load("judge")

    def dispatch(state: CaseState) -> list[Send]:
        return [Send("parse_file", {"file": f}) for f in state.get("files", [])]

    async def start(state: CaseState) -> CaseState:
        return {
            "graph_version": GRAPH_VERSION,
            "stage": "intake",
            "rounds": 0,
            "budget": state.get("budget") or Budget(limits=CASE_LIMITS).model_dump(),
            "trace": [{"node": "start", "files": len(state.get("files", []))}],
        }

    async def parse_file(payload: dict[str, Any]) -> CaseState:
        f = EvidenceFile.model_validate(payload["file"])
        if f.kind == "logger_csv":
            ev = parse_logger_csv(f)
        elif f.kind == "manifest":
            ev = parse_manifest(f)
        elif f.kind == "note":
            ev = await parse_note(f, deps.models)
        else:
            ev = parse_document(f)
        return {
            "evidence": [ev.model_dump()],
            "trace": [
                {
                    "node": "parse_file",
                    "file": f.name,
                    "kind": f.kind,
                    "errors": ev.errors,
                    "model_calls": ev.model_calls,
                }
            ],
        }

    async def merge(state: CaseState) -> CaseState:
        facts: dict[str, Any] = dict(state.get("facts") or {})
        seen: dict[str, tuple[Any, str]] = {}
        low: list[str] = []
        conflicts: list[str] = []
        readings: list[dict[str, Any]] = []
        documents: set[str] = set()
        budget = _budget(state)
        counted = state.get("evidence_counted", 0)
        for i, ev in enumerate(state.get("evidence", [])):
            if i >= counted:  # charge each parsed file's model use once
                budget = budget.model_copy(
                    update={
                        "model_calls": budget.model_calls + ev.get("model_calls", 0),
                        "tokens": budget.tokens + ev.get("tokens", 0),
                    }
                )
            documents.add(ev["kind"])
            readings.extend(ev.get("readings", []))
            if ev.get("confidence", {}).get("readings", 1.0) < CONFIDENCE_FLOOR:
                low.append(f"{ev['file']}:readings")
            for key, value in ev.get("fields", {}).items():
                conf = ev.get("confidence", {}).get(key, 1.0)
                if key in (state.get("facts") or {}).get("_confirmed", []):
                    continue
                if conf < CONFIDENCE_FLOOR:
                    low.append(f"{ev['file']}:{key}")
                if key in seen and seen[key][0] != value:
                    conflicts.append(f"{key}: {seen[key][1]}={seen[key][0]} vs {ev['file']}={value}")
                seen.setdefault(key, (value, ev["file"]))
                facts.setdefault(key, value)
        facts["readings"] = sorted({r["at"]: r for r in readings}.values(), key=lambda r: r["at"])
        facts["documents"] = sorted(documents)
        return {
            "facts": facts,
            "low_confidence": low,
            "conflicts": conflicts,
            "budget": budget.model_dump(),
            "evidence_counted": len(state.get("evidence", [])),
            "stage": "merged",
            "trace": [{"node": "merge", "low": low, "conflicts": conflicts}],
        }

    def after_merge(state: CaseState) -> str:
        return "h1_confirm" if state.get("low_confidence") or state.get("conflicts") else "assess"

    async def h1_confirm(state: CaseState) -> CaseState:
        answer = interrupt(
            {
                "checkpoint": "H1",
                "low_confidence": state.get("low_confidence", []),
                "conflicts": state.get("conflicts", []),
                "facts": _public_facts(state),
            }
        )
        corrections = dict(answer.get("corrections", {}))
        facts = {**state["facts"], **corrections}
        facts["_confirmed"] = sorted(
            set(facts.get("_confirmed", []))
            | set(corrections)
            | {k.split(":")[-1] for k in state.get("low_confidence", [])}
            | {c.split(":")[0] for c in state.get("conflicts", [])}
        )
        return {
            "facts": facts,
            "low_confidence": [],
            "conflicts": [],
            "human_actions": [
                {
                    "checkpoint": "H1",
                    "by": answer.get("by"),
                    "action": "confirm",
                    "changes": corrections,
                    "at": datetime.now(UTC).isoformat(),
                }
            ],
        }

    async def assess_node(state: CaseState) -> CaseState:
        f = state["facts"]
        shipment = Shipment(
            product=str(f.get("product", "")),
            jurisdiction=str(f.get("jurisdiction", "")),
            readings=[Reading.model_validate(r) for r in f.get("readings", [])],
            production_date=f.get("production_date"),
            expiry_date=f.get("expiry_date"),
            arrival_date=f.get("arrival_date"),
            documents=f.get("documents", []),
        )
        result = await deps.tools.call(
            "assessment", "assess_shipment", {"shipment": shipment.model_dump(mode="json")}
        )
        a = {
            **result.model_dump(mode="json"),
            "evidence_hash": _evidence_hash({k: v for k, v in f.items() if k != "_confirmed"}),
        }
        return {
            "assessment": a,
            "stage": "assessed",
            "trace": [{"node": "assess", "outcome": a["outcome"], "rules": a["rule_ids"]}],
        }

    async def regulation(state: CaseState) -> CaseState:
        f = state["facts"]
        product = CATALOG.get(str(f.get("product")))
        topic = "temperature expiry import" if product else "import"
        query = f"{product.name_en if product else f.get('product', '')} {topic} requirements"
        juris = [f["jurisdiction"]] if f.get("jurisdiction") else []
        ctx = {"tenant_id": state.get("tenant_id")}
        if deps.research_agent and deps.harness is not None:
            task = f"{query}\nJURISDICTION: {juris[0] if juris else 'unknown'}\nPRODUCT: {f.get('product')}"
            run = await deps.harness.run(RESEARCH_SPEC, task, context=ctx)
            if run.final is not None and run.final.selected:  # type: ignore[attr-defined]
                passages = []
                for sel in run.final.selected:  # type: ignore[attr-defined]
                    try:
                        passages.append(
                            await deps.tools.call(
                                "regulation", "get_source", {"citation_key": sel.citation_key}, context=ctx
                            )
                        )
                    except ToolFailed:
                        continue
                if passages:
                    budget = _budget(state)
                    budget = budget.model_copy(
                        update={
                            "model_calls": budget.model_calls + run.model_calls,
                            "tokens": budget.tokens + run.tokens,
                        }
                    )
                    return {
                        "passages": passages,
                        "budget": budget.model_dump(),
                        "trace": [
                            {
                                "node": "regulation",
                                "mode": "agent",
                                **run.summary(),
                                "keys": [p["citation_key"] for p in passages],
                            }
                        ],
                    }
            fallback_note = f"agent_fallback:{run.stop_reason}"
        else:
            fallback_note = "code"
        try:
            passages = await deps.tools.call(
                "regulation", "search_regulations", {"query": query, "jurisdictions": juris}, context=ctx
            )
        except ToolFailed:
            passages = []
        return {
            "passages": passages[:4],
            "trace": [
                {
                    "node": "regulation",
                    "mode": fallback_note,
                    "keys": [p["citation_key"] for p in passages[:4]],
                }
            ],
        }

    async def evidence_gaps(state: CaseState) -> CaseState:
        f = state["facts"]
        try:
            required = await deps.tools.call(
                "evidence_gaps", "required_evidence", {"product": str(f.get("product", ""))}
            )
        except ToolFailed:
            required = ["manifest"]
        present = set(f.get("documents", []))
        alias = {"temperature_log": "logger_csv"}
        gaps = [r for r in required if alias.get(r, r) not in present]
        for key in ("production_date", "expiry_date", "arrival_date"):
            if not f.get(key):
                gaps.append(key)
        questions = [f"Please provide: {g.replace('_', ' ')} / يرجى تقديم: {g}" for g in gaps[:3]]
        return {"gaps": gaps, "questions": questions, "trace": [{"node": "evidence_gaps", "gaps": gaps}]}

    async def gaps_gate(state: CaseState) -> CaseState:
        return {"stage": "researched"}

    def after_gaps(state: CaseState) -> str:
        if state.get("questions") and not state.get("h2_asked"):
            return "h2_missing"
        return "draft"

    async def h2_missing(state: CaseState) -> CaseState:
        answer = interrupt(
            {
                "checkpoint": "H2",
                "questions": state["questions"],
                "outcome_if_unanswered": "insufficient_data",
            }
        )
        files = answer.get("files", [])
        return {
            "files": files,
            "h2_asked": True,
            "human_actions": [
                {
                    "checkpoint": "H2",
                    "by": answer.get("by"),
                    "action": "answer" if files else "not_available",
                    "files": [x.get("name") for x in files],
                    "at": datetime.now(UTC).isoformat(),
                }
            ],
        }

    def after_h2(state: CaseState) -> list[Send] | str:
        sends = dispatch(state)
        return sends if sends else "draft"

    async def draft(state: CaseState) -> CaseState:
        budget = _budget(state)
        a = state["assessment"]
        sources = _sources(state)
        ok, why = budget.can_call(4000)
        memo: dict[str, Any]
        if not ok:
            memo = code_memo(state)
            note = f"code_memo:{why}"
        else:
            cb = ContextBuilder(deps.context_budget_tokens)
            cb.add(Section("system", draft_prompt.text, 0, role="system", required=True))
            cb.add(Section("outcome", f"OUTCOME (fixed by code): {a['outcome']}", 0, required=True))
            cb.add(
                Section(
                    "findings",
                    "\n".join(f"[RULE:{x['rule_id']}] {x['outcome']}: {x['detail']}" for x in a["findings"]),
                    0,
                    required=True,
                    label="FINDINGS",
                )
            )
            cb.add(
                Section(
                    "sources_header",
                    "SOURCES:" + ("" if state.get("passages") else " (none)"),
                    1,
                    required=True,
                )
            )
            for rank, p in enumerate(state.get("passages", [])):
                cb.add(
                    Section(
                        f"source:{p['citation_key']}",
                        f"[{p['citation_key']}] {p['title']}\n{p['text']}",
                        10 + rank,
                        max_tokens=1200,
                    )
                )
            if deps.memory is not None:
                f = state["facts"]
                precedents = deps.memory.recall(
                    str(state.get("tenant_id") or ""),
                    product=f.get("product"),
                    jurisdiction=f.get("jurisdiction"),
                    kind="precedent",
                )
                if precedents:
                    cb.add(
                        Section(
                            "precedents",
                            "\n".join(f"- {m.text}" for m in precedents),
                            20,
                            max_tokens=400,
                            trusted=False,
                            label="PRECEDENTS (human decisions on similar cases; advisory "
                            "context only, not sources, never change the outcome)",
                        )
                    )
            comment = state.get("reviewer_comment")
            if comment:
                cb.add(
                    Section(
                        "reviewer_comment", comment, 1, trusted=False, required=True, label="REVIEWER COMMENT"
                    )
                )
            built = cb.build()
            try:
                out = await call_with_fallback(
                    deps.models,
                    "strong",
                    built.messages,
                    purpose="draft",
                    max_output_tokens=1500,
                    allow_alternate=False,
                    json_schema=DRAFT_SCHEMA,
                    breakers=deps.breakers,
                    timeouts=deps.timeouts,
                )
                memo = json.loads(out.result.text)
                memo["generated_by"] = out.result.tier
                budget = budget.spend(out.result.usage.total)
                note = f"model:{out.result.tier}:step{out.fallback_step}"
            except (AllModelsFailed, ValueError):
                memo = code_memo(state)
                note = "code_memo:models_unavailable"
        memo["outcome"] = a["outcome"]  # copied by code, never by the model
        memo["sources"] = sorted(sources)
        return {
            "draft": memo,
            "budget": budget.model_dump(),
            "rounds": state.get("rounds", 0) + 1,
            "stage": "drafted",
            "trace": [{"node": "draft", "by": note, "round": state.get("rounds", 0) + 1}],
        }

    async def verify(state: CaseState) -> CaseState:
        memo = state["draft"] or {}
        a = state["assessment"]
        sources = _sources(state)
        reasons: list[str] = []
        if memo.get("outcome") != a["outcome"]:
            reasons.append("outcome_mismatch")
        cited = [c for p in memo.get("points", []) for c in p.get("citations", [])]
        unknown = sorted({c for c in cited if c not in sources})
        if unknown:
            reasons.append("unknown_citation")
        if not cited:
            reasons.append("no_citations")
        if contradicts_outcome(memo, a["outcome"]):
            reasons.append("outcome_contradiction")
        faithfulness = None
        budget = _budget(state)
        if not reasons and memo.get("generated_by") != "code":
            ok, why = budget.can_call(3000)
            if ok:
                body = "\n".join(
                    f"{p['text_en']} " + " ".join(f"[{c}]" for c in p["citations"])
                    for p in memo.get("points", [])
                )
                src = "\n\n".join(f"[{k}]\n{v[:1500]}" for k, v in sources.items() if k in cited)
                try:
                    out = await call_with_fallback(
                        {k: v for k, v in deps.models.items() if k == "strong"},
                        "strong",
                        [
                            {"role": "system", "content": judge_prompt.text},
                            {"role": "user", "content": f"SOURCES:\n{src}\n\nANSWER:\n{body}"},
                        ],
                        purpose="judge",
                        max_output_tokens=800,
                        allow_alternate=False,
                        breakers=deps.breakers,
                        timeouts=deps.timeouts,
                    )
                    budget = budget.spend(out.result.usage.total)
                    claims = json.loads(out.result.text)["claims"]
                    good = sum(1 for c in claims if c["supported"] and c["citation"] in sources)
                    faithfulness = good / len(claims) if claims else 0.0
                    if faithfulness < deps.judge_threshold:
                        reasons.append("unsupported_claims")
                except (AllModelsFailed, ValueError, KeyError):
                    reasons.append("judge_unavailable")
            else:
                reasons.append(f"judge_skipped:{why}")
        verdict = {
            "round": state.get("rounds", 0),
            "passed": not reasons,
            "reasons": reasons,
            "unknown": unknown,
            "faithfulness": faithfulness,
        }
        return {
            "verdicts": [verdict],
            "budget": budget.model_dump(),
            "stage": "verified",
            "trace": [{"node": "verify", **verdict}],
        }

    def after_verify(state: CaseState) -> str:
        v = state["verdicts"][-1]
        if v["passed"]:
            return "h3_approve"
        hard = {
            "outcome_mismatch",
            "outcome_contradiction",
            "unknown_citation",
            "unsupported_claims",
            "no_citations",
        }
        if (
            set(v["reasons"]) & hard
            and state.get("rounds", 0) < MAX_ROUNDS
            and _budget(state).can_call(4000)[0]
        ):
            return "draft"
        return "h3_approve"

    async def h3_approve(state: CaseState) -> CaseState:
        a = state["assessment"]
        failed_twice = not state["verdicts"][-1]["passed"]
        error = None
        while True:
            answer = interrupt(
                {
                    "checkpoint": "H3",
                    "outcome": a["outcome"],
                    "memo": state["draft"],
                    "verification": state["verdicts"][-1],
                    "error": error,
                    "thresholds_signed_off": a.get("thresholds_signed_off", False),
                }
            )
            action = answer.get("action")
            if action not in ("approve", "return", "override"):
                error = "action must be approve, return or override"
            elif not answer.get("by"):
                error = "approver identity required"
            elif action in ("return", "override") and not answer.get("reason"):
                error = f"{action} needs a reason"
            elif action == "override" and answer.get("new_outcome") not in PRECEDENCE:
                error = "override needs new_outcome: accept, hold, reject or insufficient_data"
            else:
                break
        reasons: list[str] = []
        if a["outcome"] in ("reject", "hold"):
            reasons.append(f"outcome:{a['outcome']}")
        if action == "override":
            reasons.append("override")
        if failed_twice:
            reasons.append("verification_failed")
        update: CaseState = {
            "h3": answer,
            "signoff_reasons": reasons,
            "human_actions": [
                {
                    "checkpoint": "H3",
                    "by": answer["by"],
                    "action": action,
                    "reason": answer.get("reason"),
                    "new_outcome": answer.get("new_outcome"),
                    "at": datetime.now(UTC).isoformat(),
                }
            ],
        }
        if action == "return":
            update["reviewer_comment"] = answer["reason"]
            update["rounds"] = 0
        return update

    def after_h3(state: CaseState) -> str:
        h3 = state.get("h3") or {}
        if h3.get("action") == "return":
            return "draft"
        return "h4_signoff" if state.get("signoff_reasons") else "finalize"

    async def h4_signoff(state: CaseState) -> CaseState:
        approver = (state.get("h3") or {}).get("by")
        error = None
        while True:
            answer = interrupt(
                {
                    "checkpoint": "H4",
                    "reasons": state.get("signoff_reasons", []),
                    "outcome": state["assessment"]["outcome"],
                    "h3": state.get("h3"),
                    "memo": state["draft"],
                    "error": error,
                }
            )
            action = answer.get("action")
            if action not in ("confirm", "change", "send_back"):
                error = "action must be confirm, change or send_back"
            elif not answer.get("by"):
                error = "sign-off identity required"
            elif answer.get("by") == approver:
                error = "separation of duties: second sign-off must be a different person"
            elif action == "change" and (
                answer.get("new_outcome") not in PRECEDENCE or not answer.get("reason")
            ):
                error = "change needs new_outcome and reason"
            else:
                break
        update: CaseState = {
            "h4": answer,
            "human_actions": [
                {
                    "checkpoint": "H4",
                    "by": answer["by"],
                    "action": action,
                    "reason": answer.get("reason"),
                    "new_outcome": answer.get("new_outcome"),
                    "at": datetime.now(UTC).isoformat(),
                }
            ],
        }
        if action == "send_back":
            update["reviewer_comment"] = answer.get("reason") or "sent back by senior QA"
            update["rounds"] = 0
            update["h3"] = None
        return update

    def after_h4(state: CaseState) -> str:
        return "draft" if (state.get("h4") or {}).get("action") == "send_back" else "finalize"

    async def finalize(state: CaseState) -> CaseState:
        a = state["assessment"]
        h3, h4 = state.get("h3") or {}, state.get("h4") or {}
        outcome, source = a["outcome"], "rules_engine"
        if h3.get("action") == "override":
            outcome, source = h3["new_outcome"], "human_override"
        if h4.get("action") == "change":
            outcome, source = h4["new_outcome"], "senior_change"
        record = {
            "case_id": state.get("case_id"),
            "tenant_id": state.get("tenant_id"),
            "outcome": outcome,
            "outcome_source": source,
            "rules_outcome": a["outcome"],
            "rule_ids": a["rule_ids"],
            "approved_by": h3.get("by"),
            "signed_off_by": h4.get("by"),
            "memo": state["draft"],
            "human_actions": state.get("human_actions", []),
            "graph_version": GRAPH_VERSION,
            "engine_version": a.get("engine_version"),
            "thresholds_signed_off": a.get("thresholds_signed_off", False),
            "finalized_at": datetime.now(UTC).isoformat(),
        }
        record["audit_hash"] = hashlib.sha256(
            json.dumps(record, sort_keys=True, default=str, ensure_ascii=False).encode()
        ).hexdigest()
        memory_note = None
        if deps.memory is not None and source != "rules_engine":
            f = state["facts"]
            reason = (h4.get("reason") if source == "senior_change" else h3.get("reason")) or ""
            try:
                item = deps.memory.write(
                    MemoryItem(
                        tenant_id=str(state.get("tenant_id") or ""),
                        kind="precedent",
                        product=f.get("product"),
                        jurisdiction=f.get("jurisdiction"),
                        source=str(state.get("case_id")),
                        approved_by=str(h4.get("by") or ""),  # a precedent needs the second sign-off
                        text=f"{f.get('product')} in {f.get('jurisdiction')}: rules said {a['outcome']}, "
                        f"people decided {outcome} ({source}). Reason: {reason[:300]}",
                    )
                )
                memory_note = f"stored:{item.id}"
            except MemoryRejected as exc:
                memory_note = f"rejected:{exc.decision.guard}"
        return {
            "final": record,
            "stage": "approved",
            "trace": [{"node": "finalize", "outcome": outcome, "memory": memory_note}],
        }

    g = StateGraph(CaseState)
    for name, fn in [
        ("start", start),
        ("parse_file", parse_file),
        ("merge", merge),
        ("h1_confirm", h1_confirm),
        ("assess", assess_node),
        ("regulation", regulation),
        ("evidence_gaps", evidence_gaps),
        ("gaps_gate", gaps_gate),
        ("h2_missing", h2_missing),
        ("draft", draft),
        ("verify", verify),
        ("h3_approve", h3_approve),
        ("h4_signoff", h4_signoff),
        ("finalize", finalize),
    ]:
        g.add_node(name, fn)  # type: ignore[call-overload,arg-type,unused-ignore]
    g.add_edge(START, "start")
    g.add_conditional_edges("start", dispatch, ["parse_file"])
    g.add_edge("parse_file", "merge")
    g.add_conditional_edges("merge", after_merge, ["h1_confirm", "assess"])
    g.add_edge("h1_confirm", "assess")
    g.add_edge("assess", "regulation")
    g.add_edge("assess", "evidence_gaps")
    g.add_edge(["regulation", "evidence_gaps"], "gaps_gate")
    g.add_conditional_edges("gaps_gate", after_gaps, ["h2_missing", "draft"])
    g.add_conditional_edges("h2_missing", after_h2, ["parse_file", "draft"])
    g.add_edge("draft", "verify")
    g.add_conditional_edges("verify", after_verify, ["draft", "h3_approve"])
    g.add_conditional_edges("h3_approve", after_h3, ["draft", "h4_signoff", "finalize"])
    g.add_conditional_edges("h4_signoff", after_h4, ["draft", "finalize"])
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)


def _public_facts(state: CaseState) -> dict[str, Any]:
    f = dict(state.get("facts") or {})
    f["readings"] = f"{len(f.get('readings', []))} readings"
    return f
