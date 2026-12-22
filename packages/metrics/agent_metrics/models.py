"""Plain records the metrics read. Build them from any framework's traces or logs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class StreamEvent:
    """One streamed event. `kind` is "token" for answer text; anything else ("status", "tool",
    "passages", "heartbeat") is not content and never counts as the first token."""

    t_ms: float  # since the request started
    kind: str
    text: str = ""


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: Mapping[str, Any] = field(default_factory=dict)
    ok: bool = True
    error: str | None = None  # "schema" | "timeout" | "error" | free text
    t_ms: float | None = None


@dataclass
class Run:
    """One attempt at one task."""

    task_id: str
    workflow: str
    e2e_ms: float
    success: bool | None = None  # verified end state; None = not verified
    claimed_success: bool | None = None  # what the agent said
    events: list[StreamEvent] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    steps: int = 0
    tokens: int = 0
    cost_usd: float | None = None  # None = not measured (reported as n/a, never as free)
    overhead_cost_usd: float = 0.0  # judges, verifiers, retries billed outside the run
    context_tokens: int | None = None
    context_limit: int | None = None
    claims_total: int = 0
    claims_supported: int = 0
    escalated: bool = False
