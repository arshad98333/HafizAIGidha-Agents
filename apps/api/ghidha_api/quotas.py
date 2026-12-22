"""Per-account token allowances: a daily and a monthly limit for every signed-in account.

    GET /me/usage    the caller's tokens used today and this month, limits and reset times

Every model call (answer, judge, case drafting, ...) is metered against the account that made the
request: `MeteredChatModel` wraps each model and adds the call's input + output tokens to the
account in `current_account`. Model-calling endpoints check the allowance before they start, so a
request that is already running finishes even if it crosses the limit (at most one request over).

Limits come from settings (GHIDHA_TOKEN_LIMIT_DAILY / _MONTHLY); an admin can override them per
account on the Users page (null = the default, 0 = no model use). Periods are UTC calendar days
and months. Counters live in Redis when it is configured, so every replica sees the same numbers;
otherwise in memory (local runs, tests). A counter outage fails open: the request runs and the
failure is logged and counted, because refusing everyone when the cache blips is worse than a
short window without metering.
"""

from __future__ import annotations

import logging
import time
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from ghidha_ports.models import ModelResult

log = logging.getLogger("ghidha.quotas")

# The account whose request is running. Set by the API before it invokes a graph; asyncio tasks
# the graph starts inherit it, so every model call inside the request is charged to this account.
current_account: ContextVar[str | None] = ContextVar("current_account", default=None)

DAY_TTL_S = 2 * 86400  # keep yesterday's counter briefly for the usage view
MONTH_TTL_S = 32 * 86400


class UsageCounter(Protocol):
    async def add(self, keys: list[tuple[str, int]], tokens: int) -> None: ...

    async def get(self, keys: list[str]) -> list[int]: ...


class MemoryUsageCounter:
    """One process only: local runs and tests."""

    def __init__(self) -> None:
        self.values: dict[str, int] = {}

    async def add(self, keys: list[tuple[str, int]], tokens: int) -> None:
        for key, _ in keys:
            self.values[key] = self.values.get(key, 0) + tokens

    async def get(self, keys: list[str]) -> list[int]:
        return [self.values.get(k, 0) for k in keys]


@dataclass(frozen=True)
class Period:
    name: str  # "daily" | "monthly"
    key: str
    resets_at: float  # epoch seconds (UTC boundary)
    ttl_s: int


def periods(email: str, now: float | None = None) -> list[Period]:
    t = datetime.fromtimestamp(time.time() if now is None else now, UTC)
    day_start = t.replace(hour=0, minute=0, second=0, microsecond=0)
    next_day = day_start.timestamp() + 86400
    month_start = day_start.replace(day=1)
    next_month = (
        month_start.replace(year=t.year + 1, month=1)
        if t.month == 12
        else month_start.replace(month=t.month + 1)
    ).timestamp()
    who = email.strip().lower()
    return [
        Period("daily", f"usage:{who}:d:{t:%Y%m%d}", next_day, DAY_TTL_S),
        Period("monthly", f"usage:{who}:m:{t:%Y%m}", next_month, MONTH_TTL_S),
    ]


@dataclass(frozen=True)
class Limits:
    daily: int
    monthly: int


class TokenLimitReached(Exception):
    def __init__(self, period: Period, used: int, limit: int) -> None:
        super().__init__(f"{period.name} token limit reached")
        self.period = period
        self.used = used
        self.limit = limit


class Quotas:
    def __init__(self, counter: UsageCounter, metrics: Any = None) -> None:
        self.counter = counter
        self.metrics = metrics

    def _failed(self, what: str, exc: Exception) -> None:
        log.warning("usage_counter_failed", extra={"op": what, "reason": type(exc).__name__})
        if self.metrics is not None:
            self.metrics.inc("usage_counter_errors_total", op=what)

    async def usage(self, email: str, limits: Limits, now: float | None = None) -> dict[str, Any]:
        ps = periods(email, now)
        try:
            used = await self.counter.get([p.key for p in ps])
        except Exception as exc:
            self._failed("get", exc)
            used = [0 for _ in ps]
        out: dict[str, Any] = {}
        for p, u in zip(ps, used, strict=True):
            limit = limits.daily if p.name == "daily" else limits.monthly
            out[p.name] = {
                "used": int(u),
                "limit": limit,
                "remaining": max(0, limit - int(u)),
                "resets_at": p.resets_at,
            }
        return out

    async def check(self, email: str, limits: Limits, now: float | None = None) -> None:
        """Raise TokenLimitReached when either allowance is used up (monthly reported first)."""
        view = await self.usage(email, limits, now)
        for p in reversed(periods(email, now)):  # monthly, then daily: the longer wait is the news
            v = view[p.name]
            if v["used"] >= v["limit"]:
                if self.metrics is not None:
                    self.metrics.inc("token_limit_reached_total", period=p.name)
                raise TokenLimitReached(p, v["used"], v["limit"])

    async def record(self, email: str, tokens: int, now: float | None = None) -> None:
        if tokens <= 0:
            return
        try:
            await self.counter.add([(p.key, p.ttl_s) for p in periods(email, now)], tokens)
        except Exception as exc:
            self._failed("add", exc)


class MeteredChatModel:
    """A ChatModel that charges each call's tokens to `current_account`. Calls made outside a
    signed-in request (evals, start-up) are not charged."""

    _OWN = frozenset({"inner", "quotas"})

    def __init__(self, inner: Any, quotas: Quotas) -> None:
        object.__setattr__(self, "inner", inner)
        object.__setattr__(self, "quotas", quotas)

    # Transparent: reads and writes of anything else (tier, deployment, test switches) go to the
    # wrapped model, so the wrapper never holds a stale copy of the model's settings.
    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name in self._OWN:
            object.__setattr__(self, name, value)
        else:
            setattr(self.inner, name, value)

    async def complete(self, messages: Any, **kw: Any) -> ModelResult:
        result: ModelResult = await self.inner.complete(messages, **kw)
        account = current_account.get()
        if account:
            await self.quotas.record(account, result.usage.total)
        return result


def meter(models: dict[str, Any], quotas: Quotas) -> dict[str, Any]:
    return {
        k: v if isinstance(v, MeteredChatModel) else MeteredChatModel(v, quotas) for k, v in models.items()
    }
