"""MCP server: exposes GHIDHA's read-only tools to external AI clients (Claude Desktop,
VS Code, Copilot Studio, Azure AI Foundry agents) over the Model Context Protocol.

    python -m ghidha_api.mcp_server            # stdio transport (local clients)

Tools go through the same `ToolRegistry` as the agents, with the "mcp" allowlist: argument
validation, timeouts and the call log apply. No tool writes data or decides an outcome.
Production: run behind APIM with Entra ID auth on the streamable-HTTP transport.
"""

from __future__ import annotations

import json
from typing import Any

from ghidha_adapters.factory import build_pipeline
from ghidha_adapters.settings import get_settings
from ghidha_agents.tools import ToolDenied, ToolFailed, ToolRegistry
from mcp.server.fastmcp import FastMCP


def build_mcp(registry: ToolRegistry | None = None) -> FastMCP:
    reg = registry or ToolRegistry(build_pipeline(get_settings()))
    server = FastMCP(
        "ghidha",
        instructions=(
            "GCC cold-chain food compliance tools. Results are advisory and cite their sources. "
            "Only the rules engine (assess_shipment) produces a shipment outcome; a qualified "
            "officer makes the decision."
        ),
    )

    async def run(name: str, args: dict[str, Any]) -> str:
        try:
            result = await reg.call("mcp", name, args)
        except (ToolDenied, ToolFailed) as exc:
            return json.dumps({"error": str(exc)})
        if hasattr(result, "model_dump"):
            result = result.model_dump(mode="json")
        return json.dumps(result, ensure_ascii=False, default=str)

    @server.tool(description="Search GCC food law and standards. Returns passages with citation keys.")
    async def search_regulations(query: str, jurisdictions: list[str] | None = None) -> str:
        return await run("search_regulations", {"query": query, "jurisdictions": jurisdictions or []})

    @server.tool(
        description="Get the full text of a source by citation key, e.g. AE-PROFILE:import_clearance."
    )
    async def get_source(citation_key: str) -> str:
        return await run("get_source", {"citation_key": citation_key})

    @server.tool(description="Run the deterministic cold-chain rules engine on a shipment JSON.")
    async def assess_shipment(shipment: dict[str, Any]) -> str:
        return await run("assess_shipment", {"shipment": shipment})

    @server.tool(
        description="Generate a synthetic shipment (product, jurisdiction, fault, seed) and its outcome."
    )
    async def simulate_shipment(product: str, jurisdiction: str, fault: str = "none", seed: int = 1) -> str:
        return await run(
            "simulate_shipment",
            {"product": product, "jurisdiction": jurisdiction, "fault": fault, "seed": seed},
        )

    @server.tool(description="List the evidence a product's review requires.")
    async def required_evidence(product: str) -> str:
        return await run("required_evidence", {"product": product})

    @server.tool(description="List supported products.")
    async def list_products() -> str:
        return await run("list_products", {})

    return server


if __name__ == "__main__":
    build_mcp().run()
