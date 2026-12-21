"""Per-request budgets. Live in graph state; every node checks before spending."""

from __future__ import annotations

import time

from pydantic import BaseModel, Field


class BudgetLimits(BaseModel):
    model_calls: int
    tokens: int
    seconds: float
    escalations: int


ASK_LIMITS = BudgetLimits(model_calls=4, tokens=12_000, seconds=20.0, escalations=1)
CASE_LIMITS = BudgetLimits(model_calls=20, tokens=25_000, seconds=60.0, escalations=2)


class Budget(BaseModel):
    limits: BudgetLimits = ASK_LIMITS
    model_calls: int = 0
    failed_attempts: int = 0
    tokens: int = 0
    escalations: int = 0
    started_at: float = Field(default_factory=time.monotonic)

    def elapsed(self) -> float:
        return time.monotonic() - self.started_at

    def can_call(self, est_tokens: int = 0) -> tuple[bool, str | None]:
        if self.model_calls >= self.limits.model_calls:
            return False, "budget:model_calls"
        if self.tokens + est_tokens > self.limits.tokens:
            return False, "budget:tokens"
        if self.elapsed() > self.limits.seconds:
            return False, "budget:seconds"
        return True, None

    def spend(self, tokens: int) -> Budget:
        return self.model_copy(update={"model_calls": self.model_calls + 1, "tokens": self.tokens + tokens})
