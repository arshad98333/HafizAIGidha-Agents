"""Durable Case-graph checkpoints: keyless PostgreSQL connections, and a paused human review
surviving an API restart.

The restart test runs against a real PostgreSQL when GHIDHA_TEST_PG_CONNINFO is set
(CI starts a postgres service); otherwise it is skipped.
"""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from ghidha_adapters import checkpoint, identity
from ghidha_adapters.settings import Settings
from langgraph.checkpoint.memory import InMemorySaver

from tests.scenarios.test_case_scenarios import files_for

OFFICER = {"x-dev-user": "officer1", "x-dev-roles": "QA.Officer"}
SENIOR = {"x-dev-user": "senior1", "x-dev-roles": "QA.Senior"}
PG = os.environ.get("GHIDHA_TEST_PG_CONNINFO")


class CountingCredential:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get_token(self, scope: str):  # azure-identity credential shape
        self.calls.append(scope)

        class T:
            token = f"tok-{len(self.calls)}"

        return T()


async def test_without_a_host_cases_stay_in_memory_and_close_is_safe(caplog):
    saver, close = await checkpoint.open_checkpointer(Settings(postgres_host=""))
    assert isinstance(saver, InMemorySaver)
    await close()
    assert "case_store_in_memory" in caplog.text


async def test_every_new_connection_signs_in_with_a_fresh_entra_token():
    cred = CountingCredential()
    settings = Settings(postgres_host="pg.example", postgres_user="id-api", postgres_database="ghidha")
    conninfo = checkpoint.conninfo_factory(settings, cred)
    first, second = await conninfo(), await conninfo()
    assert "password=tok-1" in first and "password=tok-2" in second
    assert "sslmode=require" in first and "user=id-api" in first and "dbname=ghidha" in first
    assert cred.calls == [identity.SCOPES["postgres"]] * 2


async def test_configured_but_unreachable_postgres_fails_fast(monkeypatch):
    monkeypatch.setattr(
        identity,
        "postgres_conninfo",
        lambda *a, **k: "host=127.0.0.1 port=1 dbname=x user=x connect_timeout=1",
    )
    with pytest.raises(Exception):  # noqa: B017 - pool timeout or connection error, never silent memory
        await checkpoint.open_checkpointer(
            Settings(postgres_host="127.0.0.1", postgres_user="x", postgres_open_timeout_s=2)
        )


@pytest.mark.skipif(not PG, reason="set GHIDHA_TEST_PG_CONNINFO to run against PostgreSQL")
def test_a_paused_case_survives_an_api_restart_and_finishes_on_the_new_instance(monkeypatch):
    from ghidha_api.main import create_app

    monkeypatch.setenv("GHIDHA_POSTGRES_HOST", "test-pg")
    monkeypatch.setenv("GHIDHA_POSTGRES_USER", "ghidha")
    monkeypatch.setattr(identity, "postgres_conninfo", lambda *a, **k: PG)

    with TestClient(create_app()) as before:  # instance 1 starts the case; it pauses at H3
        r = before.post("/cases", json={"files": files_for(fault="warm_excursion")}, headers=OFFICER)
        cid = r.json()["case_id"]
        assert r.json()["pending"]["checkpoint"] == "H3"

    with TestClient(create_app()) as after:  # instance 2: fresh memory, same database
        assert after.get(f"/cases/{cid}", headers=OFFICER).json()["pending"]["checkpoint"] == "H3"
        queue = after.get("/review-queue", headers=OFFICER).json()["cases"]
        assert any(c["case_id"] == cid for c in queue)
        assert after.get(f"/cases/{cid}", headers={**OFFICER, "x-dev-tenant": "other"}).status_code == 404
        v = after.post(
            f"/cases/{cid}/resume",
            json={"checkpoint": "H3", "payload": {"action": "approve"}},
            headers=OFFICER,
        ).json()
        assert v["pending"]["checkpoint"] == "H4"
        v = after.post(
            f"/cases/{cid}/resume",
            json={"checkpoint": "H4", "payload": {"action": "confirm"}},
            headers=SENIOR,
        ).json()
        assert v["final"]["outcome"] == "hold" and v["final"]["signed_off_by"] == "senior1"
