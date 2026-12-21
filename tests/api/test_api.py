import json

from fastapi.testclient import TestClient


def _events(text: str) -> list[tuple[str, dict]]:
    out, name = [], None
    for line in text.splitlines():
        if line.startswith("event:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and name:
            out.append((name, json.loads(line.split(":", 1)[1].strip())))
    return out


def test_health_and_ready():
    from ghidha_api.main import create_app

    with TestClient(create_app()) as c:
        assert c.get("/health").json() == {"status": "ok"}
        assert c.get("/ready").status_code == 200


def test_ask_streams_tokens_then_answer_and_review_queue_works():
    from ghidha_api.main import create_app

    with TestClient(create_app()) as c:
        r = c.post("/ask", json={"question": "What are the import documents for Saudi Arabia?"})
        assert r.status_code == 200
        ev = _events(r.text)
        names = [n for n, _ in ev]
        assert names[0] == "meta" and "token" in names and names[-1] == "answer"
        answer = ev[-1][1]
        assert answer["outcome"] == "answered" and answer["citations"]
        assert c.get("/review-queue").status_code == 200
        fb = c.post("/feedback", json={"request_id": answer["request_id"], "rating": "up"})
        assert fb.status_code == 204


def test_auth_required_when_enabled(monkeypatch):
    monkeypatch.setenv("GHIDHA_AUTH_DISABLED", "false")
    from ghidha_api.main import create_app

    with TestClient(create_app()) as c:
        assert c.post("/ask", json={"question": "hello there"}).status_code == 401


def test_auth_disabled_refused_in_prod(monkeypatch):
    import pytest
    from ghidha_adapters.settings import get_settings

    monkeypatch.setenv("GHIDHA_ENV", "prod")
    with pytest.raises(RuntimeError):
        get_settings()
