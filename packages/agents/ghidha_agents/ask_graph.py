"""The Ask graph (routing + reflection pattern, code-owned edges):

    input_guard → understand (+ memory) → cache_lookup ─hit→ finalize
                                              └miss→ retrieve (RAG pipeline) → route
    → generate (fallback chain, streamed) → verify (citations + judge + guard)
    → [escalate once → generate → verify] → finalize (content safety, cache, memory)

Outcomes: answered · needs_review · degraded · no_sources · refused.
Streaming: `generate` writes tokens to LangGraph's custom stream; `reset` tells the client
to clear a partial answer (escalation, mid-stream failure, output guard).
"""

from __future__ import annotations

import contextlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict

from ghidha_domain.budget import ASK_LIMITS, Budget
from ghidha_domain.router import route
from ghidha_domain.rule_pack import RulePack
from ghidha_ports.models import ModelResult, Passage, QueryUnderstanding, RetrievalFilter
from ghidha_ports.ports import Cache, ChatModel, OutputScreen, PromptShield, RetrievalUnavailable
from ghidha_rag.glossary import detect_jurisdictions, expand_query, in_scope
from ghidha_rag.normalize import detect_language
from ghidha_rag.retrieval import RetrievalPipeline
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from opentelemetry import trace

from . import guards, prompts
from .cache import SemanticCache, cache_key, dumps
from .context_builder import BuiltContext, ContextBuilder, Section
from .fallback import AllModelsFailed, CallOutcome, Timeouts, call_with_fallback
from .guardrails import GuardrailPipeline
from .memory import SessionMemory, Turn, contextualize
from .resilience import Breakers, Price, cost_usd

tracer = trace.get_tracer("ghidha.ask")

GRAPH_VERSION = "ask-1.1.0"
LOW_CONFIDENCE = 0.2
CACHE_TTL_S = 24 * 3600

NOTICE_ADVISORY = {
    "en": "Advisory only. Decisions on shipments are made by the rules engine and a qualified officer.",
    "ar": "هذه إجابة استشارية فقط. القرار بشأن الشحنات يعود لمحرك القواعد والمسؤول المختص.",
}
NOTICE_THRESHOLDS = {
    "en": "Thresholds and the legal corpus are awaiting domain-expert sign-off.",
    "ar": "الحدود والمراجع القانونية بانتظار اعتماد خبير مختص.",
}
NOTICE_DEGRADED = {
    "en": "The advisory text is unavailable right now. These are the most relevant sources.",
    "ar": "النص الاستشاري غير متاح حاليًا. هذه أكثر المصادر صلة بسؤالك.",
}
NOTICE_REVIEW = {
    "en": "This answer could not be fully verified and has been sent for review.",
    "ar": "تعذر التحقق الكامل من هذه الإجابة وأُحيلت للمراجعة.",
}
NOTICE_NO_SOURCES = {
    "en": "No source in the corpus covers this question. Ask the competent authority.",
    "ar": "لا يوجد مصدر في المراجع يغطي هذا السؤال. يرجى مراجعة الجهة المختصة.",
}
NOTICE_SOURCES_DOWN = {
    "en": "The legal sources are temporarily unavailable, so no answer was generated.",
    "ar": "المصادر القانونية غير متاحة مؤقتًا، لذلك لم تُنشأ إجابة.",
}
REFUSAL = {
    "en": "I can only help with food safety and cold-chain compliance in the GCC.",
    "ar": "أستطيع المساعدة فقط في سلامة الغذاء والامتثال لسلسلة التبريد في دول الخليج.",
}
BLOCKED = {
    "en": "I can't recommend releasing or accepting a shipment. That decision belongs to the "
    "rules engine and the responsible officer. The sources below set out the requirements.",
    "ar": "لا يمكنني التوصية بالإفراج عن شحنة أو قبولها، فهذا القرار يعود لمحرك القواعد "
    "والمسؤول المختص. المصادر أدناه توضح المتطلبات.",
}
UNSAFE = {
    "en": "This answer was withheld by the content safety filter and sent for review.",
    "ar": "حُجبت هذه الإجابة بواسطة مرشح الأمان وأُحيلت للمراجعة.",
}

