"""Agent metrics in the service: what each answer records, /ops/agent-metrics, /metrics, the
claim splitter, Entra discovery rules and the eval runner's three workflows."""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

Q = "What documents are needed to import chilled dairy into Saudi Arabia?"


@pytest.fixture
def client():
    from ghidha_api.main import create_app

    with TestClient(create_app()) as c:
        yield c


def test_each_answer_records_stream_timing_without_text(client):
    client.post("/ask", json={"question": Q, "session_id": "s1"})
    (rec,) = client.app.state.store.answers.values()
    assert rec["first_event_ms"] <= rec["ttft_ms"] <= rec["total_ms"]
    assert set(rec["itl_ms"]) == {"p50_ms", "p95_ms", "max_ms", "stalls"}
    kinds = {kind for _, kind, _ in rec["stream"]}
    assert "token" in kinds and "passages" in kinds  # status event before the first token
    assert all(len(e) == 3 and isinstance(e[2], bool) for e in rec["stream"])  # time, kind, has text
    assert rec["session_id"] == "s1" and rec["user"] and rec["at"] > 0


def test_ops_agent_metrics_reports_every_group_and_user_signals(client):
    for _ in range(2):  # the user asks the same thing again: a rephrase
        client.post("/ask", json={"question": Q, "session_id": "same-session"})
    first = next(iter(client.app.state.store.answers))
    client.post("/feedback", json={"request_id": first, "rating": "down", "reason": "missing documents"})

    body = client.get("/ops/agent-metrics").json()
    assert body["answers"] == 2
    s = body["summary"]
    assert s["latency"]["ttft_first_content_ms"]["p50"] is not None
    assert s["latency"]["itl_p50_ms"] is not None
    assert "ask:fast" in s["latency"]["e2e_by_workflow"] or "ask:strong" in s["latency"]["e2e_by_workflow"]
    assert s["outcome"]["groundedness"] == 1.0
    assert s["economics"]["tokens_per_task"]["mean"] > 0
    assert s["trajectory"]["context_utilization_max"] < 1
    b = body["behavioral"]
    assert b["sessions"] == 1 and b["rephrase_rate"] == 1.0 and b["thumbs_down_rate"] == 0.5
    assert b["return_7d"] == 0.0  # one user, one day


def test_ops_agent_metrics_needs_ops_read(client):
    assert client.get("/ops/agent-metrics", headers={"x-dev-roles": "Importer"}).status_code == 403


def test_prometheus_metrics_include_inter_token_latency(client):
    client.post("/ask", json={"question": Q})
    assert "ghidha_itl_ms_p95" in client.get("/metrics").text


def test_review_verdict_overrides_the_verifier():
    from ghidha_api.agent_metrics_view import ask_run

    rec = {
        "request_id": "r",
        "outcome": "answered",
        "verdict": {"passed": True},
        "answer": "",
        "passages": [],
    }
    assert ask_run(rec).success is True
    assert ask_run(rec, review={"verdict": "incorrect"}).success is False
    assert ask_run(rec, success=False).success is False
    assert ask_run(rec).claimed_success is True


def test_claims_are_sentences_with_their_citations():
    from ghidha_api.agent_metrics_view import claims_of

    text = "Imports need a health certificate [SA-PROFILE:import_clearance]. Yes. Fines apply under the law [RULE:R7]."
    assert claims_of(text) == [
        ("Imports need a health certificate .", ["SA-PROFILE:import_clearance"]),
        ("Fines apply under the law .", ["RULE:R7"]),
    ]


def test_entra_discovery_refuses_multi_tenant_authorities(monkeypatch):
    from ghidha_api import accounts

    def fake_get(url, timeout):
        assert url.endswith("/.well-known/openid-configuration")
        issuer = (
            "https://login.microsoftonline.com/{tenantid}/v2.0" if "common" in url else "https://iss/t/v2.0"
        )
        return httpx.Response(
            200, json={"issuer": issuer, "jwks_uri": "https://keys"}, request=httpx.Request("GET", url)
        )

    monkeypatch.setattr(accounts.httpx, "get", fake_get)
    accounts.discover.cache_clear()
    assert accounts.discover("https://login.microsoftonline.com/t/v2.0").issuer == "https://iss/t/v2.0"
    with pytest.raises(RuntimeError):
        accounts.discover("https://login.microsoftonline.com/common/v2.0")
    accounts.discover.cache_clear()


def test_eval_runner_workflows_produce_scored_runs():
    from evals.runners.agent_metrics_eval import ask_success, run_cases, run_research

    cases = asyncio.run(run_cases(k=1, products=1))
    assert len(cases) == 7 and all(r.success for r in cases)
    normal, faults, tool = asyncio.run(run_research(k=1))
    assert len(normal) == 12 and tool["right_tool_recall"] == 1.0
    assert [r.success for r in faults] == [False, False, False]
    rec = {"outcome": "answered", "verdict": {"passed": True, "cited": ["AE-PROFILE:fines"]}}
    assert ask_success(rec, ["UAE"]) and not ask_success(rec, ["Oman"])
