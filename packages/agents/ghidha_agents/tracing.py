"""End-to-end tracing (OpenTelemetry, GenAI semantic conventions).

One trace per request: API request → graph nodes → model calls / tool calls / harness
steps / guardrail decisions. Every span carries the correlation ID and tenant, so a trace in
Application Insights joins the `ask_completed` log record and the API response header.
Prompt and answer text are never put on spans (PII, residency); only sizes and IDs.

Exporter: Azure Monitor in Azure (`configure_azure_monitor`), console or LangSmith/OTLP in
dev, an in-memory exporter in tests.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import Span, Status, StatusCode

tracer = trace.get_tracer("ghidha")

# Set by the API per request; read by every span.
request_context: ContextVar[dict[str, str] | None] = ContextVar("ghidha_request_context", default=None)


def _clean(value: Any) -> Any:
    if isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value][:50]
    return str(value)


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[Span]:
    """A span with the request context attached and errors recorded."""
    with tracer.start_as_current_span(name) as s:
        for k, v in (request_context.get() or {}).items():
            s.set_attribute(f"ghidha.{k}", v)
        for k, v in attributes.items():
            if v is not None:
                s.set_attribute(k, _clean(v))
        try:
            yield s
        except Exception as exc:
            s.record_exception(exc)
            s.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise


def set_attrs(s: Span, **attributes: Any) -> None:
    for k, v in attributes.items():
        if v is not None:
            s.set_attribute(k, _clean(v))


@contextmanager
def model_span(deployment: str, tier: str, purpose: str) -> Iterator[Span]:
    """GenAI semantic conventions for one model call attempt."""
    with span(
        f"chat {deployment}",
        **{
            "gen_ai.operation.name": "chat",
            "gen_ai.system": "az.ai.openai",
            "gen_ai.request.model": deployment,
            "ghidha.tier": tier,
            "ghidha.purpose": purpose,
        },
    ) as s:
        yield s