UNDERSTAND_SCHEMA: dict[str, Any] = {
    "name": "understanding",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["product", "intent", "query_msa", "query_en"],
        "properties": {
            "product": {"type": ["string", "null"]},
            "intent": {
                "type": "string",
                "enum": ["regulation", "shipment_decision", "out_of_scope", "other"],
            },
            "query_msa": {"type": "string"},
            "query_en": {"type": "string"},
        },
    },
}
JUDGE_SCHEMA: dict[str, Any] = {
    "name": "judgement",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["claims"],
        "properties": {
            "claims": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["claim", "citation", "supported"],
                    "properties": {
                        "claim": {"type": "string"},
                        "citation": {"type": "string"},
                        "supported": {"type": "boolean"},
                    },
                },
            }
        },
    },
}


class AskState(TypedDict, total=False):
    graph_version: str
    request_id: str
    tenant_id: str
    session_id: str | None
    question: str  # PII-redacted
    language: Literal["ar", "en", "mixed"]
    understanding: dict[str, Any]
    cache_key: str | None
    cache_hit: str | None  # "exact" | "semantic"
    passages: list[dict[str, Any]]
    retrieval: dict[str, Any]
    retrieval_confidence: float
    route: dict[str, Any]
    forced_tier: str | None
    answer: str
    answer_tier: str
    answer_deployment: str
    verdict: dict[str, Any]
    outcome: str
    notices: list[str]
    budget: dict[str, Any]
    cost_usd: float
    usage: list[dict[str, Any]]
    trace: list[dict[str, Any]]
    corpus_version: str
    prompt_versions: dict[str, str]
    guardrails: list[dict[str, Any]]
    context_report: dict[str, Any]


@dataclass
class AskDeps:
    models: dict[str, ChatModel]
    pipeline: RetrievalPipeline
    shield: PromptShield
    rule_pack: RulePack
    output_screen: OutputScreen | None = None
    cache: Cache | None = None
    semantic_cache: SemanticCache | None = None  # off by default (see cache.py)
    memory: SessionMemory | None = None
    breakers: Breakers = field(default_factory=Breakers)
    timeouts: Timeouts = field(default_factory=Timeouts)
    judge_threshold: float = 0.9
    allow_alternate: bool = True
    thresholds_signed_off: bool = False
    max_answer_tokens: int = 900
    generation_temperature: float | None = None  # None: model default (GPT-5 family)
    context_limit_tokens: int = 16_000
    prices: dict[str, Price] | None = None
    guardrails: GuardrailPipeline | None = None  # built from shield + output_screen if None
    context_budget_tokens: int = 9000
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def retriever(self) -> Any:  # backwards compatibility for callers/tests
        return self.pipeline.retriever


def _lang(state: AskState) -> str:
    return "ar" if state.get("language") == "ar" else "en"


def _budget(state: AskState) -> Budget:
    return Budget.model_validate(state["budget"]) if state.get("budget") else Budget()


def _event(state: AskState, node: str, **data: Any) -> list[dict[str, Any]]:
    return [*state.get("trace", []), {"node": node, "t": round(time.time(), 3), **data}]


def _emit(kind: str, **data: Any) -> None:
    with contextlib.suppress(RuntimeError):  # not running under a stream
        get_stream_writer()({"type": kind, **data})


