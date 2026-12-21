"""API production layer: auth/roles, tenant isolation, correlation IDs, error envelope,
rate limiting, idempotency, metrics, simulate, cases over HTTP, SSE contract.
(PDF: FastAPI architecture, User request lifecycle, Observability, Identity & security.)"""

import json

import pytest
from fastapi.testclient import TestClient
from ghidha_api.main import create_app
from ghidha_api.platform import RateLimiter

from tests.scenarios.test_case_scenarios import files_for

OFFICER = {"x-dev-user": "officer1", "x-dev-roles": "QA.Officer"}
SENIOR = {"x-dev-user": "senior1", "x-dev-roles": "QA.Senior"}
IMPORTER = {"x-dev-user": "imp1", "x-dev-roles": "Importer"}
OPS = {"x-dev-user": "ops1", "x-dev-roles": "Platform.Engineer"}


def sse(text):
    out, name = [], None
    for line in text.splitlines():
        if line.startswith("event:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and name:
            out.append((name, json.loads(line.split(":", 1)[1].strip())))
    return out


@pytest.fixture
def client():
    with TestClient(create_app()) as c:
        yield c


def test_sse_contract_and_answer_record(client):
    r = client.post("/ask", json={"question": "What are the halal requirements in Kuwait?"}, headers=OFFICER)
    names = [n for n, _ in sse(r.text)]
    assert (
        names[0] == "meta"
        and names[1] == "passages"
        and "token" in names
        and names[-2:] == ["final", "answer"]
    )
    rec = sse(r.text)[-1][1]
    assert (
        rec["outcome"] == "answered" and rec["cost_usd"] > 0 and rec["tokens"] > 0 and rec["corpus_version"]
    )


def test_correlation_id_is_echoed_or_generated(client):
    r = client.get("/health", headers={"x-correlation-id": "abc-123"})
    assert r.headers["x-correlation-id"] == "abc-123"
    assert len(client.get("/health").headers["x-correlation-id"]) >= 32


def test_error_envelope_carries_correlation_id(client):
    r = client.post("/ask", json={"question": ""}, headers=OFFICER)
    body = r.json()["error"]
    assert r.status_code == 422 and body["code"] == "validation_error"
    assert body["correlation_id"] == r.headers["x-correlation-id"]


def test_role_checks(client):
    assert (
        client.post(
            "/simulate", json={"product": "frozen_fish", "jurisdiction": "OM", "seed": 1}, headers=OFFICER
        ).status_code
        == 403
    )
    assert client.get("/metrics", headers=OFFICER).status_code == 403
    assert client.get("/review-queue", headers=IMPORTER).status_code == 403


def test_simulate_is_deterministic_and_model_free(client):
    h = {"x-dev-roles": "Trainer"}
    body = {"product": "chilled_meat", "jurisdiction": "SA", "fault": "warm_excursion", "seed": 7}
    a, b = (
        client.post("/simulate", json=body, headers=h).json(),
        client.post("/simulate", json=body, headers=h).json(),
    )
    assert a == b and a["assessment"]["outcome"] == "hold"
    assert client.post("/simulate", json={**body, "product": "caviar"}, headers=h).status_code == 404


def test_rate_limit_returns_429_with_retry_after_and_rejected_requests_do_not_count():
    with TestClient(create_app()) as c:
        c.app.state.limiter = RateLimiter(per_minute=1, burst=2)
        for _ in range(5):  # unauthorised/invalid requests are rejected before the limiter
            c.post("/ask", json={"question": ""}, headers=OFFICER)
        h = {"x-dev-roles": "Trainer", "x-dev-user": "t1"}
        body = {"product": "frozen_fish", "jurisdiction": "OM", "seed": 1}
        codes = [c.post("/simulate", json=body, headers=h).status_code for _ in range(3)]
        assert codes == [200, 200, 429]
        r = c.post("/simulate", json=body, headers=h)
        assert int(r.headers["retry-after"]) >= 1 and r.json()["error"]["code"] == "rate_limited"
        assert (
            c.post("/simulate", json=body, headers={**h, "x-dev-user": "t2"}).status_code == 200
        )  # per user


def test_metrics_after_traffic(client):
    client.post("/ask", json={"question": "What are the halal requirements in Kuwait?"}, headers=OFFICER)
    text = client.get("/metrics", headers=OPS).text
    assert 'ghidha_ask_total{outcome="answered"}' in text and "ghidha_cost_usd_total" in text
    assert "ghidha_ask_ttft_ms_p95" in text


def test_case_over_http_with_idempotency_roles_and_tenant_isolation(client):
    files = files_for(fault="warm_excursion")
    r1 = client.post("/cases", json={"files": files}, headers={**OFFICER, "Idempotency-Key": "abc"})
    r2 = client.post("/cases", json={"files": files}, headers={**OFFICER, "Idempotency-Key": "abc"})
    assert r1.status_code == 201 and r1.json()["case_id"] == r2.json()["case_id"]
    cid = r1.json()["case_id"]
    assert r1.json()["pending"]["checkpoint"] == "H3"
    # another tenant cannot see it
    assert client.get(f"/cases/{cid}", headers={**OFFICER, "x-dev-tenant": "other"}).status_code == 404
    # an importer cannot approve
    assert (
        client.post(
            f"/cases/{cid}/resume",
            json={"checkpoint": "H3", "payload": {"action": "approve"}},
            headers=IMPORTER,
        ).status_code
        == 403
    )
    # wrong checkpoint
    assert (
        client.post(
            f"/cases/{cid}/resume", json={"checkpoint": "H4", "payload": {}}, headers=SENIOR
        ).status_code
        == 409
    )
    # the client cannot spoof the approver identity
    v = client.post(
        f"/cases/{cid}/resume",
        json={"checkpoint": "H3", "payload": {"action": "approve", "by": "someone"}},
        headers=OFFICER,
    ).json()
    assert v["human_actions"][-1]["by"] == "officer1" and v["pending"]["checkpoint"] == "H4"
    queue = client.get("/review-queue", headers=OFFICER).json()
    assert any(c["case_id"] == cid and c["checkpoint"] == "H4" for c in queue["cases"])
    assert (
        client.post(
            f"/cases/{cid}/resume",
            json={"checkpoint": "H4", "payload": {"action": "confirm"}},
            headers=OFFICER,
        ).status_code
        == 403
    )
    v = client.post(
        f"/cases/{cid}/resume", json={"checkpoint": "H4", "payload": {"action": "confirm"}}, headers=SENIOR
    ).json()
    assert v["final"]["outcome"] == "hold" and v["final"]["signed_off_by"] == "senior1"


def test_session_follow_up_over_http(client):
    client.post(
        "/ask",
        json={"question": "What are the labelling rules in Qatar?", "session_id": "s-1"},
        headers=OFFICER,
    )
    r = client.post("/ask", json={"question": "and the penalties?", "session_id": "s-1"}, headers=OFFICER)
    rec = sse(r.text)[-1][1]
    assert rec["passages"] and all(p["key"].startswith("QA-") for p in rec["passages"])
