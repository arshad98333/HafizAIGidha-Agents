"""Tool registry: small, typed, read-only tools with per-agent allowlists.

Tool design rules (see docs/ai-engineering.md):
- one job per tool, a verb_noun name, a description that says WHEN to use it;
- Pydantic arguments, exported as JSON Schema for the model (`specs`);
- results are JSON, capped in size (`render_result`), with stable citation keys;
- errors are actionable: they tell the model what to do next;
- scope is enforced by the harness, not by the model: tenant is injected from the request
  context and a model that asks for another tenant is denied.

Every call is validated (Pydantic args), permission-checked against the calling agent's
allowlist, time-limited and recorded. The same tools are exposed to external AI clients
through the MCP server (`ghidha_api.mcp_server`). Only the case-record writer mutates
state, and it is not a tool here: the case graph's `finalize` node owns it.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from ghidha_domain.rules_engine import CATALOG, Assessment, Shipment, assess, simulate
from ghidha_ports.models import RetrievalFilter
from ghidha_rag.retrieval import RetrievalPipeline
from pydantic import BaseModel, Field, ValidationError

from .tracing import set_attrs, span


class ToolDenied(Exception):
    pass


class ToolFailed(Exception):
    pass


@dataclass
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    fn: Callable[[Any], Awaitable[Any]]
    read_only: bool = True
    timeout_s: float = 5.0
    when_to_use: str = ""
    max_result_chars: int = 6000
    version: str = "1"

    def spec(self) -> dict[str, Any]:
        """Model-facing description (function-calling style)."""
        schema = self.args.model_json_schema()
        schema.get("properties", {}).pop("tenant_id", None)  # injected, never chosen by the model
        if "required" in schema:
            schema["required"] = [r for r in schema["required"] if r != "tenant_id"]
        return {
            "name": self.name,
            "description": f"{self.description} Use when: {self.when_to_use}".strip(),
            "parameters": schema,
            "read_only": self.read_only,
            "version": self.version,
        }


def render_result(result: Any, max_chars: int) -> tuple[str, bool]:
    """JSON text for the model, truncated at a clean boundary with an explicit marker."""
    if hasattr(result, "model_dump"):
        result = result.model_dump(mode="json")
    text = json.dumps(result, ensure_ascii=False, default=str)
    if len(text) <= max_chars:
        return text, False
    return text[
        :max_chars
    ] + f"… [truncated {len(text) - max_chars} chars; call get_source for full text]", True


@dataclass
class ToolCall:
    agent: str
    tool: str
    ok: bool
    ms: float
    error: str | None = None
    args: dict[str, Any] = field(default_factory=dict)  # model-chosen arguments (no injected scope)


# Which agent may call which tool (least privilege).
ALLOWLIST: dict[str, set[str]] = {
    "intake": {"list_products"},
    "assessment": {"assess_shipment"},
    "regulation": {"search_regulations", "get_source"},
    "evidence_gaps": {"required_evidence"},
    "drafting": set(),  # writes text only from supplied context
    "verifier": {"get_source"},
    "trainer": {"simulate_shipment", "list_products"},
    "mcp": {
        "search_regulations",
        "get_source",
        "assess_shipment",
        "simulate_shipment",
        "required_evidence",
        "list_products",
    },
}


class SearchArgs(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    jurisdictions: list[str] = Field(default_factory=list, max_length=6)
    tenant_id: str | None = None


class SourceArgs(BaseModel):
    citation_key: str = Field(pattern=r"^[A-Z]{2}-PROFILE:[\w.#\-]+$")


class AssessArgs(BaseModel):
    shipment: Shipment


class SimulateArgs(BaseModel):
    product: str
    jurisdiction: str = Field(pattern=r"^(AE|SA|QA|KW|OM|BH)$")
    fault: str = "none"
    seed: int = Field(ge=0, le=10_000_000)


class ProductArgs(BaseModel):
    product: str


class NoArgs(BaseModel):
    pass


@dataclass
class ToolRegistry:
    pipeline: RetrievalPipeline
    tools: dict[str, Tool] = field(default_factory=dict)
    calls: list[ToolCall] = field(default_factory=list)

    def __post_init__(self) -> None:
        async def search(a: SearchArgs) -> list[dict[str, Any]]:
            res = await self.pipeline.run(
                [a.query],
                question=a.query,
                jurisdictions=a.jurisdictions,
                flt=RetrievalFilter(tenant_id=a.tenant_id),
            )
            return [
                {"citation_key": p.citation_key, "title": p.title, "text": p.text, "source_url": p.source_url}
                for p in res.passages
            ]

        async def get_source(a: SourceArgs) -> dict[str, Any]:
            local = getattr(self.pipeline.retriever, "secondary", self.pipeline.retriever)
            by_key = getattr(local, "by_key", {})
            keys = (
                [a.citation_key]
                if a.citation_key in by_key
                else getattr(local, "siblings", {}).get(a.citation_key, [])
            )
            if not keys:
                raise ToolFailed(f"unknown citation key {a.citation_key}")
            chunks = [by_key[k] for k in keys]
            return {
                "citation_key": a.citation_key,
                "title": chunks[0].title,
                "text": "\n\n".join(c.text for c in chunks),
                "source_url": chunks[0].source_url,
            }

        async def assess_tool(a: AssessArgs) -> Assessment:
            return assess(a.shipment)

        async def simulate_tool(a: SimulateArgs) -> dict[str, Any]:
            if a.product not in CATALOG:
                raise ToolFailed(f"unknown product {a.product}")
            shipment, result = simulate(a.product, a.jurisdiction, a.fault, a.seed)  # type: ignore[arg-type]
            return {
                "shipment": shipment.model_dump(mode="json"),
                "assessment": result.model_dump(mode="json"),
            }

        async def required(a: ProductArgs) -> list[str]:
            if a.product not in CATALOG:
                raise ToolFailed(f"unknown product {a.product}")
            return list(CATALOG[a.product].required_evidence)

        async def products(_: NoArgs) -> list[dict[str, str]]:
            return [
                {"id": p.id, "name_en": p.name_en, "name_ar": p.name_ar, "regime": p.regime}
                for p in CATALOG.values()
            ]

        for t in [
            Tool(
                "search_regulations",
                "Search GCC food law and standards; returns cited passages.",
                SearchArgs,
                search,
            ),
            Tool(
                "get_source",
                "Get the full text of one corpus passage by citation key.",
                SourceArgs,
                get_source,
            ),
            Tool(
                "assess_shipment",
                "Run the deterministic cold-chain rules on a shipment.",
                AssessArgs,
                assess_tool,
            ),
            Tool(
                "simulate_shipment",
                "Generate a synthetic shipment by product, fault and seed.",
                SimulateArgs,
                simulate_tool,
            ),
            Tool(
                "required_evidence", "List the evidence a product's review requires.", ProductArgs, required
            ),
            Tool("list_products", "List supported products.", NoArgs, products),
        ]:
            self.tools[t.name] = t

    def specs(self, agent: str) -> list[dict[str, Any]]:
        return [self.tools[n].spec() for n in sorted(ALLOWLIST.get(agent, set())) if n in self.tools]

    async def call(
        self, agent: str, name: str, args: dict[str, Any], context: dict[str, Any] | None = None
    ) -> Any:
        start = time.perf_counter()
        with span(f"tool {name}", **{"ghidha.agent": agent, "ghidha.tool": name}) as sp:
            try:
                if name not in self.tools:
                    raise ToolDenied(
                        f"unknown tool '{name}'. Available: {sorted(ALLOWLIST.get(agent, set()))}"
                    )
                if name not in ALLOWLIST.get(agent, set()):
                    raise ToolDenied(f"agent '{agent}' may not call '{name}'")
                tool = self.tools[name]
                args = dict(args)
                tenant = (context or {}).get("tenant_id")
                if "tenant_id" in tool.args.model_fields:
                    if args.get("tenant_id") not in (None, tenant):
                        raise ToolDenied("tenant scope is set by the request; do not pass tenant_id")
                    args["tenant_id"] = tenant
                try:
                    parsed = tool.args.model_validate(args)
                except ValidationError as exc:
                    fields = ", ".join(
                        f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:3]
                    )
                    raise ToolFailed(
                        f"bad arguments for {name} ({fields}). Expected schema: "
                        f"{json.dumps(tool.spec()['parameters'].get('properties', {}))[:400]}"
                    ) from exc
                try:
                    result = await asyncio.wait_for(tool.fn(parsed), tool.timeout_s)
                except TimeoutError as exc:
                    raise ToolFailed(
                        f"{name} timed out after {tool.timeout_s}s; try a narrower query"
                    ) from exc
            except (ToolDenied, ToolFailed) as exc:
                set_attrs(sp, **{"ghidha.ok": False, "error.type": type(exc).__name__})
                self.calls.append(
                    ToolCall(agent, name, False, (time.perf_counter() - start) * 1000, str(exc), dict(args))
                )
                raise
            set_attrs(sp, **{"ghidha.ok": True})
            self.calls.append(
                ToolCall(agent, name, True, (time.perf_counter() - start) * 1000, None, dict(args))
            )
            return result
