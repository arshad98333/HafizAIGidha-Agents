"""The v1 guardrail rule pack (85 rules), always in context as a cached prompt prefix.

The rules are read from `GHIDHA_RULE_PACK_DIR` (default `data/sources/guardrails/`, not yet
in the repo): one JSON file per jurisdiction or one combined file, a list of objects with at
least `id` and `text`. A missing folder is allowed: the pack is empty and every answer carries
the `rule_pack_missing` notice.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel


class Rule(BaseModel):
    id: str
    text: str
    jurisdiction: str = "GCC"
    text_ar: str | None = None


class RulePack(BaseModel):
    version: str
    rules: list[Rule]

    @property
    def loaded(self) -> bool:
        return bool(self.rules)

    def ids(self) -> set[str]:
        return {r.id for r in self.rules}

    def render(self) -> str:
        """Stable text for the prompt prefix. Order is fixed so prompt caching applies."""
        if not self.rules:
            return "RULE PACK: not loaded. Do not cite rule IDs."
        lines = [f"RULE PACK {self.version} ({len(self.rules)} rules). Cite as [RULE:<id>]."]
        for r in sorted(self.rules, key=lambda r: r.id):
            lines.append(f"[RULE:{r.id}] ({r.jurisdiction}) {r.text}")
        return "\n".join(lines)


def load_rule_pack(directory: Path) -> RulePack:
    rules: list[Rule] = []
    if directory.exists():
        for path in sorted(directory.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            items = data.get("rules", data) if isinstance(data, dict) else data
            for item in items:
                rules.append(
                    Rule(
                        id=str(item.get("id") or item.get("rule_id")),
                        text=str(item.get("text") or item.get("description") or item.get("rule")),
                        jurisdiction=str(item.get("jurisdiction") or item.get("country") or "GCC"),
                        text_ar=item.get("text_ar"),
                    )
                )
    return RulePack(version=f"v1-port-{len(rules)}", rules=rules)
