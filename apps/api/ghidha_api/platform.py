"""Cross-cutting API pieces: correlation IDs, rate limiting, idempotency, metrics."""

from __future__ import annotations

import time
import uuid
from collections import defaultdict
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")


class CorrelationMiddleware(BaseHTTPMiddleware):
    """Accept or mint X-Correlation-ID; echo it on every response (errors included)."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        cid = request.headers.get("x-correlation-id") or str(uuid.uuid4())
        cid = "".join(ch for ch in cid if ch.isalnum() or ch in "-_")[:64] or str(uuid.uuid4())
        token = correlation_id.set(cid)
        request.state.correlation_id = cid
        try:
            response = await call_next(request)
        finally:
            correlation_id.reset(token)
        response.headers["x-correlation-id"] = cid
        return response


@dataclass
class Bucket:
    tokens: float
    updated: float


class RateLimiter:
    """Token bucket per principal. Only accepted requests consume a token (v1 finding V5:
    rejected requests used up the shared limit). Production: Azure Managed Redis + APIM."""

    def __init__(self, per_minute: int, burst: int, clock: Any = time.monotonic):
        self.rate = per_minute / 60.0
        self.burst = float(burst)
        self.clock = clock
        self.buckets: dict[str, Bucket] = {}

    def check(self, key: str) -> tuple[bool, float]:
        now = self.clock()
        b = self.buckets.get(key) or Bucket(self.burst, now)
        b.tokens = min(self.burst, b.tokens + (now - b.updated) * self.rate)
        b.updated = now
        self.buckets[key] = b
        if b.tokens >= 1:
            b.tokens -= 1
            return True, 0.0
        return False, (1 - b.tokens) / self.rate


class Idempotency:
    """Idempotency-Key → result, per principal. Prevents duplicate cases on client retry."""

    def __init__(self) -> None:
        self.results: dict[tuple[str, str], Any] = {}

    def get(self, principal: str, key: str | None) -> Any:
        return self.results.get((principal, key)) if key else None

    def put(self, principal: str, key: str | None, value: Any) -> None:
        if key:
            self.results[(principal, key)] = value


@dataclass
class Metrics:
    """In-process counters exposed at /metrics (Prometheus text format). In Azure the same
    numbers go to Application Insights through OpenTelemetry."""

    counters: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    ttft_ms: list[float] = field(default_factory=list)
    samples: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))

    def inc(self, name: str, value: float = 1.0, **labels: str) -> None:
        key = name + ("{" + ",".join(f'{k}="{v}"' for k, v in sorted(labels.items())) + "}" if labels else "")
        self.counters[key] += value

    def observe_ttft(self, ms: float | None) -> None:
        if ms is not None:
            self.ttft_ms.append(ms)
            del self.ttft_ms[:-5000]

    def observe(self, name: str, value: float | None) -> None:
        """Keep the last 5000 values of a latency series; /metrics shows its p95."""
        if value is not None:
            self.samples[name].append(value)
            del self.samples[name][:-5000]

    def p95_ttft(self) -> float | None:
        if not self.ttft_ms:
            return None
        s = sorted(self.ttft_ms)
        return s[min(len(s) - 1, int(0.95 * len(s)))]

    def render(self, extra: dict[str, float] | None = None) -> str:
        lines = [f"ghidha_{k} {v}" for k, v in sorted(self.counters.items())]
        p95 = self.p95_ttft()
        if p95 is not None:
            lines.append(f"ghidha_ask_ttft_ms_p95 {p95}")
        for name, values in sorted(self.samples.items()):
            if values:
                s = sorted(values)
                lines.append(f"ghidha_{name} {s[min(len(s) - 1, int(0.95 * len(s)))]}")
        for k, v in (extra or {}).items():
            lines.append(f"ghidha_{k} {v}")
        return "\n".join(lines) + "\n"
