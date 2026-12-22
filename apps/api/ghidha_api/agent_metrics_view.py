"""Turn what the service already records into agent_metrics runs (live, at /ops/agent-metrics,
and in evals/runners/agent_metrics_eval.py)."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from agent_metrics import Run, StreamEvent, economics, outcome, report

CITATION = re.compile(r"\[((?:[A-Z]{2}-PROFILE|RULE):[^\]\s]+)\]")
SENTENCE = re.compile(r"(?<=[.!?؟])\s+|\n+")
REVIEW_OK = {"correct": True, "partly_correct": False, "incorrect": False}


def claims_of(answer: str) -> list[tuple[str, list[str]]]:
    """Each sentence of an answer with the source keys it cites (sentences under 3 words skipped)."""
    out = []
    for sentence in SENTENCE.split(answer):
        text = CITATION.sub("", sentence).strip()
        if len(text.split()) >= 3:
            out.append((text, CITATION.findall(sentence)))
    return out


def ask_run(
    rec: Mapping[str, Any], *, success: bool | None = None, review: Mapping[str, Any] | None = None
) -> Run:
    """One answered question. Verified success, in order of trust: the caller's ground truth,
    a human review, the verifier. "Claimed" success is the agent presenting it as answered."""
    if success is None and review is not None:
        success = REVIEW_OK.get(str(review.get("verdict")))
    if success is None:
        success = bool((rec.get("verdict") or {}).get("passed")) and rec.get("outcome") == "answered"
    g = outcome.groundedness(claims_of(rec.get("answer", "")), [p["key"] for p in rec.get("passages", [])])
    ctx = rec.get("context_report") or {}
    route = rec.get("route") or {}
    return Run(
        task_id=" ".join(str(rec.get("question", rec["request_id"])).lower().split()),
        workflow=f"ask:{route.get('tier', 'none')}",
        e2e_ms=float(rec.get("total_ms") or 0.0),
        success=success,
        claimed_success=rec.get("outcome") == "answered",
        events=[StreamEvent(t, kind, "x" if content else "") for t, kind, content in rec.get("stream", [])],
        steps=len(rec.get("trace", [])),
        tokens=int(rec.get("tokens") or 0),
        cost_usd=float(rec.get("cost_usd") or 0.0),
        context_tokens=ctx.get("total_tokens"),
        context_limit=ctx.get("budget_tokens"),
        claims_total=g["claims"],
        claims_supported=g["grounded"],
        escalated=rec.get("outcome") == "needs_review",
    )


def behavioral(answers: Iterable[Mapping[str, Any]], feedback: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """User signals from sessions: rephrasing, abandonment, escalation and 7-day return."""
    answers = sorted(answers, key=lambda a: a.get("at", 0))
    down = {f["request_id"] for f in feedback if f.get("rating") == "down"}
    sessions: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    activity: dict[str, set[Any]] = defaultdict(set)
    for a in answers:
        sessions[str(a.get("session_id") or a["request_id"])].append(a)
        if a.get("user"):
            activity[str(a["user"])].add(datetime.fromtimestamp(a.get("at", 0), UTC).date())
    ended = [
        {"succeeded": s[-1].get("outcome") == "answered" and s[-1]["request_id"] not in down}
        for s in sessions.values()
    ]
    return {
        "sessions": len(sessions),
        "rephrase_rate": economics.rephrase_rate(
            [[str(a.get("question", "")) for a in s] for s in sessions.values()]
        ),
        "abandonment_rate": economics.abandonment_rate(ended),
        "escalation_rate": economics.escalation_rate(a.get("outcome") == "needs_review" for a in answers),
        "thumbs_down_rate": len(down) / len(answers) if answers else None,
        "return_7d": economics.n_day_return(activity, 7),
    }


def live_summary(
    answers: Sequence[Mapping[str, Any]],
    reviews: Mapping[str, Mapping[str, Any]],
    feedback: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    runs = [ask_run(a, review=reviews.get(a["request_id"])) for a in answers]
    return {"summary": report.summarize(runs), "behavioral": behavioral(answers, feedback)}
