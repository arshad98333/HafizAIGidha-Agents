"""Streaming and latency: where time-to-first-token lives."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from itertools import pairwise
from typing import Any

from .models import StreamEvent


def percentile(values: Sequence[float], q: float) -> float | None:
    """Linear interpolation between closest ranks (NumPy's default). q in [0, 100]."""
    if not values:
        return None
    if not 0 <= q <= 100:
        raise ValueError("q must be between 0 and 100")
    s = sorted(values)
    pos = (len(s) - 1) * q / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def _blank(text: str) -> bool:
    return not text.strip()


def ttft(
    events: Iterable[StreamEvent],
    *,
    content_kinds: frozenset[str] = frozenset({"token"}),
    is_filler: Callable[[str], bool] = _blank,
) -> dict[str, float | None]:
    """First event vs first *content* token. A stream that emits a status line or filler text
    while a slow tool call blocks the answer looks fast on `first_event_ms` and slow on
    `first_content_ms`; `filler_gap_ms` is the difference (the "lie")."""
    first_event = first_content = None
    for e in sorted(events, key=lambda e: e.t_ms):
        if first_event is None:
            first_event = e.t_ms
        if e.kind in content_kinds and not is_filler(e.text):
            first_content = e.t_ms
            break
    gap = None if first_event is None or first_content is None else first_content - first_event
    return {"first_event_ms": first_event, "first_content_ms": first_content, "filler_gap_ms": gap}


def itl(
    events: Iterable[StreamEvent],
    *,
    content_kinds: frozenset[str] = frozenset({"token"}),
    stall_ms: float = 500.0,
) -> dict[str, float | int | None]:
    """Inter-token latency over content tokens: smoothness after the first token."""
    times = sorted(e.t_ms for e in events if e.kind in content_kinds)
    gaps = [b - a for a, b in pairwise(times)]
    if not gaps:
        return {
            "n": 0,
            "mean_ms": None,
            "p50_ms": None,
            "p95_ms": None,
            "max_ms": None,
            "jitter_ms": None,
            "stalls": 0,
        }
    return {
        "n": len(gaps),
        "mean_ms": statistics.fmean(gaps),
        "p50_ms": percentile(gaps, 50),
        "p95_ms": percentile(gaps, 95),
        "max_ms": max(gaps),
        "jitter_ms": statistics.pstdev(gaps),
        "stalls": sum(g > stall_ms for g in gaps),
    }


def e2e_by_workflow(samples: Iterable[tuple[str, float]]) -> dict[str, dict[str, Any]]:
    """End-to-end latency per workflow (tool time, retries and network included in the
    samples). A single global percentile hides a slow workflow behind a fast, busy one."""
    by: dict[str, list[float]] = defaultdict(list)
    for workflow, ms in samples:
        by[workflow].append(ms)
    return {
        wf: {
            "n": len(v),
            "p50_ms": percentile(v, 50),
            "p95_ms": percentile(v, 95),
            "p99_ms": percentile(v, 99),
        }
        for wf, v in sorted(by.items())
    }
