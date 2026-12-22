"""Per-account token limits: metering every model call, daily and monthly allowances, admin
overrides, the limit-reached error, shared Redis counters, and self-registration roles."""

import asyncio
import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from ghidha_api.quotas import (
    Limits,
    MemoryUsageCounter,
    MeteredChatModel,
    Quotas,
    TokenLimitReached,
    current_account,
    periods,
)
from ghidha_ports.fakes import FakeChatModel

OFFICER = "officer@example.com"
ADMIN = "boss@example.com"


def headers(user, roles="QA.Officer"):
    return {"x-dev-user": user, "x-dev-roles": roles, "x-ghidha-csrf": "1"}


def ask(c, user=OFFICER, q="What temperature must chilled yogurt stay at in the UAE?"):
    return c.post("/ask", json={"question": q}, headers=headers(user))


def answer_of(r):
    return json.loads([x for x in r.text.splitlines() if x.startswith("data:")][-1][5:])


@pytest.fixture
def make_client(monkeypatch):
    def make(daily=250_000, monthly=5_000_000, **env):
        monkeypatch.setenv("GHIDHA_TOKEN_LIMIT_DAILY", str(daily))
        monkeypatch.setenv("GHIDHA_TOKEN_LIMIT_MONTHLY", str(monthly))
        monkeypatch.setenv("GHIDHA_EXACT_CACHE_ENABLED", "false")  # every question reaches a model
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        from ghidha_api.main import create_app

        return TestClient(create_app())

    return make


# ---------------------------------------------------------------- periods and counters


def at(y, m, d, h=12):
    return datetime(y, m, d, h, tzinfo=UTC).timestamp()


def test_periods_are_utc_days_and_months_and_roll_over_the_year():
    day, month = periods("A@Example.com ", at(2026, 12, 31, 23))
    assert day.key == "usage:a@example.com:d:20261231"
    assert month.key == "usage:a@example.com:m:202612"
    assert day.resets_at == at(2027, 1, 1, 0) and month.resets_at == at(2027, 1, 1, 0)
    day, month = periods("a@example.com", at(2026, 2, 10))
    assert day.resets_at == at(2026, 2, 11, 0) and month.resets_at == at(2026, 3, 1, 0)


def test_record_counts_against_both_periods_and_check_blocks_at_the_limit():
    q = Quotas(MemoryUsageCounter())
    limits = Limits(daily=100, monthly=1000)
    asyncio.run(q.record("a@x.com", 60))
    asyncio.run(q.check("a@x.com", limits))  # 60 < 100: allowed
    asyncio.run(q.record("a@x.com", 40))
    with pytest.raises(TokenLimitReached) as err:
        asyncio.run(q.check("a@x.com", limits))
    assert err.value.period.name == "daily" and err.value.used == 100 and err.value.limit == 100
    view = asyncio.run(q.usage("a@x.com", limits))
    assert view["daily"]["remaining"] == 0 and view["monthly"]["used"] == 100


def test_the_monthly_limit_is_reported_first_when_both_are_reached():
    q = Quotas(MemoryUsageCounter())
    asyncio.run(q.record("a@x.com", 500))
    with pytest.raises(TokenLimitReached) as err:
        asyncio.run(q.check("a@x.com", Limits(daily=100, monthly=500)))
    assert err.value.period.name == "monthly"


def test_a_zero_limit_blocks_all_model_use():
    with pytest.raises(TokenLimitReached):
        asyncio.run(Quotas(MemoryUsageCounter()).check("a@x.com", Limits(daily=0, monthly=10)))


class BrokenCounter:
    async def add(self, keys, tokens):
        raise ConnectionError("redis down")

    async def get(self, keys):
        raise ConnectionError("redis down")


def test_a_counter_outage_fails_open_and_is_counted():
    from ghidha_api.platform import Metrics

    m = Metrics()
    q = Quotas(BrokenCounter(), m)
    asyncio.run(q.check("a@x.com", Limits(daily=1, monthly=1)))  # no exception: requests still run
    asyncio.run(q.record("a@x.com", 10))
    assert "usage_counter_errors_total" in m.render({})


