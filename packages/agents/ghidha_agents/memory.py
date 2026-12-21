"""Short-term conversation memory for Ask (per session).

Data minimisation: a turn stores the redacted question, the detected jurisdictions and
topics, the outcome and the cited keys, never the full answer. History is pruned to the
last `max_turns` turns. Memory is used in code only (no extra model call) to resolve
follow-ups such as "and in Qatar?" or "ماذا عن السعودية؟".
Production: Azure Managed Redis with a TTL, same interface.
"""

from __future__ import annotations

import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

FOLLOW_UP = re.compile(
    r"^\s*(and|what about|how about|same for|also|in)\b|^\s*(و|ماذا عن|وماذا عن|طيب|وفي|نفس)",
    re.I,
)


@dataclass
class Turn:
    question: str
    jurisdictions: list[str]
    topics: list[str]
    outcome: str
    cited: list[str]
    at: float = field(default_factory=time.time)


class SessionMemory:
    def __init__(self, max_turns: int = 5, ttl_s: int = 3600):
        self.max_turns = max_turns
        self.ttl_s = ttl_s
        self._turns: dict[str, list[Turn]] = defaultdict(list)

    def history(self, session_id: str | None) -> list[Turn]:
        if not session_id:
            return []
        now = time.time()
        turns = [t for t in self._turns.get(session_id, []) if now - t.at < self.ttl_s]
        self._turns[session_id] = turns
        return list(turns)

    def add(self, session_id: str | None, turn: Turn) -> None:
        if not session_id:
            return
        turns = self._turns[session_id]
        turns.append(turn)
        del turns[: -self.max_turns]


def contextualize(question: str, jurisdictions: list[str], history: list[Turn]) -> dict[str, Any]:
    """Resolve a follow-up from the previous turn. Returns jurisdictions, an extra retrieval
    query and what was inherited (for the trace)."""
    if not history:
        return {"jurisdictions": jurisdictions, "extra_query": None, "inherited": []}
    last = history[-1]
    inherited: list[str] = []
    juris = list(jurisdictions)
    if not juris and last.jurisdictions:
        juris = list(last.jurisdictions)
        inherited.append("jurisdictions")
    short = len(question.split()) <= 6
    extra = None
    if FOLLOW_UP.search(question) or short:
        extra = f"{last.question} {question}"
        inherited.append("topic")
    return {"jurisdictions": juris, "extra_query": extra, "inherited": inherited}
