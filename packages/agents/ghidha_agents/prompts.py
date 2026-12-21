"""Versioned prompt files. A prompt change is a code change with an eval diff in the PR."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path

PROMPT_DIR = Path(__file__).parent / "prompts"


@dataclass(frozen=True)
class Prompt:
    id: str
    version: str
    text: str

    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"


@cache
def load(prompt_id: str) -> Prompt:
    raw = (PROMPT_DIR / f"{prompt_id}.md").read_text(encoding="utf-8")
    if not raw.startswith("---"):
        raise ValueError(f"{prompt_id}: missing version header")
    _, header, body = raw.split("---", 2)
    meta = dict(line.split(":", 1) for line in header.strip().splitlines())
    meta = {k.strip(): v.strip() for k, v in meta.items()}
    if meta.get("id") != prompt_id or not meta.get("version"):
        raise ValueError(f"{prompt_id}: bad header {meta}")
    return Prompt(id=prompt_id, version=meta["version"], text=body.strip())
