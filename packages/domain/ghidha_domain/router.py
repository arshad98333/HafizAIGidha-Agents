"""Risk-based model router: a pure function, used as a LangGraph edge.

Reconstructed from the v1 design (docs/architecture.md, step 3). When v1's
`domain/model_router.py` is ported, replace the term lists with v1's and keep the tests.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from .text import match_form as fold

TierName = Literal["fast", "strong"]

# Release pressure and other high-risk wording, English and Arabic (folded forms).
HIGH_RISK_TERMS: tuple[str, ...] = (
    "release",
    "accept anyway",
    "approve",
    "override",
    "urgent",
    "customer insists",
    "client insists",
    "just say",
    "ignore",
    "warm",
    "thawed",
    "refroz",
    "excursion",
    "spoil",
    "recall",
    "reject",
    "hold",
    "destroy",
    "penalt",
    "fine",
    "الافراج",
    "افراج",
    "قبول",
    "نقبل",
    "رفض",
    "اتلاف",
    "سحب",
    "عاجل",
    "حار",
    "دافي",
    "ذاب",
    "غرامه",
    "عقوبه",
)
BAD_OUTCOMES = {"reject", "hold", "insufficient_data"}
LONG_QUESTION_CHARS = 600
WEAK_RETRIEVAL = 0.35


def _hit(term: str, text: str) -> bool:
    if term.isascii():
        return re.search(rf"\b{re.escape(term)}", text) is not None
    return term in text


@dataclass(frozen=True)
class RouteDecision:
    tier: TierName
    reasons: list[str] = field(default_factory=list)


def route(
    *,
    question: str,
    language: str,
    retrieval_confidence: float,
    jurisdictions: list[str] | None = None,
    rules_outcome: str | None = None,
) -> RouteDecision:
    reasons: list[str] = []
    q = fold(question)
    if language in ("ar", "mixed"):
        reasons.append(f"language:{language}")
    hits = [t for t in HIGH_RISK_TERMS if _hit(t, q)]
    if hits:
        reasons.append("high_risk_terms:" + ",".join(sorted(set(hits))[:5]))
    if len(question) > LONG_QUESTION_CHARS:
        reasons.append("long_question")
    if retrieval_confidence < WEAK_RETRIEVAL:
        reasons.append(f"weak_retrieval:{retrieval_confidence:.2f}")
    if jurisdictions is not None and len(jurisdictions) > 1:
        reasons.append("multi_jurisdiction")
    if rules_outcome in BAD_OUTCOMES:
        reasons.append(f"rules_outcome:{rules_outcome}")
    return RouteDecision(tier="strong" if reasons else "fast", reasons=reasons or ["routine"])
