"""Resilience primitives for model calls: timeouts, circuit breakers, cost accounting.

APIM owns retries and region failover (ADR 0005). The app adds:
- a total timeout and a first-token timeout per call, so a slow model falls through to the
  next tier instead of hanging the stream;
- an in-process circuit breaker per tier, so after repeated failures the graph skips a dead
  tier for a cool-down instead of paying its timeout on every request.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from pydantic import BaseModel


@dataclass
class CircuitBreaker:
    failure_threshold: int = 3
    cooldown_s: float = 30.0
    failures: int = 0
    opened_at: float | None = None
    clock: object = field(default=time.monotonic, repr=False)

    def _now(self) -> float:
        return self.clock()  # type: ignore[operator,no-any-return]

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        if self._now() - self.opened_at >= self.cooldown_s:
            return "half_open"
        return "open"

    def allow(self) -> bool:
        return self.state != "open"

    def success(self) -> None:
        self.failures = 0
        self.opened_at = None

    def failure(self) -> None:
        self.failures += 1
        if self.state == "half_open" or self.failures >= self.failure_threshold:
            self.opened_at = self._now()


class Breakers:
    """One breaker per model tier, shared by all requests in the process."""

    def __init__(self, failure_threshold: int = 3, cooldown_s: float = 30.0):
        self.failure_threshold = failure_threshold
        self.cooldown_s = cooldown_s
        self._b: dict[str, CircuitBreaker] = {}

    def get(self, tier: str) -> CircuitBreaker:
        if tier not in self._b:
            self._b[tier] = CircuitBreaker(self.failure_threshold, self.cooldown_s)
        return self._b[tier]

    def snapshot(self) -> dict[str, str]:
        return {k: v.state for k, v in self._b.items()}


class Price(BaseModel):
    input_per_1k: float
    cached_input_per_1k: float
    output_per_1k: float


# Placeholder list prices in USD per 1K tokens; set the real ones in config per deployment.
DEFAULT_PRICES: dict[str, Price] = {
    "fast": Price(input_per_1k=0.00025, cached_input_per_1k=0.000025, output_per_1k=0.002),
    "strong": Price(input_per_1k=0.00125, cached_input_per_1k=0.000125, output_per_1k=0.01),
    "alternate": Price(input_per_1k=0.001, cached_input_per_1k=0.001, output_per_1k=0.004),
}


def cost_usd(
    tier: str,
    input_tokens: int,
    cached_tokens: int,
    output_tokens: int,
    prices: dict[str, Price] | None = None,
) -> float:
    p = (prices or DEFAULT_PRICES).get(tier)
    if p is None:
        return 0.0
    fresh = max(0, input_tokens - cached_tokens)
    return round(
        fresh / 1000 * p.input_per_1k
        + cached_tokens / 1000 * p.cached_input_per_1k
        + output_tokens / 1000 * p.output_per_1k,
        6,
    )
