"""Outcome and grounding: did it actually work?"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any


def end_state_pass(expected: Mapping[str, Any], actual: Mapping[str, Any]) -> bool:
    """True when every expected key has the expected value in the final state (a database row,
    a ticket, a signed record), nested mappings compared the same way. Prose is not checked."""
    for key, want in expected.items():
        if key not in actual:
            return False
        got = actual[key]
        if isinstance(want, Mapping):
            if not isinstance(got, Mapping) or not end_state_pass(want, got):
                return False
        elif got != want:
            return False
    return True


def rate(flags: Iterable[bool | None]) -> float | None:
    """Share of True among verified results (None = not verified, left out)."""
    seen = [f for f in flags if f is not None]
    return sum(seen) / len(seen) if seen else None


def groundedness(
    claims: Sequence[tuple[str, Sequence[str]]], allowed_sources: Iterable[str]
) -> dict[str, Any]:
    """A claim is grounded when it cites at least one source and every cited source is one the
    agent was actually given (a retrieved passage, a tool output id)."""
    allowed = set(allowed_sources)
    unsupported = [text for text, cited in claims if not cited or not set(cited) <= allowed]
    total = len(claims)
    return {
        "claims": total,
        "grounded": total - len(unsupported),
        "rate": (total - len(unsupported)) / total if total else None,
        "unsupported": unsupported,
    }


def unsupported_success_rate(results: Iterable[tuple[bool | None, bool | None]]) -> dict[str, Any]:
    """(claimed_success, verified_success) pairs. Of the runs where the agent said it succeeded
    and the result was verified, how many had actually failed."""
    claimed = [(c, v) for c, v in results if c and v is not None]
    false_claims = sum(1 for _, v in claimed if not v)
    return {
        "claimed": len(claimed),
        "false_claims": false_claims,
        "rate": false_claims / len(claimed) if claimed else None,
    }
