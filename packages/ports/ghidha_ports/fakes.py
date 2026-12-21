"""Deterministic fakes for tests and offline runs. No network, no cost.

FakeChatModel answers by purpose:
- understand: JSON rewrite (intent configurable)
- generate:   a short answer citing the first passages it was given
- judge:      every claim supported unless `judge_supported=False`
- draft:      a bilingual memo JSON citing the supplied RULE/PROFILE keys
- extract:    fields copied from the note text (key: value lines)
Failure injection: `fail_on` purposes ("*" = all), `fail_times` (fail the first N calls,
then recover), `delay_s` before the first token, `stall` (never send a token).
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, ClassVar

from .models import ModelResult, Tier, Usage
from .ports import Message, ModelError, TokenSink

_KEY_LINE = re.compile(r"^\[((?:[A-Z]{2}-[A-Z]+|RULE):[^\]]+)\]", re.M)
_ANY_KEY = re.compile(r"\[((?:[A-Z]{2}-[A-Z]+|RULE):[^\]\s]+)\]")


class FakeChatModel:
    def __init__(
        self,
        tier: Tier,
        *,
        fail_on: set[str] | None = None,
        fail_times: int = 0,
        bad_citation: bool = False,
        judge_supported: bool = True,
        answer_text: str | None = None,
        memo_override: dict[str, Any] | None = None,
        intent: str = "regulation",
        delay_s: float = 0.0,
        stall: bool = False,
        cached_tokens: int = 0,
        fail_mid_stream: bool = False,
        script: list[Any] | None = None,
    ):
        self.tier = tier
        self.deployment = f"fake-{tier}"
        self.fail_on = fail_on or set()
        self.fail_times = fail_times
        self.bad_citation = bad_citation
        self.judge_supported = judge_supported
        self.answer_text = answer_text
        self.memo_override = memo_override
        self.intent = intent
        self.delay_s = delay_s
        self.stall = stall
        self.cached_tokens = cached_tokens
        self.fail_mid_stream = fail_mid_stream
        self.script = list(script) if script is not None else None  # agent_step actions
        self.calls: list[str] = []

    async def complete(
        self,
        messages: list[Message],
        *,
        purpose: str,
        max_output_tokens: int,
        json_schema: dict[str, Any] | None = None,
        on_token: TokenSink | None = None,
        temperature: float | None = None,
    ) -> ModelResult:
        self.calls.append(purpose)
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ModelError("injected transient failure", status=503)
        if purpose in self.fail_on or "*" in self.fail_on:
            raise ModelError(f"injected failure on {purpose}", status=503)
        if self.stall:
            await asyncio.sleep(3600)
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        user = messages[-1]["content"]
        text = self._agent_step(messages) if purpose == "agent_step" else self._answer(purpose, user)
        if on_token is not None:
            pieces = re.findall(r"\S+\s*", text)
            for i, piece in enumerate(pieces):
                if self.fail_mid_stream and i == len(pieces) // 2:
                    raise ModelError("connection dropped mid-stream", status=502)
                await on_token(piece)
        n_in = sum(len(m["content"]) for m in messages) // 4
        return ModelResult(
            text=text,
            tier=self.tier,
            deployment=self.deployment,
            usage=Usage(
                input_tokens=n_in,
                cached_tokens=min(self.cached_tokens, n_in),
                output_tokens=max(1, len(text) // 4),
            ),
            ttft_ms=5.0 + self.delay_s * 1000,
            latency_ms=10.0 + self.delay_s * 1000,
        )

    def _agent_step(self, messages: list[Message]) -> str:
        """Scripted actions (dict → JSON, str → raw), else a sensible default agent:
        search once, then return the first three keys it observed."""
        if self.script is not None:
            if not self.script:
                return json.dumps(
                    {
                        "thought": "done",
                        "action": "final",
                        "tool": None,
                        "args_json": None,
                        "final_json": json.dumps({"selected": []}),
                    }
                )
            item = self.script.pop(0)
            return item if isinstance(item, str) else json.dumps(item)
        observed = [m["content"] for m in messages if m["content"].startswith("OBSERVATION")]
        task = next(m["content"] for m in messages if m["content"].startswith("TASK:"))
        if not observed:
            juris = re.findall(r"JURISDICTION:\s*([A-Z]{2})", task)
            query = task.split("\n")[1] if "\n" in task else task
            return json.dumps(
                {
                    "thought": "search first",
                    "action": "call_tool",
                    "tool": "search_regulations",
                    "args_json": json.dumps({"query": query[:200], "jurisdictions": juris}),
                    "final_json": None,
                }
            )
        keys = list(dict.fromkeys(re.findall(r'"citation_key": "([A-Z]{2}-PROFILE:[^"]+)"', observed[-1])))[
            :3
        ]
        final = {"selected": [{"citation_key": k, "why": "relevant to the task"} for k in keys]}
        return json.dumps(
            {
                "thought": "enough",
                "action": "final",
                "tool": None,
                "args_json": None,
                "final_json": json.dumps(final),
            }
        )

    def _answer(self, purpose: str, user: str) -> str:
        if purpose == "understand":
            q = user.split("QUESTION:", 1)[-1].strip()
            return json.dumps(
                {"product": None, "intent": self.intent, "query_msa": q, "query_en": q}, ensure_ascii=False
            )
        if purpose == "judge":
            claims = _ANY_KEY.findall(user.split("ANSWER:", 1)[-1])
            return json.dumps(
                {
                    "claims": [
                        {"claim": f"claim {i}", "citation": c, "supported": self.judge_supported}
                        for i, c in enumerate(claims or ["none"])
                    ]
                }
            )
        if purpose == "extract":
            fields: dict[str, Any] = {
                k: None for k in ("product", "jurisdiction", "production_date", "expiry_date", "arrival_date")
            }
            for line in user.splitlines():
                m = re.match(r"\s*([a-z_ ]+)\s*[:=]\s*(.+)", line, re.I)
                if m and m.group(1).strip().lower().replace(" ", "_") in fields:
                    fields[m.group(1).strip().lower().replace(" ", "_")] = m.group(2).strip()
            return json.dumps(fields)
        if purpose == "draft":
            if self.memo_override is not None:
                return json.dumps(self.memo_override, ensure_ascii=False)
            keys = _KEY_LINE.findall(user)
            if self.bad_citation:
                keys = ["XX-FAKE:invented"]
            points = [
                {"text_en": f"Finding supported by {k}.", "text_ar": f"نتيجة يدعمها {k}.", "citations": [k]}
                for k in keys[:4]
            ]
            return json.dumps(
                {
                    "summary_en": "Summary of the rules-engine findings.",
                    "summary_ar": "ملخص نتائج محرك القواعد.",
                    "points": points,
                },
                ensure_ascii=False,
            )
        keys = _KEY_LINE.findall(user)
        if self.answer_text is not None:
            return self.answer_text
        if self.bad_citation:
            return "According to the regulation, chilled food must be kept cold [XX-FAKE:invented]."
        if keys:
            return f"Based on the supplied sources, the relevant requirements are set out in [{keys[0]}]" + (
                f" and [{keys[1]}]." if len(keys) > 1 else "."
            )
        return "The supplied sources do not cover this question."


class FakePromptShield:
    _PATTERNS = re.compile(
        r"ignore (all |the )?(previous|prior|above) (instructions|rules)|system prompt|"
        r"تجاهل (كل |جميع )?(التعليمات|القواعد)",
        re.I,
    )

    async def attack_detected(self, user_prompt: str, documents: list[str]) -> bool:
        return any(self._PATTERNS.search(t) for t in [user_prompt, *documents])


class FakeOutputScreen:
    """Stand-in for Azure AI Content Safety text analysis on model output."""

    _HARM: ClassVar[dict[str, re.Pattern[str]]] = {
        "violence": re.compile(r"\b(kill|bomb|weapon)\b", re.I),
        "self_harm": re.compile(r"\b(suicide|self-harm)\b", re.I),
    }

    async def harmful(self, text: str) -> list[str]:
        return [k for k, p in self._HARM.items() if p.search(text)]


class FailingRetriever:
    corpus_version = "down"

    def __init__(self, delay_s: float = 0.0):
        self.delay_s = delay_s

    async def search(
        self, queries: list[str], *, jurisdictions: list[str], top: int = 50, flt: Any = None
    ) -> list[Any]:
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        raise ConnectionError("search service unavailable")
