"""Application-side fallback for one logical model call.

Steps 1-2 (retry once, other region) happen in the APIM gateway. Here:
  step 1 = preferred tier, step 3 = the other tier, step 4 = alternate provider (Ask only),
  step 5 = caller goes to degraded mode (AllModelsFailed).
Each attempt has a first-token timeout (streaming) and a total timeout; a tier whose
circuit breaker is open is skipped without waiting.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from ghidha_ports.models import ModelResult
from ghidha_ports.ports import ChatModel, Message, ModelError, TokenSink

from .resilience import Breakers
from .tracing import model_span, set_attrs


class AllModelsFailed(Exception):
    def __init__(self, attempts: list[dict[str, Any]]):
        super().__init__("all model tiers failed")
        self.attempts = attempts


@dataclass
class CallOutcome:
    result: ModelResult
    fallback_step: int
    attempts: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Timeouts:
    first_token_s: float | None = 6.0
    total_s: float = 30.0


def chain(models: dict[str, ChatModel], preferred: str, allow_alternate: bool) -> list[str]:
    other = "strong" if preferred == "fast" else "fast"
    order = [preferred, other]
    if allow_alternate:
        order.append("alternate")
    return [t for t in order if t in models]


async def _attempt(
    model: ChatModel,
    messages: list[Message],
    kwargs: dict[str, Any],
    on_token: TokenSink | None,
    timeouts: Timeouts,
) -> tuple[ModelResult, bool]:
    first = asyncio.Event()
    emitted = False

    async def sink(tok: str) -> None:
        nonlocal emitted
        emitted = True
        first.set()
        if on_token is not None:
            await on_token(tok)

    task = asyncio.create_task(model.complete(messages, on_token=sink if on_token else None, **kwargs))
    loop = asyncio.get_running_loop()
    start = loop.time()
    try:
        if on_token is not None and timeouts.first_token_s:
            waiter = asyncio.create_task(first.wait())
            done, _ = await asyncio.wait(
                {task, waiter},
                timeout=timeouts.first_token_s,
                return_when=asyncio.FIRST_COMPLETED,
            )
            waiter.cancel()
            if not done:
                task.cancel()
                raise ModelError("first-token timeout", status=408)
        remaining = max(0.01, timeouts.total_s - (loop.time() - start))
        return await asyncio.wait_for(task, remaining), emitted
    except TimeoutError as exc:
        task.cancel()
        err = ModelError("total timeout", status=408)
        err.emitted = emitted  # type: ignore[attr-defined]
        raise err from exc
    except ModelError as exc:
        exc.emitted = emitted  # type: ignore[attr-defined]
        raise


async def call_with_fallback(
    models: dict[str, ChatModel],
    preferred: str,
    messages: list[Message],
    *,
    purpose: str,
    max_output_tokens: int,
    allow_alternate: bool = True,
    json_schema: dict[str, Any] | None = None,
    on_token: TokenSink | None = None,
    on_reset: TokenSink | None = None,
    temperature: float | None = None,
    breakers: Breakers | None = None,
    timeouts: Timeouts | None = None,
) -> CallOutcome:
    timeouts = timeouts or Timeouts()
    attempts: list[dict[str, Any]] = []
    steps = {0: 1, 1: 3, 2: 4}
    kwargs = {
        "purpose": purpose,
        "max_output_tokens": max_output_tokens,
        "json_schema": json_schema,
        "temperature": temperature,
    }
    for i, tier in enumerate(chain(models, preferred, allow_alternate)):
        model = models[tier]
        breaker = breakers.get(tier) if breakers else None
        if breaker is not None and not breaker.allow():
            attempts.append(
                {"tier": tier, "deployment": model.deployment, "ok": False, "skipped": "circuit_open"}
            )
            continue
        with model_span(model.deployment, tier, purpose) as sp:
            set_attrs(
                sp, **{"ghidha.fallback_step": steps[i], "gen_ai.request.max_tokens": max_output_tokens}
            )
            try:
                result, _ = await _attempt(model, messages, kwargs, on_token, timeouts)
            except ModelError as exc:
                set_attrs(sp, **{"error.type": str(exc.status or "timeout"), "ghidha.ok": False})
                if breaker is not None:
                    breaker.failure()
                attempts.append(
                    {
                        "tier": tier,
                        "deployment": model.deployment,
                        "ok": False,
                        "status": exc.status,
                        "error": str(exc)[:200],
                    }
                )
                if getattr(exc, "emitted", False) and on_reset is not None:
                    await on_reset("model_failed_mid_stream")
                continue
            set_attrs(
                sp,
                **{
                    "ghidha.ok": True,
                    "gen_ai.usage.input_tokens": result.usage.input_tokens,
                    "gen_ai.usage.output_tokens": result.usage.output_tokens,
                    "ghidha.cached_tokens": result.usage.cached_tokens,
                    "ghidha.ttft_ms": result.ttft_ms,
                },
            )
        if breaker is not None:
            breaker.success()
        attempts.append({"tier": tier, "deployment": model.deployment, "ok": True})
        return CallOutcome(result=result, fallback_step=steps[i], attempts=attempts)
    raise AllModelsFailed(attempts)