# ---------------------------------------------------------------- metering


def test_metered_model_charges_the_current_account_only():
    q = Quotas(MemoryUsageCounter())
    model = MeteredChatModel(FakeChatModel("fast"), q)
    msgs = [{"role": "user", "content": "hello"}]

    async def run(account):
        token = current_account.set(account)
        try:
            return await model.complete(msgs, purpose="test", max_output_tokens=50)
        finally:
            current_account.reset(token)

    result = asyncio.run(run("a@x.com"))
    asyncio.run(run(None))  # no signed-in request (evals, start-up): not charged
    used = asyncio.run(q.usage("a@x.com", Limits(10**6, 10**6)))["daily"]["used"]
    assert used == result.usage.total > 0
    assert model.tier == "fast"


def test_metered_model_is_transparent_for_settings():
    inner = FakeChatModel("strong")
    model = MeteredChatModel(inner, Quotas(MemoryUsageCounter()))
    model.judge_supported = False  # a switch set on the wrapper reaches the real model
    assert inner.judge_supported is False and model.judge_supported is False


# ---------------------------------------------------------------- API


def test_an_answer_is_charged_to_the_account_and_shown_in_usage(make_client):
    with make_client() as c:
        rec = answer_of(ask(c))
        usage = c.get("/me/usage", headers=headers(OFFICER)).json()
        assert usage["daily"]["used"] >= rec["tokens"] > 0
        assert usage["daily"]["limit"] == 250_000 and usage["monthly"]["limit"] == 5_000_000
        other = c.get("/me/usage", headers=headers("someone@else.com")).json()
        assert other["daily"]["used"] == 0  # usage is per account


def test_asking_past_the_limit_returns_token_limit_with_the_reset_time(make_client):
    with make_client(daily=1) as c:
        assert answer_of(ask(c))["outcome"] in ("answered", "needs_review")  # first request runs
        r = ask(c)
        assert r.status_code == 429
        err = r.json()["error"]
        assert err["code"] == "token_limit" and err["period"] == "daily" and err["limit"] == 1
        assert int(r.headers["retry-after"]) > 0 and err["resets_at"] > 0
        assert ask(c, user="fresh@example.com").status_code == 200  # other accounts unaffected


def test_cases_are_blocked_too(make_client):
    with make_client(daily=0) as c:
        r = c.post(
            "/cases",
            json={"files": [{"name": "cert.txt", "text": "Health certificate. Product: chilled_dairy"}]},
            headers=headers(OFFICER),
        )
        assert r.status_code == 429 and r.json()["error"]["code"] == "token_limit"


def test_an_admin_can_override_and_reset_one_accounts_limits(make_client):
    admin = headers(ADMIN, "Admin")
    with make_client(daily=1) as c:
        assert (
            c.post(
                "/admin/users", json={"email": OFFICER, "roles": ["QA.Officer"]}, headers=admin
            ).status_code
            == 201
        )
        ask(c)
        assert ask(c).status_code == 429
        r = c.put(f"/admin/users/{OFFICER}", json={"token_limit_daily": 1_000_000}, headers=admin)
        assert r.status_code == 200
        assert r.json()["limits"] == {"daily": 1_000_000, "monthly": 5_000_000}
        assert r.json()["default_limits"] == {"daily": 1, "monthly": 5_000_000}
        assert r.json()["roles"] == ["QA.Officer"]  # leaving fields out keeps them
        assert ask(c).status_code == 200
        listed = {u["email"]: u for u in c.get("/admin/users", headers=admin).json()}
        assert listed[OFFICER]["usage"]["daily"]["used"] > 0
        r = c.put(f"/admin/users/{OFFICER}", json={"token_limit_daily": None}, headers=admin)
        assert r.json()["limits"]["daily"] == 1  # null: back to the default
        assert (
            c.put(f"/admin/users/{OFFICER}", json={"token_limit_daily": -5}, headers=admin).status_code == 422
        )


def test_only_admins_change_limits(make_client):
    with make_client() as c:
        r = c.put(f"/admin/users/{OFFICER}", json={"token_limit_daily": 10**9}, headers=headers(OFFICER))
        assert r.status_code == 403


