"""Tool registry (least privilege, schemas, timeouts) and the MCP server.
(PDF: MCP, Tool calling, Failure mode 'wrong tool use', Identity 'tool permissions'.)"""

import asyncio
import json

import pytest
from ghidha_agents.tools import ALLOWLIST, NoArgs, Tool, ToolDenied, ToolFailed, ToolRegistry
from ghidha_api.mcp_server import build_mcp
from mcp.shared.memory import create_connected_server_and_client_session


@pytest.fixture
def registry(pipeline):
    return ToolRegistry(pipeline)


async def test_agent_can_call_only_its_allowlisted_tools(registry):
    assert await registry.call("evidence_gaps", "required_evidence", {"product": "chilled_meat"})
    with pytest.raises(ToolDenied):
        await registry.call("drafting", "search_regulations", {"query": "halal"})
    with pytest.raises(ToolDenied):
        await registry.call("intake", "assess_shipment", {"shipment": {}})
    assert registry.calls[-1].ok is False and "may not call" in registry.calls[-1].error


async def test_unknown_tool_and_bad_arguments_are_rejected(registry):
    with pytest.raises(ToolDenied):
        await registry.call("mcp", "delete_everything", {})
    with pytest.raises(ToolFailed):
        await registry.call(
            "mcp", "simulate_shipment", {"product": "chilled_dairy", "jurisdiction": "XX", "seed": 1}
        )
    with pytest.raises(ToolFailed):
        await registry.call("mcp", "get_source", {"citation_key": "DROP TABLE"})


async def test_tool_timeout_is_enforced(registry):
    async def slow(_):
        await asyncio.sleep(5)

    registry.tools["slow"] = Tool("slow", "slow", NoArgs, slow, timeout_s=0.05)
    ALLOWLIST["test"] = {"slow"}
    with pytest.raises(ToolFailed, match="timed out"):
        await registry.call("test", "slow", {})


async def test_every_tool_is_read_only_and_logged(registry):
    assert all(t.read_only for t in registry.tools.values())
    await registry.call("mcp", "list_products", {})
    assert registry.calls[-1].ok and registry.calls[-1].ms >= 0


async def test_get_source_resolves_child_and_parent_keys(registry):
    child = await registry.call("mcp", "get_source", {"citation_key": "BH-PROFILE:import_clearance#1"})
    parent = await registry.call("mcp", "get_source", {"citation_key": "BH-PROFILE:import_clearance"})
    assert child["text"] in parent["text"] and len(parent["text"]) > len(child["text"])


async def test_mcp_server_lists_and_calls_tools(registry):
    server = build_mcp(registry)
    async with create_connected_server_and_client_session(server._mcp_server) as client:
        tools = {t.name for t in (await client.list_tools()).tools}
        assert tools == {
            "search_regulations",
            "get_source",
            "assess_shipment",
            "simulate_shipment",
            "required_evidence",
            "list_products",
        }
        res = await client.call_tool(
            "search_regulations", {"query": "halal certificate", "jurisdictions": ["KW"]}
        )
        hits = json.loads(res.content[0].text)
        assert hits and all(h["citation_key"].startswith("KW-") for h in hits)
        sim = json.loads(
            (
                await client.call_tool(
                    "simulate_shipment",
                    {"product": "frozen_fish", "jurisdiction": "OM", "fault": "severe_excursion", "seed": 9},
                )
            )
            .content[0]
            .text
        )
        assert sim["assessment"]["outcome"] == "reject"
        err = json.loads(
            (await client.call_tool("get_source", {"citation_key": "AE-PROFILE:nope"})).content[0].text
        )
        assert "error" in err
