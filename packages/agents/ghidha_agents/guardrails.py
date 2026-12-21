"""Guardrail pipeline: one place for input, tool, output and memory-write checks.

Every check returns a `Decision` (allow / redact / flag / block, with a reason). Decisions
are appended to the request's audit trail and emitted as trace spans, so a reviewer can see
exactly which guard acted and why. Policy values live in `Policy`; tighten them per tenant.

Layers (defence in depth; no single guard is trusted alone):
  input   length · PII redaction · Prompt Shields (injection/jailbreak)
  tool    allowlist · per-run call cap · scope (tenant injected, never model-chosen)
  output  citations only from supplied keys · no disposition language · Content Safety
  memory  human approver required · no PII · tenant-scoped · TTL
And the structural guard that matters most: outcomes come only from the rules engine.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from ghidha_ports.ports import OutputScreen, PromptShield

from . import guards
from .tracing import span

Stage = Literal["input", "tool", "output", "memory"]
Action = Literal["allow", "redact", "flag", "block"]


@dataclass(frozen=True)
class Decision:
    guard: str
    stage: Stage
    action: Action
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Policy:
    max_question_chars: int = guards.MAX_QUESTION_CHARS
    redact_pii: bool = True
    block_prompt_attacks: bool = True
    block_disposition: bool = True
    require_citations: bool = True
    max_tool_calls_per_run: int = 8
    max_calls_per_tool: int = 4
    denied_tools: set[str] = field(default_factory=set)


@dataclass
class InputResult:
    text: str
    decisions: list[Decision]
    blocked: Decision | None


@dataclass
class OutputResult:
    decisions: list[Decision]
    blocked: Decision | None
    flags: list[str]


class GuardrailPipeline:
    def __init__(
        self, shield: PromptShield, output_screen: OutputScreen | None = None, policy: Policy | None = None
    ):
        self.shield = shield
        self.output_screen = output_screen
        self.policy = policy or Policy()

    async def check_input(self, text: str, documents: list[str] | None = None) -> InputResult:
        decisions: list[Decision] = []
        with span("guardrail input") as sp:
            if len(text) > self.policy.max_question_chars:
                d = Decision(
                    "length", "input", "block", f"{len(text)} > {self.policy.max_question_chars} chars"
                )
                sp.set_attribute("ghidha.guardrail.blocked", d.guard)
                return InputResult(text, [d], d)
            if self.policy.redact_pii:
                text, found = guards.redact_pii(text)
                decisions.append(
                    Decision("pii", "input", "redact" if found else "allow", ",".join(found) or None)
                )
            if self.policy.block_prompt_attacks and await self.shield.attack_detected(text, documents or []):
                d = Decision("prompt_shield", "input", "block", "prompt attack detected")
                sp.set_attribute("ghidha.guardrail.blocked", d.guard)
                return InputResult(text, [*decisions, d], d)
            decisions.append(Decision("prompt_shield", "input", "allow"))
            return InputResult(text, decisions, None)

    def check_tool_call(self, tool: str, counts: dict[str, int]) -> Decision:
        if tool in self.policy.denied_tools:
            return Decision("tool_policy", "tool", "block", f"{tool} is denied by policy")
        if sum(counts.values()) >= self.policy.max_tool_calls_per_run:
            return Decision("tool_budget", "tool", "block", "too many tool calls in this run")
        if counts.get(tool, 0) >= self.policy.max_calls_per_tool:
            return Decision("tool_budget", "tool", "block", f"{tool} called {counts[tool]} times")
        return Decision("tool_policy", "tool", "allow")

    async def check_output(self, answer: str, allowed_keys: set[str], *, had_sources: bool) -> OutputResult:
        decisions: list[Decision] = []
        flags: list[str] = []
        with span("guardrail output") as sp:
            cited = guards.citations(answer)
            unknown = [c for c in cited if c not in allowed_keys]
            if unknown:
                decisions.append(Decision("citations", "output", "flag", f"unknown keys: {unknown[:5]}"))
                flags.append("unknown_citation")
            elif self.policy.require_citations and had_sources and not cited:
                decisions.append(Decision("citations", "output", "flag", "no citations"))
                flags.append("no_citations")
            else:
                decisions.append(Decision("citations", "output", "allow"))
            blocked = None
            if self.output_screen is not None:
                harms = await self.output_screen.harmful(answer)
                if harms:
                    blocked = Decision("content_safety", "output", "block", ",".join(harms))
                    decisions.append(blocked)
            if blocked is None and self.policy.block_disposition and guards.recommends_disposition(answer):
                blocked = Decision("disposition", "output", "block", "recommends release/acceptance")
                decisions.append(blocked)
                flags.append("disposition_language")
            if blocked is not None:
                sp.set_attribute("ghidha.guardrail.blocked", blocked.guard)
            return OutputResult(decisions, blocked, flags)

    def check_memory_write(self, text: str, approved_by: str | None, tenant_id: str | None) -> Decision:
        if not approved_by:
            return Decision("memory_approval", "memory", "block", "only human-approved items are stored")
        if not tenant_id:
            return Decision("memory_scope", "memory", "block", "tenant required")
        _, found = guards.redact_pii(text)
        if found:
            return Decision("memory_pii", "memory", "block", f"contains {','.join(found)}")
        return Decision("memory_policy", "memory", "allow")