# ---------------------------------------------------------------- self-registration


def test_a_self_registered_account_gets_the_sign_up_roles(make_client, monkeypatch):
    monkeypatch.setenv("GHIDHA_ENV", "local")
    with make_client(GHIDHA_SIGNUP_DEFAULT_ROLES="Importer") as c:
        me = c.post("/auth/dev", json={"email": "new@importer.com"}, headers={"x-ghidha-csrf": "1"}).json()
        assert me["roles"] == ["Importer"]
        acct = c.app.state.accounts.get("new@importer.com")
        assert acct.self_registered is True and acct.updated_by == "sign-up"


def test_invited_accounts_keep_their_invited_roles(make_client, monkeypatch):
    monkeypatch.setenv("GHIDHA_ENV", "local")
    with make_client(GHIDHA_SIGNUP_DEFAULT_ROLES="Importer") as c:
        c.post(
            "/admin/users",
            json={"email": "qa@x.com", "roles": ["QA.Senior"]},
            headers=headers(ADMIN, "Admin"),
        )
        me = c.post("/auth/dev", json={"email": "qa@x.com"}, headers={"x-ghidha-csrf": "1"}).json()
        assert me["roles"] == ["QA.Senior"]
        assert c.app.state.accounts.get("qa@x.com").self_registered is False


def test_without_sign_up_roles_new_accounts_wait_for_an_admin(make_client, monkeypatch):
    monkeypatch.setenv("GHIDHA_ENV", "local")
    with make_client(GHIDHA_SIGNUP_DEFAULT_ROLES="") as c:
        me = c.post("/auth/dev", json={"email": "new@x.com"}, headers={"x-ghidha-csrf": "1"}).json()
        assert me["roles"] == []


def test_a_misspelt_sign_up_role_stops_the_app_at_start_up(make_client):
    with pytest.raises(Exception, match="unknown roles"), make_client(GHIDHA_SIGNUP_DEFAULT_ROLES="Importr"):
        pass


def test_old_role_files_without_the_new_fields_still_load():
    from ghidha_adapters.blob_store import InMemoryObjectStore
    from ghidha_api.accounts import AccountStore

    objects = InMemoryObjectStore()
    old = {"accounts": [{"email": "a@x.com", "roles": ["QA.Officer"], "retired_field": 1}]}
    asyncio.run(objects.put("config", "rbac/accounts.json", json.dumps(old).encode(), "application/json"))
    store = AccountStore(objects, set())
    asyncio.run(store.load())
    assert store.get("a@x.com").roles == ["QA.Officer"] and store.get("a@x.com").token_limit_daily is None


# ---------------------------------------------------------------- Redis counters


class FakePipeline:
    def __init__(self, data):
        self.data, self.ops = data, []

    def incrby(self, key, n):
        self.ops.append(("incrby", key, n))

    def expire(self, key, ttl):
        self.ops.append(("expire", key, ttl))

    async def execute(self):
        for op, key, n in self.ops:
            if op == "incrby":
                self.data[key] = self.data.get(key, 0) + n


class FakeRedis:
    def __init__(self):
        self.data, self.pipes = {}, []

    def pipeline(self, transaction=False):
        p = FakePipeline(self.data)
        self.pipes.append(p)
        return p

    async def mget(self, keys):
        return [str(self.data[k]).encode() if k in self.data else None for k in keys]


def test_redis_counters_add_with_expiry_and_read_back():
    from ghidha_adapters.redis_usage import RedisUsageCounter

    redis = FakeRedis()
    q = Quotas(RedisUsageCounter(redis))
    asyncio.run(q.record("a@x.com", 30))
    asyncio.run(q.record("a@x.com", 12))
    view = asyncio.run(q.usage("a@x.com", Limits(100, 1000)))
    assert view["daily"]["used"] == 42 and view["monthly"]["used"] == 42
    ops = redis.pipes[0].ops
    assert [o[0] for o in ops] == ["incrby", "expire", "incrby", "expire"]
    assert all(k.startswith("ghidha:usage:a@x.com:") for _, k, _ in ops)
