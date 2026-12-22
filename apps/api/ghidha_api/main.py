"""FastAPI app.

    POST /ask                 SSE stream: meta, passages, token, reset, final, answer
    POST /simulate            deterministic synthetic shipment (no model)
    POST /cases               open a case (Idempotency-Key supported); runs to the first checkpoint
    GET  /cases/{id}          state and the pending checkpoint
    POST /cases/{id}/resume   answer H1/H2/H3/H4 (role-checked; identity from the token)
    GET  /cases               cases in the caller's tenant (own cases; reviewers see all)
    GET  /simulate/catalog    products the simulator and rules engine know
    GET  /review-queue        needs_review answers + cases waiting on a person
    GET  /ops/agent-metrics   TTFT, ITL, E2E per workflow, grounding, cost per success, user signals
    GET  /me/usage            the caller's tokens used today and this month against their limits
    /auth/*, /admin/*         web UI sign-in and role management (accounts.py)
    GET  /app/*               the web UI (built from apps/web)
    POST /feedback            thumbs up/down
    GET  /health /ready /metrics

Run locally (fakes, no Azure):  uvicorn ghidha_api.main:app --reload
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from agent_metrics import latency as agent_latency
from agent_metrics.models import StreamEvent
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from ghidha_adapters.checkpoint import open_checkpointer
from ghidha_adapters.factory import build_ask_deps, build_case_deps, build_object_store, build_usage_counter
from ghidha_adapters.settings import get_settings
from ghidha_agents.ask_graph import AskDeps, build_ask_graph
from ghidha_agents.case_graph import CaseDeps, OutcomeLocked, build_case_graph
from ghidha_agents.guardrails import GuardrailPipeline
from ghidha_agents.intake import EvidenceFile
from ghidha_agents.long_term_memory import LongTermMemory, MemoryItem, MemoryRejected
from ghidha_agents.tracing import request_context
from ghidha_domain.rules_engine import CATALOG, simulate
from langgraph.types import Command
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .accounts import AccountStore, build_router, load_session_key
from .agent_metrics_view import live_summary
from .auth import Principal, current_principal, require
from .platform import CorrelationMiddleware, Idempotency, Metrics, RateLimiter, correlation_id
from .quotas import MemoryUsageCounter, Quotas, TokenLimitReached, current_account, meter

log = logging.getLogger("ghidha.api")
RECURSION_LIMIT = 40  # hard stop for any graph loop (infinite-loop guard)


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=4000)
    session_id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")


class Feedback(BaseModel):
    request_id: str
    rating: Literal["up", "down"]
    reason: str | None = Field(default=None, max_length=1000)


class SimulateRequest(BaseModel):
    product: str
    jurisdiction: str = Field(pattern=r"^(AE|SA|QA|KW|OM|BH)$")
    fault: Literal[
        "none",
        "warm_excursion",
        "severe_excursion",
        "logger_gap",
        "sensor_fault",
        "short_shelf_life",
        "expired",
    ] = "none"
    seed: int = Field(ge=0, le=10_000_000)


class CaseRequest(BaseModel):
    files: list[EvidenceFile] = Field(min_length=1, max_length=20)


class AnswerReview(BaseModel):
    verdict: Literal["correct", "incorrect", "partly_correct"]
    corrected_answer: str | None = Field(default=None, max_length=8000)
    correct_citations: list[str] = Field(default_factory=list, max_length=10)
    note: str | None = Field(default=None, max_length=2000)
    failure_type: Literal["retrieval", "hallucination", "citation", "language", "refusal", "other"] | None = (
        None
    )


class ResumeRequest(BaseModel):
    checkpoint: Literal["H1", "H2", "H3", "H4"]
    payload: dict[str, Any] = Field(default_factory=dict)


CHECKPOINT_PERMISSION = {"H1": "case:own", "H2": "case:own", "H3": "case:approve", "H4": "case:signoff"}


class Store:
    """In-memory stand-in for PostgreSQL (answers, feedback, case index). Same method names
    as the Postgres adapter planned for Phase 3."""

    def __init__(self) -> None:
        self.answers: dict[str, dict[str, Any]] = {}
        self.feedback: list[dict[str, Any]] = []
        self.cases: dict[str, dict[str, Any]] = {}
        self.reviews: dict[str, dict[str, Any]] = {}
        self.golden_candidates: list[dict[str, Any]] = []

    def save_answer(self, record: dict[str, Any]) -> None:
        self.answers[record["request_id"]] = record

    def review_queue(self, tenant_id: str) -> list[dict[str, Any]]:
        return [
            a
            for a in self.answers.values()
            if a["outcome"] == "needs_review"
            and a["tenant_id"] == tenant_id
            and a["request_id"] not in self.reviews
        ]


def configure_telemetry(connection_string: str) -> None:
    """Application Insights with Entra ID ingestion: the resource has local auth disabled, so the
    connection string only addresses the resource; the managed identity authorises the writes."""
    if connection_string:
        from azure.monitor.opentelemetry import configure_azure_monitor
        from ghidha_adapters.identity import get_credential

        configure_azure_monitor(connection_string=connection_string, credential=get_credential())


async def rehydrate_case_index(saver: Any, limit: int = 10_000) -> dict[str, dict[str, Any]]:
    """Case ownership from the newest checkpoint of each case thread (newest first)."""
    index: dict[str, dict[str, Any]] = {}
    async for t in saver.alist(None, limit=limit):
        case_id = t.config["configurable"]["thread_id"]
        values = t.checkpoint.get("channel_values", {})
        if case_id not in index and values.get("tenant_id"):
            index[case_id] = {"tenant_id": values["tenant_id"], "created_by": values.get("created_by")}
    return index


def _error(status: int, code: str, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "correlation_id": correlation_id.get()}},
        status_code=status,
        headers=headers,
    )


def create_app(
    deps: AskDeps | None = None, case_deps: CaseDeps | None = None, checkpointer: Any = None
) -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_telemetry(settings.applicationinsights_connection_string)
        app.state.metrics = Metrics()
        app.state.quotas = Quotas(build_usage_counter(settings) or MemoryUsageCounter(), app.state.metrics)
        app.state.deps = deps or build_ask_deps(settings)
        # Every model call is charged to the signed-in account that caused it (quotas.py).
        app.state.deps.models = meter(app.state.deps.models, app.state.quotas)
        app.state.graph = build_ask_graph(app.state.deps)
        guardrails = app.state.deps.guardrails or GuardrailPipeline(
            app.state.deps.shield, app.state.deps.output_screen
        )
        app.state.memory = LongTermMemory(guardrails)  # production: PostgreSQL table, same methods
        app.state.case_deps = case_deps or build_case_deps(app.state.deps, settings, app.state.memory)
        app.state.case_deps.models = meter(app.state.case_deps.models, app.state.quotas)
        if app.state.case_deps.harness is not None:
            app.state.case_deps.harness.models = meter(app.state.case_deps.harness.models, app.state.quotas)
        # Durable on PostgreSQL when GHIDHA_POSTGRES_HOST is set (keyless); memory otherwise.
        close_saver: Callable[[], Awaitable[None]] | None = None
        saver = checkpointer
        if saver is None:
            saver, close_saver = await open_checkpointer(settings)
        app.state.case_graph = build_case_graph(app.state.case_deps, saver)
        app.state.store = Store()
        if close_saver is not None:  # durable store: rebuild the review-queue index after a restart
            app.state.store.cases.update(await rehydrate_case_index(saver))
        app.state.objects = build_object_store(settings)  # Blob Storage (keyless) or in-memory
        app.state.accounts = AccountStore(
            app.state.objects, set(settings.admin_emails.split(",")), settings.signup_default_roles.split(",")
        )
        await app.state.accounts.load()
        app.state.session_key = await load_session_key(app.state.objects, settings.session_secret)
        app.state.limiter = RateLimiter(settings.rate_limit_per_minute, settings.rate_limit_burst)
        app.state.idempotency = Idempotency()
        app.state.ready = True
        try:
            yield
        finally:
            if close_saver is not None:
                await close_saver()

    app = FastAPI(title="HAFIZAL-GHIDHA v2", version="0.2.0", lifespan=lifespan)
    app.add_middleware(CorrelationMiddleware)
    app.include_router(build_router())

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return _error(422, "validation_error", str(exc.errors()[:3]))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        codes = {
            401: "unauthorized",
            403: "forbidden",
            404: "not_found",
            409: "conflict",
            429: "rate_limited",
        }
        return _error(
            exc.status_code,
            codes.get(exc.status_code, "error"),
            str(exc.detail),
            getattr(exc, "headers", None),
        )

    @app.exception_handler(TokenLimitReached)
    async def token_limit(request: Request, exc: TokenLimitReached) -> JSONResponse:
        retry = max(1, int(exc.period.resets_at - time.time()))
        body = {
            "error": {
                "code": "token_limit",
                "message": f"Your {exc.period.name} token allowance is used up.",
                "period": exc.period.name,
                "used": exc.used,
                "limit": exc.limit,
                "resets_at": exc.period.resets_at,
                "correlation_id": correlation_id.get(),
            }
        }
        return JSONResponse(body, status_code=429, headers={"Retry-After": str(retry)})

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled", extra={"correlation_id": correlation_id.get()})
        return _error(500, "internal_error", "Something went wrong. Quote the correlation ID.")

    def rate_limited(permission: str):  # type: ignore[no-untyped-def]
        dep = Depends(require(permission))

        def check(request: Request, principal: Principal = dep) -> Principal:
            ok, retry = request.app.state.limiter.check(f"{principal.tenant_id}:{principal.subject}")
            if not ok:
                request.app.state.metrics.inc("rate_limited_total")
                raise HTTPException(429, "rate limit exceeded", headers={"Retry-After": str(int(retry) + 1)})
            return principal

        return check

    async def check_allowance(request: Request, principal: Principal) -> None:
        """Before any model-calling work: raise TokenLimitReached if the account is out of tokens."""
        limits = request.app.state.accounts.limits_for(principal.subject, settings)
        await request.app.state.quotas.check(principal.subject, limits)

    def with_allowance(permission: str):  # type: ignore[no-untyped-def]
        rate_dep = Depends(rate_limited(permission))

        async def check(request: Request, principal: Principal = rate_dep) -> Principal:
            await check_allowance(request, principal)
            return principal

        return check

    @app.get("/me/usage")
    async def my_usage(request: Request, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
        limits = request.app.state.accounts.limits_for(principal.subject, settings)
        return dict(await request.app.state.quotas.usage(principal.subject, limits))

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    async def ready(request: Request) -> JSONResponse:
        ok = bool(getattr(request.app.state, "ready", False))  # cached; no new connections (V6)
        return JSONResponse({"ready": ok}, status_code=200 if ok else 503)

    @app.get("/metrics", response_class=PlainTextResponse)
    async def metrics(request: Request, _: Annotated[Principal, Depends(require("ops:read"))]) -> str:
        breakers = request.app.state.deps.breakers.snapshot()
        extra = {f'circuit_open{{tier="{k}"}}': float(v == "open") for k, v in breakers.items()}
        return str(request.app.state.metrics.render(extra))

    @app.post("/ask")
    async def ask(
        body: AskRequest, request: Request, principal: Principal = Depends(with_allowance("ask"))
    ) -> EventSourceResponse:
        request_id = str(uuid.uuid4())
        graph = request.app.state.graph
        store: Store = request.app.state.store
        m: Metrics = request.app.state.metrics
        cid = request.state.correlation_id

        async def events() -> AsyncIterator[dict[str, str]]:
            start = time.perf_counter()
            first_token: float | None = None
            final: dict[str, Any] = {}
            stream: list[tuple[float, str, bool]] = []  # (ms, event, carries answer text), no text kept
            yield {"event": "meta", "data": json.dumps({"request_id": request_id, "correlation_id": cid})}
            request_context.set(
                {"correlation_id": cid, "request_id": request_id, "tenant_id": principal.tenant_id}
            )
            current_account.set(principal.subject)  # model calls in this answer are charged here
            try:
                async for mode, chunk in graph.astream(
                    {
                        "question": body.question,
                        "request_id": request_id,
                        "tenant_id": principal.tenant_id,
                        "session_id": body.session_id,
                    },
                    stream_mode=["custom", "values"],
                    config={"recursion_limit": RECURSION_LIMIT},
                ):
                    if mode == "custom":
                        now = round((time.perf_counter() - start) * 1000, 2)
                        content = chunk["type"] == "token" and bool(str(chunk.get("text", "")).strip())
                        stream.append((now, chunk["type"], content))
                        if content and first_token is None:
                            first_token = now  # first real answer text, not a status event or filler
                        yield {"event": chunk["type"], "data": json.dumps(chunk, ensure_ascii=False)}
                    else:
                        final = chunk
            except Exception as exc:  # the graph should never raise; count it as a semantic failure
                log.exception("ask_failed", extra={"request_id": request_id})
                final = {**final, "outcome": "failed", "answer": "", "error": type(exc).__name__}
            record = {
                "request_id": request_id,
                "correlation_id": cid,
                "tenant_id": principal.tenant_id,
                "outcome": final.get("outcome", "failed"),
                "answer": final.get("answer", ""),
                "language": final.get("language"),
                "notices": final.get("notices", []),
                "citations": final.get("verdict", {}).get("cited", []),
                "passages": [
                    {"key": p["citation_key"], "title": p["title"], "url": p.get("source_url")}
                    for p in final.get("passages", [])
                ],
                "route": final.get("route"),
                "corpus_version": final.get("corpus_version"),
                "prompt_versions": final.get("prompt_versions"),
                "graph_version": final.get("graph_version"),
                "cache_hit": final.get("cache_hit"),
                "cost_usd": final.get("cost_usd", 0.0),
                "tokens": sum(
                    u.get("input_tokens", 0) + u.get("output_tokens", 0) for u in final.get("usage", [])
                ),
                "retrieval": final.get("retrieval"),
                "ttft_ms": first_token,
                "first_event_ms": stream[0][0] if stream else None,
                "itl_ms": {
                    k: v
                    for k, v in agent_latency.itl(
                        StreamEvent(t, k2, "x" if c else "") for t, k2, c in stream
                    ).items()
                    if k in ("p50_ms", "p95_ms", "max_ms", "stalls")
                },
                "total_ms": round((time.perf_counter() - start) * 1000, 1),
            }
            store.save_answer(
                {
                    **record,
                    "question": final.get("question", ""),
                    "trace": final.get("trace", []),
                    "guardrails": final.get("guardrails", []),
                    "usage": final.get("usage", []),
                    "context_report": final.get("context_report"),
                    "verdict": final.get("verdict"),
                    "stream": stream,
                    "session_id": body.session_id,
                    "user": principal.subject,
                    "at": time.time(),
                }
            )
            m.inc("ask_total", outcome=record["outcome"])
            m.inc("tokens_total", record["tokens"])
            m.inc("cost_usd_total", record["cost_usd"])
            if record["cache_hit"]:
                m.inc("cache_hits_total", kind=str(record["cache_hit"]))
            m.observe_ttft(first_token)
            m.observe("itl_ms_p95", record["itl_ms"]["p95_ms"])
            gen = [t for t in final.get("trace", []) if t["node"] == "generate"]
            log.info(
                "ask_completed",
                extra={
                    "request_id": request_id,
                    "correlation_id": cid,
                    "tenant_id": principal.tenant_id,
                    "outcome": record["outcome"],
                    "language": record["language"],
                    "ttft_ms": first_token,
                    "total_ms": record["total_ms"],
                    "tier": final.get("answer_tier"),
                    "fallback_step": gen[-1].get("fallback_step", 5) if gen else None,
                    "cost_usd": record["cost_usd"],
                    "tokens": record["tokens"],
                    "cache_hit": record["cache_hit"],
                    "route_reasons": ",".join((final.get("route") or {}).get("reasons", [])),
                    "corpus_version": record["corpus_version"],
                },
            )
            yield {"event": "answer", "data": json.dumps(record, ensure_ascii=False)}

        return EventSourceResponse(events())

    @app.get("/ops/agent-metrics")
    async def agent_metrics(
        request: Request, principal: Annotated[Principal, Depends(require("ops:read"))]
    ) -> dict[str, Any]:
        """Live agent metrics over this tenant's answers in memory (Application Insights has the
        long-term series). Success is a human review when there is one, else the verifier."""
        store: Store = request.app.state.store
        answers = [a for a in store.answers.values() if a.get("tenant_id") == principal.tenant_id]
        ids = {a["request_id"] for a in answers}
        feedback = [f for f in store.feedback if f.get("request_id") in ids]
        return {"answers": len(answers), **live_summary(answers, store.reviews, feedback)}

    @app.get("/simulate/catalog")
    async def simulate_catalog(_: Annotated[Principal, Depends(require("simulate"))]) -> list[dict[str, Any]]:
        return [
            {
                "id": p.id,
                "name_en": p.name_en,
                "name_ar": p.name_ar,
                "regime": p.regime,
                "min_c": p.min_c,
                "max_c": p.max_c,
                "required_evidence": list(p.required_evidence),
            }
            for p in CATALOG.values()
        ]

    @app.post("/simulate")
    async def simulate_route(
        body: SimulateRequest, _: Principal = Depends(rate_limited("simulate"))
    ) -> dict[str, Any]:
        if body.product not in CATALOG:
            raise HTTPException(404, f"unknown product {body.product}")
        shipment, result = simulate(body.product, body.jurisdiction, body.fault, body.seed)
        return {"shipment": shipment.model_dump(mode="json"), "assessment": result.model_dump(mode="json")}

    async def _case_view(request: Request, case_id: str) -> dict[str, Any]:
        graph = request.app.state.case_graph
        snap = await graph.aget_state({"configurable": {"thread_id": case_id}})
        values = snap.values or {}
        pending = None
        for task in snap.tasks:
            for intr in task.interrupts:
                pending = intr.value
        return {
            "case_id": case_id,
            "stage": values.get("stage"),
            "pending": pending,
            "assessment": values.get("assessment"),
            "final": values.get("final"),
            "human_actions": values.get("human_actions", []),
            "verdicts": values.get("verdicts", []),
            "rounds": values.get("rounds"),
        }

    async def _case_meta(request: Request, case_id: str, principal: Principal) -> dict[str, Any]:
        meta = request.app.state.store.cases.get(case_id)
        if meta is None:  # not seen by this replica: the durable checkpoint is the source of truth
            snap = await request.app.state.case_graph.aget_state({"configurable": {"thread_id": case_id}})
            values = snap.values or {}
            if values.get("tenant_id"):
                meta = {"tenant_id": values["tenant_id"], "created_by": values.get("created_by")}
                request.app.state.store.cases[case_id] = meta
        if meta is None or meta["tenant_id"] != principal.tenant_id:  # tenant isolation: 404, not 403
            raise HTTPException(404, "case not found")
        return dict(meta)

    @app.post("/cases", status_code=201)
    async def create_case(
        body: CaseRequest,
        request: Request,
        principal: Principal = Depends(with_allowance("case:own")),
        idempotency_key: Annotated[str | None, Header(max_length=100)] = None,
    ) -> dict[str, Any]:
        prior = request.app.state.idempotency.get(principal.subject, idempotency_key)
        if prior is not None:
            return await _case_view(request, prior)
        case_id = str(uuid.uuid4())
        request_context.set(
            {
                "correlation_id": request.state.correlation_id,
                "case_id": case_id,
                "tenant_id": principal.tenant_id,
            }
        )
        request.app.state.store.cases[case_id] = {
            "tenant_id": principal.tenant_id,
            "created_by": principal.subject,
            "created_at": time.time(),
        }
        request.app.state.idempotency.put(principal.subject, idempotency_key, case_id)
        current_account.set(principal.subject)
        await request.app.state.case_graph.ainvoke(
            {
                "case_id": case_id,
                "tenant_id": principal.tenant_id,
                "created_by": principal.subject,
                "files": [f.model_dump() for f in body.files],
            },
            {"configurable": {"thread_id": case_id}, "recursion_limit": RECURSION_LIMIT},
        )
        for f in body.files:  # evidence originals → Blob Storage, tenant/case scoped
            await request.app.state.objects.put(
                "evidence",
                f"{principal.tenant_id}/{case_id}/{f.name}",
                f.text.encode("utf-8"),
                "text/plain; charset=utf-8",
            )
        request.app.state.metrics.inc("cases_created_total")
        return await _case_view(request, case_id)

    @app.get("/cases")
    async def list_cases(
        request: Request, principal: Annotated[Principal, Depends(require("case:own"))]
    ) -> list[dict[str, Any]]:
        """Newest first. Importers see their own cases; officers and seniors see the tenant's."""
        sees_all = "case:approve" in principal.permissions
        out = []
        for case_id, meta in request.app.state.store.cases.items():
            if meta["tenant_id"] != principal.tenant_id:
                continue
            if not sees_all and meta.get("created_by") != principal.subject:
                continue
            view = await _case_view(request, case_id)
            final = view["final"] or {}
            out.append(
                {
                    "case_id": case_id,
                    "created_by": meta.get("created_by"),
                    "created_at": meta.get("created_at"),
                    "stage": view["stage"],
                    "checkpoint": (view["pending"] or {}).get("checkpoint"),
                    "outcome": final.get("outcome") or (view["assessment"] or {}).get("outcome"),
                    "final": bool(view["final"]),
                }
            )
        return sorted(out, key=lambda c: c["created_at"] or 0, reverse=True)

    @app.get("/cases/{case_id}")
    async def get_case(
        case_id: str, request: Request, principal: Annotated[Principal, Depends(require("case:own"))]
    ) -> dict[str, Any]:
        await _case_meta(request, case_id, principal)
        return await _case_view(request, case_id)

    @app.post("/cases/{case_id}/resume")
    async def resume_case(
        case_id: str,
        body: ResumeRequest,
        request: Request,
        principal: Annotated[Principal, Depends(require("case:own"))],
    ) -> dict[str, Any]:
        await _case_meta(request, case_id, principal)
        needed = CHECKPOINT_PERMISSION[body.checkpoint]
        if needed not in principal.permissions:
            raise HTTPException(403, f"{body.checkpoint} needs {needed}")
        view = await _case_view(request, case_id)
        pending = view["pending"] or {}
        if pending.get("checkpoint") != body.checkpoint:
            raise HTTPException(409, f"case is not waiting at {body.checkpoint}")
        await check_allowance(request, principal)  # resuming drafts and verifies with models
        current_account.set(principal.subject)
        payload = {**body.payload, "by": principal.subject}  # identity from the token, never the client
        request_context.set(
            {
                "correlation_id": request.state.correlation_id,
                "case_id": case_id,
                "tenant_id": principal.tenant_id,
                "checkpoint": body.checkpoint,
            }
        )
        try:
            await request.app.state.case_graph.ainvoke(
                Command(resume=payload),
                {"configurable": {"thread_id": case_id}, "recursion_limit": RECURSION_LIMIT},
            )
        except OutcomeLocked as exc:
            raise HTTPException(409, str(exc)) from exc
        request.app.state.metrics.inc("case_actions_total", checkpoint=body.checkpoint)
        view = await _case_view(request, case_id)
        if view["final"]:  # signed record → immutable audit container (write once)
            await request.app.state.objects.put(
                "audit",
                f"{principal.tenant_id}/{case_id}/{view['final']['audit_hash']}.json",
                json.dumps(view["final"], ensure_ascii=False, default=str).encode("utf-8"),
                "application/json",
            )
        return view

    @app.get("/review-queue")
    async def review_queue(
        request: Request, principal: Annotated[Principal, Depends(require("case:approve"))]
    ) -> dict[str, Any]:
        answers = [
            {k: v for k, v in a.items() if k not in ("trace", "usage", "guardrails", "context_report")}
            for a in request.app.state.store.review_queue(principal.tenant_id)
        ]
        waiting = []
        for case_id, meta in request.app.state.store.cases.items():
            if meta["tenant_id"] != principal.tenant_id:
                continue
            view = await _case_view(request, case_id)
            if view["pending"]:
                waiting.append(
                    {"case_id": case_id, "checkpoint": view["pending"]["checkpoint"], "stage": view["stage"]}
                )
        return {"answers": answers, "cases": waiting}

    @app.get("/traces/{request_id}")
    async def get_trace(
        request_id: str, request: Request, principal: Annotated[Principal, Depends(require("ask"))]
    ) -> dict[str, Any]:
        """Decision trace of one answer for reviewers and engineers: every node, model call,
        guardrail decision and the context report. Tenant-isolated; requires review or ops rights."""
        a = request.app.state.store.answers.get(request_id)
        if a is None or a["tenant_id"] != principal.tenant_id:
            raise HTTPException(404, "trace not found")
        if not ({"case:approve", "ops:read"} & principal.permissions):
            raise HTTPException(403, "needs case:approve or ops:read")
        return {
            k: a.get(k)
            for k in (
                "request_id",
                "correlation_id",
                "outcome",
                "route",
                "retrieval",
                "guardrails",
                "context_report",
                "usage",
                "cost_usd",
                "verdict",
                "trace",
                "ttft_ms",
                "total_ms",
                "corpus_version",
                "prompt_versions",
                "graph_version",
            )
        }

    @app.post("/review/answers/{request_id}")
    async def review_answer(
        request_id: str,
        body: AnswerReview,
        request: Request,
        principal: Annotated[Principal, Depends(require("case:approve"))],
    ) -> dict[str, Any]:
        """Human review of a flagged answer. Incorrect answers become golden-set candidates and
        an approved lesson in long-term memory (the product loop)."""
        store: Store = request.app.state.store
        a = store.answers.get(request_id)
        if a is None or a["tenant_id"] != principal.tenant_id:
            raise HTTPException(404, "answer not found")
        if request_id in store.reviews:
            raise HTTPException(409, "already reviewed")
        review = {
            **body.model_dump(),
            "request_id": request_id,
            "reviewer": principal.subject,
            "at": time.time(),
        }
        store.reviews[request_id] = review
        result: dict[str, Any] = {"review": review, "golden_candidate": None, "memory": None}
        if body.verdict != "correct":
            candidate = {
                "id": f"G-{request_id[:8]}",
                "question": a.get("question"),
                "language": a.get("language"),
                "relevant": body.correct_citations,
                "reference_answer": body.corrected_answer,
                "failure_type": body.failure_type,
                "source": f"review:{request_id}",
                "labelled_by": principal.subject,
                "corpus_version": a.get("corpus_version"),
                "status": "candidate",
            }
            store.golden_candidates.append(candidate)
            result["golden_candidate"] = candidate
            if body.note:
                try:
                    item = request.app.state.memory.write(
                        MemoryItem(
                            tenant_id=principal.tenant_id,
                            kind="lesson",
                            product=None,
                            jurisdiction=None,
                            source=request_id,
                            approved_by=principal.subject,
                            text=body.note,
                        )
                    )
                    result["memory"] = {"stored": item.id}
                except MemoryRejected as exc:
                    result["memory"] = {"rejected": exc.decision.guard, "reason": exc.decision.reason}
        request.app.state.metrics.inc("reviews_total", verdict=body.verdict)
        return result

    @app.get("/review/golden-candidates")
    async def golden_candidates(
        request: Request, principal: Annotated[Principal, Depends(require("ops:read"))]
    ) -> list[dict[str, Any]]:
        return list(request.app.state.store.golden_candidates)

    @app.get("/memory")
    async def list_memory(
        request: Request, principal: Annotated[Principal, Depends(require("case:approve"))]
    ) -> list[dict[str, Any]]:
        mem: LongTermMemory = request.app.state.memory
        return [vars(m) for m in mem.items.values() if m.tenant_id == principal.tenant_id]

    @app.delete("/memory/{item_id}", status_code=204)
    async def forget_memory(
        item_id: str, request: Request, principal: Annotated[Principal, Depends(require("case:signoff"))]
    ) -> None:
        if not request.app.state.memory.forget(item_id, principal.tenant_id):
            raise HTTPException(404, "memory item not found")

    @app.post("/feedback", status_code=204)
    async def feedback(
        body: Feedback, request: Request, principal: Annotated[Principal, Depends(require("ask"))]
    ) -> None:
        request.app.state.store.feedback.append(
            {**body.model_dump(), "user": principal.subject, "tenant_id": principal.tenant_id}
        )
        request.app.state.metrics.inc("feedback_total", rating=body.rating)

    web_root = Path(settings.web_dist_dir).resolve()

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse("/app/")

    @app.get("/app", include_in_schema=False)
    @app.get("/app/{path:path}", include_in_schema=False)
    async def web(path: str = "") -> FileResponse:
        """The built UI. Unknown paths fall back to index.html (client-side routes)."""
        index = web_root / "index.html"
        if not index.is_file():
            raise HTTPException(404, "web UI not built (cd apps/web && npm ci && npm run build)")
        target = (web_root / path).resolve()
        hashed = target.is_file() and target.is_relative_to(web_root) and path.startswith("assets/")
        file = target if (target.is_file() and target.is_relative_to(web_root)) else index
        headers = web_headers(settings.entra_authority)
        headers["Cache-Control"] = "public, max-age=31536000, immutable" if hashed else "no-cache"
        return FileResponse(file, headers=headers)

    return app


def web_headers(entra_authority: str) -> dict[str, str]:
    """Security headers for the UI. Only the Entra authority's origin is reachable from the
    page (MSAL reads its OpenID configuration and keys); sign-in itself runs in a popup."""
    parts = urlsplit(entra_authority)
    idp = f" {parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else ""
    csp = [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        f"connect-src 'self'{idp}",
        f"frame-src 'self'{idp}",
        "img-src 'self' data:",
        "font-src 'self'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
    return {
        "Content-Security-Policy": "; ".join(csp),
        "Cross-Origin-Opener-Policy": "same-origin-allow-popups",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "X-Content-Type-Options": "nosniff",
    }


app = create_app()