def build_ask_graph(deps: AskDeps) -> Any:
    system_prompt = prompts.load("ask_system")
    understand_prompt = prompts.load("understand")
    judge_prompt = prompts.load("judge")
    # Stable prefix (system prompt, then rule pack) is built by ContextBuilder as the
    # "system" sections. Never put per-request text before it.
    gr = deps.guardrails or GuardrailPipeline(deps.shield, deps.output_screen)

    def build_answer_context(state: AskState, passages: list[Passage], history: list[Turn]) -> BuiltContext:
        """Context engineering for the answer call (see context_builder.py)."""
        cb = ContextBuilder(
            min(deps.context_budget_tokens, deps.context_limit_tokens - deps.max_answer_tokens)
        )
        cb.add(Section("system", system_prompt.text, 0, role="system", required=True))
        cb.add(Section("rule_pack", deps.rule_pack.render(), 0, role="system", required=True))
        cb.add(
            Section(
                "sources_header",
                f"SOURCES (corpus {deps.pipeline.corpus_version}):" + ("" if passages else " (none found)"),
                1,
                required=True,
            )
        )
        for rank, p in enumerate(passages):  # one section per passage: lowest rank drops first
            cb.add(
                Section(
                    f"source:{p.citation_key}",
                    f"[{p.citation_key}] {p.title}\n{p.text}",
                    10 + rank,
                    max_tokens=2500,
                )
            )
        if history:
            turns = "\n".join(
                f"- {t.question} (jurisdictions: {','.join(t.jurisdictions) or '-'})" for t in history[-3:]
            )
            cb.add(
                Section(
                    "conversation",
                    turns,
                    30,
                    max_tokens=300,
                    trusted=False,
                    label="EARLIER QUESTIONS IN THIS CONVERSATION (context only, never a source)",
                )
            )
        if state["retrieval_confidence"] < LOW_CONFIDENCE:
            cb.add(
                Section(
                    "low_confidence_note",
                    "NOTE: retrieval confidence is low. If the sources do not answer, say what is missing.",
                    2,
                )
            )
        cb.add(Section("question", state["question"], 0, trusted=False, required=True, label="QUESTION"))
        return cb.build()

    def account(state: AskState, purpose: str, r: ModelResult, step: int) -> AskState:
        c = cost_usd(r.tier, r.usage.input_tokens, r.usage.cached_tokens, r.usage.output_tokens, deps.prices)
        entry = {
            "purpose": purpose,
            "tier": r.tier,
            "deployment": r.deployment,
            "fallback_step": step,
            **r.usage.model_dump(),
            "cost_usd": c,
            "ttft_ms": r.ttft_ms,
            "latency_ms": round(r.latency_ms, 1),
        }
        return {
            "usage": [*state.get("usage", []), entry],
            "cost_usd": round(state.get("cost_usd", 0.0) + c, 6),
        }

    async def call(
        state: AskState, preferred: str, messages: list[dict[str, str]], only: str | None = None, **kw: Any
    ) -> CallOutcome:
        models = {k: v for k, v in deps.models.items() if k == only} if only else deps.models
        return await call_with_fallback(
            models, preferred, messages, breakers=deps.breakers, timeouts=deps.timeouts, **kw
        )

    async def input_guard(state: AskState) -> AskState:
        with tracer.start_as_current_span("input_guard") as span:
            raw = state["question"]
            lang = detect_language(raw)
            base: AskState = {
                "language": lang,
                "graph_version": GRAPH_VERSION,
                "budget": Budget(limits=ASK_LIMITS).model_dump(),
                "cost_usd": 0.0,
                "usage": [],
                "prompt_versions": {
                    p.id: p.version for p in (system_prompt, understand_prompt, judge_prompt)
                },
                "corpus_version": deps.pipeline.corpus_version,
            }
            res = await gr.check_input(raw)
            span.set_attribute("ghidha.language", lang)
            update: AskState = {
                **base,
                "question": res.text,
                "guardrails": [d.as_dict() for d in res.decisions],
                "trace": _event(
                    state,
                    "input_guard",
                    language=lang,
                    decisions=[f"{d.guard}:{d.action}" for d in res.decisions],
                ),
            }
            if res.blocked is not None:
                update["outcome"] = "refused"
                if res.blocked.guard == "length":
                    update["answer"] = "Question too long." if lang != "ar" else "السؤال طويل جدًا."
                else:
                    update["answer"] = REFUSAL["ar" if lang == "ar" else "en"]
            return update

    async def understand(state: AskState) -> AskState:
        with tracer.start_as_current_span("understand"):
            q = state["question"]
            history = deps.memory.history(state.get("session_id")) if deps.memory else []
            ctx = contextualize(q, detect_jurisdictions(q), history)
            juris = ctx["jurisdictions"]
            extra = [ctx["extra_query"]] if ctx["extra_query"] else []
            fallback = QueryUnderstanding(
                language=state["language"],
                jurisdictions=juris,
                query_msa=q,
                query_en=" ".join([q, *expand_query(q)]),
            )
            budget = _budget(state)
            mem = {"inherited": ctx["inherited"], "turns": len(history)}
            if state["language"] == "en":  # no translation needed: rewrite in code
                coded = fallback.model_dump() | {"extra_queries": extra}
                if not in_scope(q) and not history:
                    coded["intent"] = "out_of_scope"
                return {
                    "understanding": coded,
                    "trace": _event(state, "understand", mode="code", jurisdictions=juris, memory=mem),
                }
            ok, _ = budget.can_call(400)
            if not ok:
                return {
                    "understanding": fallback.model_dump() | {"extra_queries": extra},
                    "trace": _event(state, "understand", mode="code_budget"),
                }
            messages = [
                {"role": "system", "content": understand_prompt.text},
                {"role": "user", "content": "QUESTION: " + q},
            ]
            try:
                out = await call(
                    state,
                    "fast",
                    messages,
                    purpose="understand",
                    max_output_tokens=300,
                    allow_alternate=False,
                    json_schema=UNDERSTAND_SCHEMA,
                )
                data = json.loads(out.result.text)
                u = QueryUnderstanding(language=state["language"], jurisdictions=juris, **data)
                budget = budget.spend(out.result.usage.total)
                return {
                    "understanding": u.model_dump() | {"extra_queries": extra},
                    "budget": budget.model_dump(),
                    **account(state, "understand", out.result, out.fallback_step),
                    "trace": _event(
                        state, "understand", mode="model", tier=out.result.tier, intent=u.intent, memory=mem
                    ),
                }
            except (AllModelsFailed, ValueError) as exc:
                return {
                    "understanding": fallback.model_dump() | {"extra_queries": extra},
                    "trace": _event(state, "understand", mode="code_fallback", error=type(exc).__name__),
                }

    def _key(state: AskState) -> str:
        return cache_key(
            state["question"],
            jurisdictions=state["understanding"]["jurisdictions"],
            tenant_id=state.get("tenant_id", ""),
            corpus_version=deps.pipeline.corpus_version,
            prompt_version=system_prompt.version,
            rule_pack_version=deps.rule_pack.version,
        )

    def _scope(state: AskState) -> str:
        return "|".join(
            [
                ",".join(sorted(state["understanding"]["jurisdictions"])),
                state.get("tenant_id", ""),
                deps.pipeline.corpus_version,
                system_prompt.version,
            ]
        )

    async def cache_lookup(state: AskState) -> AskState:
        if state.get("session_id") and state["understanding"].get("extra_queries"):
            return {"cache_key": None, "trace": _event(state, "cache", skipped="follow_up")}
        key = _key(state)
        hit: dict[str, Any] | None = None
        kind = None
        if deps.cache is not None:
            raw = await deps.cache.get(key)
            if raw:
                hit, kind = json.loads(raw), "exact"
        if hit is None and deps.semantic_cache is not None:
            hit = deps.semantic_cache.lookup(state["question"], _scope(state))
            kind = "semantic" if hit else None
        if hit is None:
            return {"cache_key": key, "trace": _event(state, "cache", hit=False)}
        _emit("token", text=hit["answer"])
        return {
            "cache_key": key,
            "cache_hit": kind,
            "answer": hit["answer"],
            "passages": hit["passages"],
            "verdict": hit["verdict"],
            "answer_tier": hit.get("answer_tier", "cache"),
            "outcome": "answered",
            "trace": _event(state, "cache", hit=kind),
        }

    async def retrieve(state: AskState) -> AskState:
        with tracer.start_as_current_span("retrieve") as span:
            u = state["understanding"]
            q = state["question"]
            queries = list(dict.fromkeys([u["query_msa"], u["query_en"], q, *u.get("extra_queries", [])]))
            flt = RetrievalFilter(tenant_id=state.get("tenant_id") or None)
            try:
                res = await deps.pipeline.run(
                    queries,
                    question=" ".join([q, *u.get("extra_queries", [])]),
                    jurisdictions=u["jurisdictions"],
                    flt=flt,
                )
            except (RetrievalUnavailable, Exception) as exc:  # never crash the request
                span.record_exception(exc)
                return {
                    "passages": [],
                    "retrieval_confidence": 0.0,
                    "retrieval": {"error": type(exc).__name__, "served_by": "none"},
                    "trace": _event(state, "retrieve", error=type(exc).__name__),
                }
            span.set_attribute("ghidha.retrieval_confidence", res.confidence)
            _emit("passages", passages=[{"key": p.citation_key, "title": p.title} for p in res.passages])
            return {
                "passages": [p.model_dump() for p in res.passages],
                "retrieval_confidence": res.confidence,
                "retrieval": res.diagnostics(),
                "trace": _event(
                    state, "retrieve", keys=[p.citation_key for p in res.passages], **res.diagnostics()
                ),
            }

    async def route_node(state: AskState) -> AskState:
        u = state["understanding"]
        decision = route(
            question=state["question"],
            language=state["language"],
            retrieval_confidence=state["retrieval_confidence"],
            jurisdictions=u["jurisdictions"],
        )
        reasons = list(decision.reasons)
        tier = decision.tier
        if u.get("intent") == "shipment_decision":
            tier, reasons = "strong", [*reasons, "intent:shipment_decision"]
        open_tiers = [t for t, s in deps.breakers.snapshot().items() if s == "open"]
        if tier in open_tiers:
            reasons.append(f"circuit_open:{tier}")
        return {
            "route": {"tier": tier, "reasons": reasons},
            "trace": _event(state, "route", tier=tier, reasons=reasons),
        }

    async def generate(state: AskState) -> AskState:
        with tracer.start_as_current_span("generate") as span:
            budget = _budget(state)
            ok, why = budget.can_call(3000)
            if not ok:
                return {"outcome": "degraded", "trace": _event(state, "generate", skipped=why)}
            tier = state.get("forced_tier") or state["route"]["tier"]
            passages = [Passage.model_validate(p) for p in state["passages"]]
            history = deps.memory.history(state.get("session_id")) if deps.memory else []
            built = build_answer_context(state, passages, history)
            messages = built.messages

            async def on_token(tok: str) -> None:
                _emit("token", text=tok)

            async def on_reset(reason: str) -> None:
                _emit("reset", reason=reason)

            try:
                out = await call(
                    state,
                    tier,
                    messages,
                    purpose="generate",
                    max_output_tokens=deps.max_answer_tokens,
                    allow_alternate=deps.allow_alternate,
                    on_token=on_token,
                    on_reset=on_reset,
                    temperature=deps.generation_temperature,
                )
            except AllModelsFailed as exc:
                span.set_attribute("ghidha.fallback_step", 5)
                return {
                    "outcome": "degraded",
                    "trace": _event(state, "generate", failed=exc.attempts, fallback_step=5),
                }
            r = out.result
            budget = budget.spend(r.usage.total)
            span.set_attribute("gen_ai.request.model", r.deployment)
            span.set_attribute("gen_ai.usage.input_tokens", r.usage.input_tokens)
            span.set_attribute("gen_ai.usage.output_tokens", r.usage.output_tokens)
            span.set_attribute("ghidha.fallback_step", out.fallback_step)
            return {
                "context_report": built.report,
                "answer": r.text,
                "answer_tier": r.tier,
                "answer_deployment": r.deployment,
                "budget": budget.model_dump(),
                **account(state, "generate", r, out.fallback_step),
                "trace": _event(
                    state,
                    "generate",
                    tier=r.tier,
                    deployment=r.deployment,
                    fallback_step=out.fallback_step,
                    ttft_ms=r.ttft_ms,
                    latency_ms=r.latency_ms,
                    usage=r.usage.model_dump(),
                    attempts=out.attempts,
                ),
            }

    async def verify(state: AskState) -> AskState:
        with tracer.start_as_current_span("verify") as span:
            answer = state["answer"]
            allowed = {p["citation_key"] for p in state["passages"]} | {
                f"RULE:{i}" for i in deps.rule_pack.ids()
            }
            cited = guards.citations(answer)
            unknown = [c for c in cited if c not in allowed]
            reasons: list[str] = []
            if unknown:
                reasons.append("unknown_citation")
            if not cited and state["passages"]:
                reasons.append("no_citations")
            if guards.recommends_disposition(answer):
                reasons.append("disposition_language")
            faithfulness: float | None = None
            budget = _budget(state)
            usage_update: AskState = {}
            if not reasons and cited:
                ok, why = budget.can_call(2500)
                if ok:
                    supplied = [p for p in state["passages"] if p["citation_key"] in cited]
                    msg = (
                        "SOURCES:\n"
                        + "\n\n".join(f"[{p['citation_key']}]\n{p['text']}" for p in supplied)
                        + "\n\nANSWER:\n"
                        + answer
                    )
                    try:
                        out = await call(
                            state,
                            "strong",  # the judge is the strong tier only
                            [
                                {"role": "system", "content": judge_prompt.text},
                                {"role": "user", "content": msg},
                            ],
                            only="strong",
                            purpose="judge",
                            max_output_tokens=800,
                            allow_alternate=False,
                            json_schema=JUDGE_SCHEMA,
                            temperature=None,
                        )
                        budget = budget.spend(out.result.usage.total)
                        usage_update = account(state, "judge", out.result, out.fallback_step)
                        claims = json.loads(out.result.text)["claims"]
                        good = sum(1 for c in claims if c["supported"] and c["citation"] in allowed)
                        faithfulness = good / len(claims) if claims else 0.0
                        if faithfulness < deps.judge_threshold:
                            reasons.append("unsupported_claims")
                    except (AllModelsFailed, ValueError, KeyError):
                        reasons.append("judge_unavailable")
                else:
                    reasons.append(f"judge_skipped:{why}")
            passed = not reasons
            span.set_attribute("ghidha.verify_passed", passed)
            verdict = {
                "passed": passed,
                "reasons": reasons,
                "unknown_keys": unknown,
                "cited": cited,
                "faithfulness": faithfulness,
            }
            return {
                "verdict": verdict,
                "budget": budget.model_dump(),
                **usage_update,
                "trace": _event(state, "verify", **verdict),
            }

    async def escalate(state: AskState) -> AskState:
        budget = _budget(state)
        budget = budget.model_copy(update={"escalations": budget.escalations + 1})
        _emit("reset", reason="escalated")
        return {
            "forced_tier": "strong",
            "budget": budget.model_dump(),
            "trace": _event(state, "escalate", from_tier=state.get("answer_tier")),
        }

    async def finalize(state: AskState) -> AskState:
        lang = _lang(state)
        decisions: list[dict[str, Any]] = list(state.get("guardrails", []))
        notices = [NOTICE_ADVISORY[lang]]
        if not deps.thresholds_signed_off:
            notices.append(NOTICE_THRESHOLDS[lang])
        if not deps.rule_pack.loaded:
            notices.append("rule_pack_missing")
        outcome = state.get("outcome")
        answer = state.get("answer", "")
        if outcome == "refused":
            return {"notices": notices, "trace": _event(state, "finalize", outcome=outcome)}
        if state.get("cache_hit"):
            notices.append(f"cache:{state['cache_hit']}")
            _emit("final", outcome="answered")
            return {"notices": notices, "trace": _event(state, "finalize", outcome="answered", cache=True)}
        if outcome == "no_sources":
            failed = "error" in state.get("retrieval", {})
            notices.insert(0, (NOTICE_SOURCES_DOWN if failed else NOTICE_NO_SOURCES)[lang])
            answer = ""
        elif outcome == "degraded":
            notices.insert(0, NOTICE_DEGRADED[lang])
            answer = "\n".join(f"- {p['title']} [{p['citation_key']}]" for p in state.get("passages", [])[:5])
        else:
            verdict = state.get("verdict", {})
            allowed = {p["citation_key"] for p in state.get("passages", [])}
            out = await gr.check_output(answer, allowed, had_sources=bool(state.get("passages")))
            decisions += [d.as_dict() for d in out.decisions]
            blocked = out.blocked.guard if out.blocked else None
            if blocked == "content_safety":
                answer, outcome = UNSAFE[lang], "needs_review"
                notices.insert(0, NOTICE_REVIEW[lang])
                _emit("reset", reason="content_safety")
            elif blocked == "disposition" or "disposition_language" in verdict.get("reasons", []):
                answer, outcome = BLOCKED[lang], "needs_review"
                notices.insert(0, NOTICE_REVIEW[lang])
                _emit("reset", reason="output_guard")
            elif verdict.get("passed"):
                outcome = "answered"
            else:
                outcome = "needs_review"
                notices.insert(0, NOTICE_REVIEW[lang])
            if outcome == "answered" and state.get("cache_key"):
                value = {
                    "answer": answer,
                    "passages": state["passages"],
                    "verdict": verdict,
                    "answer_tier": state.get("answer_tier"),
                }
                if deps.cache is not None:
                    await deps.cache.set(str(state["cache_key"]), dumps(value), CACHE_TTL_S)
                if deps.semantic_cache is not None:
                    deps.semantic_cache.store(state["question"], _scope(state), value)
        if deps.memory is not None and state.get("understanding"):
            deps.memory.add(
                state.get("session_id"),
                Turn(
                    question=state["question"],
                    jurisdictions=state["understanding"]["jurisdictions"],
                    topics=[],
                    outcome=str(outcome),
                    cited=state.get("verdict", {}).get("cited", []),
                ),
            )
        _emit("final", outcome=outcome)
        return {
            "outcome": str(outcome),
            "answer": answer,
            "notices": notices,
            "guardrails": decisions,
            "trace": _event(state, "finalize", outcome=outcome, cost_usd=state.get("cost_usd")),
        }

    def after_guard(state: AskState) -> str:
        return "finalize" if state.get("outcome") == "refused" else "understand"

    def after_understand(state: AskState) -> str:
        return "refuse" if state["understanding"].get("intent") == "out_of_scope" else "cache_lookup"

    def after_cache(state: AskState) -> str:
        return "finalize" if state.get("cache_hit") else "retrieve"

    def after_retrieve(state: AskState) -> str:
        if not state["passages"]:
            return "no_sources"
        return "route"

    async def no_sources(state: AskState) -> AskState:
        return {"outcome": "no_sources", "trace": _event(state, "no_sources")}

    async def refuse(state: AskState) -> AskState:
        return {"outcome": "refused", "answer": REFUSAL[_lang(state)], "trace": _event(state, "refuse")}

    def after_generate(state: AskState) -> str:
        return "finalize" if state.get("outcome") == "degraded" else "verify"

    def after_verify(state: AskState) -> str:
        if state["verdict"]["passed"] or "disposition_language" in state["verdict"]["reasons"]:
            return "finalize"
        budget = _budget(state)
        if (
            state.get("answer_tier") == "fast"
            and budget.escalations < budget.limits.escalations
            and budget.can_call(3000)[0]
            and "strong" in deps.models
        ):
            return "escalate"
        return "finalize"

    g = StateGraph(AskState)
    for name, fn in [
        ("input_guard", input_guard),
        ("understand", understand),
        ("cache_lookup", cache_lookup),
        ("refuse", refuse),
        ("retrieve", retrieve),
        ("no_sources", no_sources),
        ("route", route_node),
        ("generate", generate),
        ("verify", verify),
        ("escalate", escalate),
        ("finalize", finalize),
    ]:
        g.add_node(name, fn)
    g.add_edge(START, "input_guard")
    g.add_conditional_edges("input_guard", after_guard, ["understand", "finalize"])
    g.add_conditional_edges("understand", after_understand, ["cache_lookup", "refuse"])
    g.add_conditional_edges("cache_lookup", after_cache, ["retrieve", "finalize"])
    g.add_edge("refuse", "finalize")
    g.add_conditional_edges("retrieve", after_retrieve, ["route", "no_sources"])
    g.add_edge("no_sources", "finalize")
    g.add_edge("route", "generate")
    g.add_conditional_edges("generate", after_generate, ["verify", "finalize"])
    g.add_conditional_edges("verify", after_verify, ["escalate", "finalize"])
    g.add_edge("escalate", "generate")
    g.add_edge("finalize", END)
    return g.compile()
