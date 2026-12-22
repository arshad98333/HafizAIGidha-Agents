"""Trajectory and reliability: how did the agent behave?"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from math import comb
from typing import Any

from .models import ToolCall

_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "array": (list, tuple),
    "object": (dict,),
}


@dataclass(frozen=True)
class ExpectedCall:
    """A tool the task needs, with a JSON-Schema subset for its arguments:
    {"required": [...], "properties": {"name": {"type": "string" | "integer" | ...}}}."""

    name: str
    schema: Mapping[str, Any] = field(default_factory=dict)


def args_valid(args: Mapping[str, Any], schema: Mapping[str, Any]) -> bool:
    if any(k not in args for k in schema.get("required", [])):
        return False
    for key, spec in schema.get("properties", {}).items():
        if key not in args or "type" not in spec:
            continue
        value = args[key]
        allowed = _TYPES[spec["type"]]
        if isinstance(value, bool) and bool not in allowed:  # bool is an int in Python
            return False
        if not isinstance(value, allowed):
            return False
    if schema.get("additionalProperties") is False:
        return set(args) <= set(schema.get("properties", {}))
    return True


def _lcs(a: Sequence[str], b: Sequence[str]) -> int:
    row = [0] * (len(b) + 1)
    for x in a:
        prev = 0
        for j, y in enumerate(b, 1):
            cur = row[j]
            row[j] = prev + 1 if x == y else max(row[j], row[j - 1])
            prev = cur
    return row[-1]


def tool_call_correctness(calls: Sequence[ToolCall], expected: Sequence[ExpectedCall]) -> dict[str, Any]:
    """Right tool (precision over calls, recall over expected), valid arguments for the tools
    that were expected, and order (longest common subsequence of names / expected length)."""
    names = [c.name for c in calls]
    want = [e.name for e in expected]
    schemas = {e.name: e.schema for e in expected}
    expected_calls = [c for c in calls if c.name in schemas]
    return {
        "calls": len(calls),
        "right_tool_precision": len(expected_calls) / len(calls) if calls else None,
        "right_tool_recall": sum(1 for n in set(want) if n in names) / len(set(want)) if want else None,
        "valid_args_rate": (
            sum(args_valid(c.args, schemas[c.name]) for c in expected_calls) / len(expected_calls)
            if expected_calls
            else None
        ),
        "order_score": _lcs(want, names) / len(want) if want else None,
        "exact_sequence": names == want,
    }


def _key(c: ToolCall) -> str:
    return c.name + json.dumps(c.args, sort_keys=True, default=str)


def _counts(calls: Sequence[ToolCall], loop_threshold: int) -> Counter[str]:
    """Raw counts for ONE run: repeats only mean something inside a single trajectory."""
    n = len(calls)
    same = Counter(_key(c) for c in calls)
    failed = [i for i, c in enumerate(calls) if not c.ok]
    kinds = Counter((c.error or "error") for c in calls if not c.ok)
    return Counter(
        calls=n,
        redundant=sum(v - 1 for v in same.values()),
        loops=sum(1 for v in same.values() if v >= loop_threshold),
        failed=len(failed),
        schema=kinds.get("schema", 0),
        timeout=kinds.get("timeout", 0),
        retries=sum(1 for i in failed if i + 1 < n and calls[i + 1].name == calls[i].name),
        recovered=sum(1 for i in failed if any(c.ok and c.name == calls[i].name for c in calls[i + 1 :])),
    )


def reliability(calls: Sequence[ToolCall], *, loop_threshold: int = 3) -> dict[str, Any]:
    """Redundant calls (same tool, same arguments, again), loops (one identical call made
    `loop_threshold` times or more), error kinds and recovery (a failed tool later succeeds),
    for one run's calls."""
    return reliability_across([calls], loop_threshold=loop_threshold)


def reliability_across(runs: Iterable[Sequence[ToolCall]], *, loop_threshold: int = 3) -> dict[str, Any]:
    """The same rates over many runs: counted inside each run, then added up, so the same
    correct call made once in each of k trials is not mistaken for a repeat."""
    c: Counter[str] = Counter()
    for calls in runs:
        c.update(_counts(calls, loop_threshold))
    n = c["calls"]

    def share(x: int) -> float | None:
        return x / n if n else None

    return {
        "calls": n,
        "redundant_rate": share(c["redundant"]),
        "loops": c["loops"],
        "error_rate": share(c["failed"]),
        "schema_error_rate": share(c["schema"]),
        "timeout_rate": share(c["timeout"]),
        "retries": c["retries"],
        "recovery_rate": c["recovered"] / c["failed"] if c["failed"] else None,
    }


def context_utilization(
    used: int, limit: int, *, warn: float = 0.8, critical: float = 0.95
) -> dict[str, Any]:
    """Early warning before compaction or truncation silently drops instructions."""
    if limit <= 0:
        raise ValueError("limit must be positive")
    ratio = used / limit
    level = "critical" if ratio >= critical else "warn" if ratio >= warn else "ok"
    return {"used": used, "limit": limit, "ratio": ratio, "level": level}


def pass_at_k(n: int, c: int, k: int) -> float:
    """Chance that at least one of k samples succeeds, from n trials with c successes
    (unbiased estimator, Chen et al. 2021). Measures whether the agent *can* succeed."""
    _check(n, c, k)
    return 1.0 if n - c < k else 1.0 - comb(n - c, k) / comb(n, k)


def pass_hat_k(n: int, c: int, k: int) -> float:
    """Chance that all k samples succeed (pass^k, tau-bench). Measures whether it succeeds
    *every time*; it falls fast when a task passes only sometimes."""
    _check(n, c, k)
    return comb(c, k) / comb(n, k)


def _check(n: int, c: int, k: int) -> None:
    if not (0 <= c <= n and 1 <= k <= n):
        raise ValueError("need 0 <= c <= n and 1 <= k <= n")
