"""Exact and semantic caching, Redis adapter, conversation memory.
(PDF: Semantic cache / prompt cache, Memory & state, Token economics #10-#11, #16.)"""

import fakeredis.aioredis
from ghidha_adapters.redis_cache import RedisCache
from ghidha_agents.cache import InMemoryCache, SemanticCache, cache_key
from ghidha_agents.memory import SessionMemory, Turn, contextualize
from ghidha_ports.fakes import FakeChatModel

from tests.conftest import run_graph

Q = "What are the halal requirements in Kuwait?"


async def test_exact_cache_hit_makes_zero_model_calls(make_graph):
    graph, deps = make_graph(cache=InMemoryCache())
    first, _ = await run_graph(graph, Q, tenant_id="t1")
    calls = len(deps.models["fast"].calls) + len(deps.models["strong"].calls)
    second, events = await run_graph(graph, Q.upper() + "  ", tenant_id="t1")  # normalised key
    assert second["cache_hit"] == "exact" and second["answer"] == first["answer"]
    assert len(deps.models["fast"].calls) + len(deps.models["strong"].calls) == calls
    assert any(e["type"] == "token" for e in events) and "cache:exact" in second["notices"]


async def test_cache_is_scoped_by_tenant(make_graph):
    graph, _ = make_graph(cache=InMemoryCache())
    await run_graph(graph, Q, tenant_id="t1")
    other, _ = await run_graph(graph, Q, tenant_id="t2")
    assert other.get("cache_hit") is None


def test_cache_key_changes_with_corpus_prompt_or_rule_pack_version():
    base = dict(
        jurisdictions=["KW"], tenant_id="t", corpus_version="c1", prompt_version="p1", rule_pack_version="r1"
    )
    k = cache_key(Q, **base)
    for field, value in [("corpus_version", "c2"), ("prompt_version", "p2"), ("rule_pack_version", "r2")]:
        assert cache_key(Q, **{**base, field: value}) != k


async def test_only_verified_answers_are_cached(make_graph):
    graph, _ = make_graph(cache=InMemoryCache(), strong=FakeChatModel("strong", judge_supported=False))
    first, _ = await run_graph(graph, Q)
    assert first["outcome"] == "needs_review"
    again, _ = await run_graph(graph, Q)
    assert again.get("cache_hit") is None


async def test_cache_ttl_expiry():
    c = InMemoryCache()
    await c.set("k", "v", ttl_s=-1)
    assert await c.get("k") is None


async def test_semantic_cache_is_off_by_default_and_strict_when_on(make_graph):
    graph, deps = make_graph()
    assert deps.semantic_cache is None
    graph, _ = make_graph(semantic_cache=SemanticCache(threshold=0.97))
    await run_graph(graph, Q)
    near, _ = await run_graph(graph, "What are the halal requirements in Kuwait ?!")
    assert near["cache_hit"] in ("semantic", "exact")
    different, _ = await run_graph(graph, "What are the labelling requirements in Kuwait?")
    assert different.get("cache_hit") is None


async def test_redis_cache_adapter_roundtrip_and_outage():
    cache = RedisCache(fakeredis.aioredis.FakeRedis())
    await cache.set("k", "v", 60)
    assert await cache.get("k") == "v"

    class Down:
        async def get(self, *a):
            raise ConnectionError

        async def set(self, *a, **k):
            raise ConnectionError

    broken = RedisCache(Down())
    assert await broken.get("k") is None
    await broken.set("k", "v", 1)  # must not raise


def test_memory_contextualizes_follow_ups():
    hist = [
        Turn(
            question="What are the labelling rules in Qatar?",
            jurisdictions=["QA"],
            topics=[],
            outcome="answered",
            cited=[],
        )
    ]
    ctx = contextualize("and the penalties?", [], hist)
    assert ctx["jurisdictions"] == ["QA"] and "labelling rules in Qatar" in ctx["extra_query"]
    ctx = contextualize("What about Oman?", ["OM"], hist)
    assert ctx["jurisdictions"] == ["OM"] and "topic" in ctx["inherited"]
    assert contextualize("x", [], [])["inherited"] == []


def test_memory_is_pruned_isolated_and_minimal():
    m = SessionMemory(max_turns=2)
    for i in range(5):
        m.add("s1", Turn(question=f"q{i}", jurisdictions=[], topics=[], outcome="answered", cited=[]))
    assert [t.question for t in m.history("s1")] == ["q3", "q4"]
    assert m.history("s2") == [] and m.history(None) == []
    assert not hasattr(m.history("s1")[0], "answer")  # data minimisation: no answer text stored


async def test_follow_up_question_inherits_jurisdiction_through_the_graph(make_graph):
    graph, _ = make_graph(memory=SessionMemory())
    await run_graph(graph, "What are the labelling rules in Qatar?", session_id="s1")
    final, _ = await run_graph(graph, "and the penalties?", session_id="s1")
    assert final["understanding"]["jurisdictions"] == ["QA"]
    assert all(p["jurisdiction"] == "QA" for p in final["passages"])
