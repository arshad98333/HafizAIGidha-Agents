"""Long-term memory: what the system is allowed to remember across requests.

Memory architecture of the project (docs/ai-engineering.md):

| Layer        | What                                   | Where                         | Lifetime        |
|--------------|----------------------------------------|-------------------------------|-----------------|
| Working      | graph state for one request / case     | LangGraph state + checkpointer| request / case  |
| Short-term   | last turns of a conversation           | SessionMemory (Redis)         | 1 h TTL         |
| Episodic     | precedents: human overrides & changes  | LongTermMemory (Postgres)     | 365 d TTL       |
| Semantic     | law, standards, rules                  | corpus (AI Search), rule pack | corpus version  |
| Procedural   | how to behave                          | versioned prompts             | release         |
| Lessons      | reviewer corrections of answers        | LongTermMemory → golden set   | 365 d / forever |

Write policy (enforced by the guardrail pipeline): only items approved by a named human are
stored; tenant-scoped; PII is refused; every item has a source and an expiry. Recall is
advisory context: precedents are shown to the drafting model and the officer, but they are
never citable sources and can never change an outcome.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Literal

from .guardrails import Decision, GuardrailPipeline

Kind = Literal["precedent", "lesson"]
YEAR_S = 365 * 24 * 3600


@dataclass
class MemoryItem:
    tenant_id: str
    kind: Kind
    text: str
    product: str | None
    jurisdiction: str | None
    source: str  # case_id or request_id
    approved_by: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    created_at: float = field(default_factory=time.time)
    expires_at: float = field(default_factory=lambda: time.time() + YEAR_S)


class MemoryRejected(Exception):
    def __init__(self, decision: Decision):
        super().__init__(decision.reason or decision.guard)
        self.decision = decision


class LongTermMemory:
    """In-process implementation; the Postgres adapter keeps the same methods."""

    def __init__(self, guardrails: GuardrailPipeline):
        self.guardrails = guardrails
        self.items: dict[str, MemoryItem] = {}

    def write(self, item: MemoryItem) -> MemoryItem:
        decision = self.guardrails.check_memory_write(item.text, item.approved_by, item.tenant_id)
        if decision.action == "block":
            raise MemoryRejected(decision)
        self.items[item.id] = item
        return item

    def recall(
        self,
        tenant_id: str,
        *,
        product: str | None = None,
        jurisdiction: str | None = None,
        kind: Kind | None = None,
        k: int = 3,
    ) -> list[MemoryItem]:
        now = time.time()
        hits = []
        for it in self.items.values():
            if it.tenant_id != tenant_id or it.expires_at < now or (kind and it.kind != kind):
                continue
            score = (product is not None and it.product == product) * 2 + (
                jurisdiction is not None and it.jurisdiction == jurisdiction
            )
            if product is None and jurisdiction is None:
                score = 1
            if score:
                hits.append((score, it.created_at, it))
        hits.sort(key=lambda h: (h[0], h[1]), reverse=True)
        return [h[2] for h in hits[:k]]

    def forget(self, item_id: str, tenant_id: str) -> bool:
        """Right to erasure / bad memory: delete one item (tenant-checked)."""
        it = self.items.get(item_id)
        if it is None or it.tenant_id != tenant_id:
            return False
        del self.items[item_id]
        return True
