"""Context engineering: assemble every model prompt from typed, budgeted sections.

Principles applied:
- **Order for caching**: stable, trusted sections first (system prompt, rule pack) so Azure
  prompt caching reuses the prefix; per-request sections after.
- **Trust boundaries**: untrusted text (user question, evidence, retrieved passages from
  user uploads, memory) is wrapped in `<data>` blocks and never placed in the system role.
- **Budgets per section**: each section has a token cap; when the total is over budget the
  lowest-priority sections are trimmed first, then dropped. Required sections never drop.
- **Provenance**: every section is labelled, so the model (and the reviewer) can tell rules,
  law, precedents and the question apart.
- **Observability**: `report` records tokens per section, what was trimmed, and the cacheable
  prefix size; it goes into the trace.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .guards import wrap_untrusted

CHARS_PER_TOKEN = 4


def tokens(text: str) -> int:
    return len(text) // CHARS_PER_TOKEN + 1


@dataclass
class Section:
    name: str
    text: str
    priority: int  # 0 = most important (kept longest)
    max_tokens: int | None = None
    role: str = "user"  # "system" sections form the cacheable prefix
    trusted: bool = True
    required: bool = False
    label: str | None = None

    def render(self) -> str:
        body = self.text if self.trusted else wrap_untrusted(self.text)
        return f"{self.label}:\n{body}" if self.label else body


@dataclass
class BuiltContext:
    messages: list[dict[str, str]]
    report: dict[str, Any] = field(default_factory=dict)


class ContextBuilder:
    def __init__(self, budget_tokens: int):
        self.budget = budget_tokens
        self.sections: list[Section] = []

    def add(self, section: Section) -> ContextBuilder:
        if section.text.strip():
            self.sections.append(section)
        return self

    @staticmethod
    def _cap(sec: Section, max_tokens: int) -> Section:
        if tokens(sec.text) <= max_tokens:
            return sec
        cut = max(0, max_tokens * CHARS_PER_TOKEN - 40)
        return Section(**{**sec.__dict__, "text": sec.text[:cut] + "\n… [trimmed to fit the context budget]"})

    def build(self) -> BuiltContext:
        secs = [self._cap(s, s.max_tokens) if s.max_tokens else s for s in self.sections]
        trimmed = [s.name for s, orig in zip(secs, self.sections, strict=True) if s.text != orig.text]
        dropped: list[str] = []
        total = sum(tokens(s.render()) for s in secs)
        # Over budget: shrink, then drop, lowest priority first (required sections stay).
        for victim in sorted(secs, key=lambda s: -s.priority):
            if total <= self.budget:
                break
            if victim.required:
                continue
            over = total - self.budget
            current = tokens(victim.render())
            if current - over >= 200:
                new = self._cap(victim, current - over)
                secs[secs.index(victim)] = new
                trimmed.append(victim.name)
            else:
                secs.remove(victim)
                dropped.append(victim.name)
            total = sum(tokens(s.render()) for s in secs)
        system = [s for s in secs if s.role == "system"]
        user = [s for s in secs if s.role != "system"]
        messages = []
        if system:
            messages.append({"role": "system", "content": "\n\n".join(s.render() for s in system)})
        messages.append({"role": "user", "content": "\n\n".join(s.render() for s in user)})
        report = {
            "budget_tokens": self.budget,
            "total_tokens": total,
            "sections": {s.name: tokens(s.render()) for s in secs},
            "cacheable_prefix_tokens": sum(tokens(s.render()) for s in system),
            "trimmed": sorted(set(trimmed)),
            "dropped": dropped,
            "untrusted": [s.name for s in secs if not s.trusted],
        }
        return BuiltContext(messages, report)
