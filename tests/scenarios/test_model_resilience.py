"""Fallback models, timeouts, circuit breakers, budgets and cost.
(PDF: Agent failure modes, Streaming 'timeout & fallback for slow models', Token economics.)"""

from ghidha_agents.fallback import AllModelsFailed, Timeouts, call_with_fallback
from ghidha_agents.resilience import Breakers, CircuitBreaker, cost_usd
from ghidha_ports.fakes import FakeChatModel

from tests.conftest import run_graph

Q = "What are the labelling rules in Oman?"


def gen_trace(final):
    return [t for t in final["trace"] if t["node"] == "generate"][-1]


async def test_slow_first_token_falls_through_to_next_tier(make_graph):
    graph, _ = make_graph(
        fast=FakeChatModel("fast", stall=True), timeouts=Timeouts(first_token_s=0.05, total_s=1)
    )
    final, _ = await run_graph(graph, Q)
    assert final["outcome"] == "answered" and gen_trace(final)["fallback_step"] == 3
    assert gen_trace(final)["attempts"][0]["status"] == 408


async def test_total_timeout_on_non_streaming_call():
    slow = FakeChatModel("fast", delay_s=1)
    try:
        await call_with_fallback(
            {"fast": slow},
            "fast",
            [{"role": "user", "content": "x"}],
            purpose="judge",
            max_output_tokens=10,
            timeouts=Timeouts(first_token_s=None, total_s=0.05),
        )
    except AllModelsFailed as exc:
        assert exc.attempts[0]["status"] == 408
    else:
        raise AssertionError("expected timeout")


async def test_mid_stream_failure_resets_client_and_falls_back(make_graph):
    graph, _ = make_graph(fast=FakeChatModel("fast", fail_mid_stream=True))
    final, events = await run_graph(graph, Q)
    assert any(e["type"] == "reset" and e["reason"] == "model_failed_mid_stream" for e in events)
    assert final["outcome"] == "answered" and final["answer_tier"] == "strong"


async def test_transient_failure_recovers_on_other_tier(make_graph):
    graph, _ = make_graph(fast=FakeChatModel("fast", fail_times=1))
    final, _ = await run_graph(graph, Q)
    assert final["outcome"] == "answered" and gen_trace(final)["fallback_step"] == 3


async def test_circuit_breaker_opens_and_skips_a_dead_tier(make_graph):
    fast = FakeChatModel("fast", fail_on={"generate"})
    breakers = Breakers(failure_threshold=2, cooldown_s=60)
    graph, _ = make_graph(fast=fast, breakers=breakers)
    for _ in range(2):
        await run_graph(graph, Q)
    assert breakers.snapshot()["fast"] == "open"
    calls_before = fast.calls.count("generate")
    final, _ = await run_graph(graph, Q)
    assert fast.calls.count("generate") == calls_before  # skipped, no timeout paid
    assert gen_trace(final)["attempts"][0]["skipped"] == "circuit_open"
    assert final["outcome"] == "answered"


def test_circuit_breaker_half_opens_after_cooldown_and_closes_on_success():
    now = [0.0]
    b = CircuitBreaker(failure_threshold=1, cooldown_s=10, clock=lambda: now[0])
    b.failure()
    assert b.state == "open" and not b.allow()
    now[0] = 11
    assert b.state == "half_open" and b.allow()
    b.failure()  # a failed probe re-opens immediately
    assert b.state == "open"
    now[0] = 25
    b.success()
    assert b.state == "closed"


async def test_alternate_provider_then_degraded(make_graph):
    down = {"*"}
    graph, _ = make_graph(
        fast=FakeChatModel("fast", fail_on=down),
        strong=FakeChatModel("strong", fail_on=down),
        alternate=FakeChatModel("alternate"),
    )
    final, _ = await run_graph(graph, Q)
    assert gen_trace(final)["fallback_step"] == 4
    graph, _ = make_graph(
        fast=FakeChatModel("fast", fail_on=down),
        strong=FakeChatModel("strong", fail_on=down),
        alternate=FakeChatModel("alternate", fail_on=down),
    )
    final, _ = await run_graph(graph, Q)
    assert final["outcome"] == "degraded" and "[OM-PROFILE:" in final["answer"]


async def test_alternate_provider_disabled_skips_step_4(make_graph):
    graph, _ = make_graph(
        fast=FakeChatModel("fast", fail_on={"*"}),
        strong=FakeChatModel("strong", fail_on={"*"}),
        alternate=FakeChatModel("alternate"),
        allow_alternate=False,
    )
    final, _ = await run_graph(graph, Q)
    assert final["outcome"] == "degraded"


async def test_understand_failure_falls_back_to_code_rewrite(make_graph):
    graph, _ = make_graph(
        fast=FakeChatModel("fast", fail_on={"understand"}),
        strong=FakeChatModel("strong", fail_on={"understand"}),
    )
    final, _ = await run_graph(graph, "ما متطلبات البطاقة الغذائية في السعودية؟")
    u = [t for t in final["trace"] if t["node"] == "understand"][0]
    assert u["mode"] == "code_fallback" and final["outcome"] == "answered"


async def test_judge_unavailable_means_needs_review_not_verified(make_graph):
    graph, _ = make_graph(strong=FakeChatModel("strong", fail_on={"judge"}))
    final, _ = await run_graph(graph, "ما متطلبات البطاقة الغذائية في السعودية؟")
    assert final["outcome"] == "needs_review" and "judge_unavailable" in final["verdict"]["reasons"]


async def test_budget_caps_model_calls_in_worst_case(make_graph):
    graph, _ = make_graph(
        fast=FakeChatModel("fast", bad_citation=True), strong=FakeChatModel("strong", judge_supported=False)
    )
    final, _ = await run_graph(graph, "What are the halal requirements in Kuwait?")
    assert final["budget"]["model_calls"] <= 4 and final["outcome"] == "needs_review"


async def test_cost_and_token_accounting_per_call(make_graph):
    graph, _ = make_graph()
    final, _ = await run_graph(graph, "ما هي غرامة بيع غذاء فاسد في الإمارات؟")
    purposes = [u["purpose"] for u in final["usage"]]
    assert purposes == ["understand", "generate", "judge"]
    assert (
        final["cost_usd"] > 0 and abs(final["cost_usd"] - sum(u["cost_usd"] for u in final["usage"])) < 1e-6
    )


def test_cached_prompt_tokens_cost_less():
    assert cost_usd("strong", 10_000, 8_000, 500) < cost_usd("strong", 10_000, 0, 500)


async def test_context_overflow_guard_drops_lowest_ranked_passages(make_graph):
    graph, _ = make_graph(context_limit_tokens=2500, max_answer_tokens=500)
    final, _ = await run_graph(graph, "What documents are needed to import food into Bahrain?")
    assert final["outcome"] in ("answered", "needs_review")
