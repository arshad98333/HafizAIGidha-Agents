"""Economics and user signals: can you afford it, and do people come back?"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from itertools import pairwise
from typing import Any

from .latency import percentile


def cost_per_success(costs: Iterable[float], successes: int, overhead: float = 0.0) -> float | None:
    """Everything spent (failed attempts, retries, judges and other overhead) divided by the
    tasks that actually succeeded. None when nothing succeeded: the cost is unbounded."""
    total = sum(costs) + overhead
    return total / successes if successes else None


def distribution(values: Sequence[float]) -> dict[str, float | None]:
    return {
        "mean": sum(values) / len(values) if values else None,
        "p50": percentile(values, 50),
        "p95": percentile(values, 95),
    }


def drift(current: float, baseline: float) -> float | None:
    """Relative change against a baseline (0.25 = 25% more). Steps and tokens per task usually
    drift up before accuracy visibly drops."""
    return None if baseline == 0 else (current - baseline) / baseline


_WORD = re.compile(r"\w+", re.UNICODE)


def _jaccard(a: str, b: str) -> float:
    sa, sb = set(_WORD.findall(a.lower())), set(_WORD.findall(b.lower()))
    return len(sa & sb) / len(sa | sb) if sa | sb else 0.0


def rephrase_rate(sessions: Iterable[Sequence[str]], *, threshold: float = 0.5) -> float | None:
    """Share of follow-up user turns that restate the previous one (word overlap >= threshold):
    a sign the first answer missed. Works for Arabic and English (Unicode word tokens)."""
    pairs = rephrased = 0
    for turns in sessions:
        for prev, cur in pairwise(turns):
            pairs += 1
            rephrased += _jaccard(prev, cur) >= threshold
    return rephrased / pairs if pairs else None


def abandonment_rate(sessions: Iterable[Mapping[str, Any]]) -> float | None:
    """Sessions that ended without a successful outcome, `{"succeeded": bool}` each."""
    items = list(sessions)
    return sum(not s.get("succeeded") for s in items) / len(items) if items else None


def escalation_rate(escalated: Iterable[bool]) -> float | None:
    flags = list(escalated)
    return sum(flags) / len(flags) if flags else None


def n_day_return(activity: Mapping[str, Iterable[date]], n: int) -> float | None:
    """Share of users active again within n days after their first day."""
    users = 0
    returned = 0
    for days in activity.values():
        ds = sorted(set(days))
        if not ds:
            continue
        users += 1
        returned += any(0 < (d - ds[0]).days <= n for d in ds[1:])
    return returned / users if users else None
