"""agent_metrics: every metric against values worked out by hand."""

from datetime import date

import pytest
from agent_metrics import (
    ExpectedCall,
    Run,
    StreamEvent,
    ToolCall,
    economics,
    latency,
    outcome,
    report,
    trajectory,
)


def tok(t, text="x"):
    return StreamEvent(t, "token", text)


# --- latency ------------------------------------------------------------------------------


def test_percentile_matches_numpy_linear_interpolation():
    v = [10, 20, 30, 40]
    assert latency.percentile(v, 50) == 25
    assert latency.percentile(v, 95) == pytest.approx(38.5)
    assert latency.percentile(v, 0) == 10 and latency.percentile(v, 100) == 40
    assert latency.percentile([], 50) is None
    with pytest.raises(ValueError):
        latency.percentile(v, 101)


def test_ttft_ignores_status_events_and_filler_tokens():
    events = [StreamEvent(50, "status", "searching"), tok(120, "  "), tok(900, "The"), tok(950, " answer")]
    t = latency.ttft(events)
    assert t == {"first_event_ms": 50, "first_content_ms": 900, "filler_gap_ms": 850}


def test_ttft_with_custom_filler_detector():
    events = [tok(100, "Let me check that for you."), tok(700, "Oman requires")]
    t = latency.ttft(events, is_filler=lambda s: s.startswith("Let me"))
    assert t["first_content_ms"] == 700 and t["filler_gap_ms"] == 600


def test_ttft_without_content():
    assert latency.ttft([StreamEvent(10, "status")])["first_content_ms"] is None
    assert latency.ttft([]) == {"first_event_ms": None, "first_content_ms": None, "filler_gap_ms": None}


def test_itl_gaps_jitter_and_stalls():
    events = [tok(0), tok(20), tok(40), tok(640), StreamEvent(645, "status")]
    i = latency.itl(events, stall_ms=500)
    assert i["n"] == 3 and i["mean_ms"] == pytest.approx(640 / 3)
    assert i["p50_ms"] == 20 and i["max_ms"] == 600 and i["stalls"] == 1
    assert i["jitter_ms"] > 0
    assert latency.itl([tok(1)])["n"] == 0


def test_e2e_percentiles_are_per_workflow():
    samples = [("ask", 100.0)] * 99 + [("ask", 5000.0)] + [("case", 2000.0), ("case", 4000.0)]
    d = latency.e2e_by_workflow(samples)
    assert d["ask"]["n"] == 100 and d["ask"]["p50_ms"] == 100 and d["ask"]["p99_ms"] == pytest.approx(149.0)
    assert d["case"]["p50_ms"] == 3000


# --- outcome --------------------------------------------------------------------------------


def test_end_state_pass_checks_state_not_prose():
    goal = {"status": "signed", "outcome": "hold", "record": {"approved_by": "a@x.com"}}
    assert outcome.end_state_pass(goal, {**goal, "extra": 1})
    assert not outcome.end_state_pass(goal, {**goal, "outcome": "accept"})
    assert not outcome.end_state_pass(goal, {"status": "signed", "outcome": "hold", "record": {}})
    assert not outcome.end_state_pass(goal, {"status": "signed"})
    assert outcome.rate([True, False, None, True]) == pytest.approx(2 / 3)
    assert outcome.rate([None]) is None


def test_groundedness_requires_a_supplied_source_per_claim():
    claims = [("a", ["AE-PROFILE:fines"]), ("b", []), ("c", ["AE-PROFILE:fines", "MADE-UP:x"])]
    g = outcome.groundedness(claims, ["AE-PROFILE:fines", "RULE:R1"])
    assert g["claims"] == 3 and g["grounded"] == 1 and g["rate"] == pytest.approx(1 / 3)
    assert g["unsupported"] == ["b", "c"]
    assert outcome.groundedness([], [])["rate"] is None


def test_unsupported_success_claims():
    pairs = [(True, True), (True, False), (True, None), (False, False), (None, True)]
    u = outcome.unsupported_success_rate(pairs)
    assert u == {"claimed": 2, "false_claims": 1, "rate": 0.5}


# --- trajectory -------------------------------------------------------------------------------

SEARCH = ExpectedCall(
    "search", {"required": ["query"], "properties": {"query": {"type": "string"}, "k": {"type": "integer"}}}
)
RULES = ExpectedCall("rules", {"required": ["product"]})


def test_args_valid_subset_of_json_schema():
    assert trajectory.args_valid({"query": "x", "k": 5}, SEARCH.schema)
    assert not trajectory.args_valid({"k": 5}, SEARCH.schema)
    assert not trajectory.args_valid({"query": "x", "k": "5"}, SEARCH.schema)
    assert not trajectory.args_valid({"query": "x", "k": True}, SEARCH.schema)  # bool is not an integer here
    strict = {"properties": {"a": {"type": "string"}}, "additionalProperties": False}
    assert not trajectory.args_valid({"a": "x", "b": 1}, strict)


def test_tool_call_correctness_tool_args_and_order():
    calls = [
        ToolCall("rules", {"product": "dairy"}),
        ToolCall("weather", {}),
        ToolCall("search", {"query": 3}),
    ]
    c = trajectory.tool_call_correctness(calls, [SEARCH, RULES])
    assert c["right_tool_precision"] == pytest.approx(2 / 3)
    assert c["right_tool_recall"] == 1.0
    assert c["valid_args_rate"] == 0.5  # search got an int query
    assert c["order_score"] == 0.5  # expected search then rules; rules came first
    assert c["exact_sequence"] is False
    ok = trajectory.tool_call_correctness(
        [ToolCall("search", {"query": "q"}), ToolCall("rules", {"product": "p"})], [SEARCH, RULES]
    )
    assert ok["order_score"] == 1.0 and ok["exact_sequence"] and ok["valid_args_rate"] == 1.0


def test_reliability_loops_errors_retries_and_recovery():
    calls = [
        ToolCall("search", {"q": "a"}),
        ToolCall("search", {"q": "a"}),
        ToolCall("search", {"q": "a"}),
        ToolCall("rules", {}, ok=False, error="schema"),
        ToolCall("rules", {"p": 1}),
        ToolCall("fetch", {}, ok=False, error="timeout"),
    ]
    r = trajectory.reliability(calls)
    assert r["calls"] == 6 and r["loops"] == 1
    assert r["redundant_rate"] == pytest.approx(2 / 6)
    assert r["error_rate"] == pytest.approx(2 / 6)
    assert r["schema_error_rate"] == pytest.approx(1 / 6) and r["timeout_rate"] == pytest.approx(1 / 6)
    assert r["retries"] == 1 and r["recovery_rate"] == 0.5
    assert trajectory.reliability([])["error_rate"] is None


def test_reliability_across_runs_counts_repeats_inside_each_run_only():
    same_call = [ToolCall("search", {"q": "a"})]
    across = trajectory.reliability_across([same_call, same_call, same_call])  # k trials, one call each
    assert across["calls"] == 3 and across["redundant_rate"] == 0 and across["loops"] == 0
    looping = [ToolCall("search", {"q": "a"})] * 3
    assert trajectory.reliability_across([looping, same_call])["loops"] == 1


def test_context_utilization_levels():
    assert trajectory.context_utilization(50, 100)["level"] == "ok"
    assert trajectory.context_utilization(85, 100)["level"] == "warn"
    assert trajectory.context_utilization(96, 100)["level"] == "critical"
    with pytest.raises(ValueError):
        trajectory.context_utilization(1, 0)


def test_pass_at_k_vs_pass_hat_k():
    # 10 trials, 7 successes: it can usually succeed, but rarely three times in a row
    assert trajectory.pass_at_k(10, 7, 1) == pytest.approx(0.7)
    assert trajectory.pass_at_k(10, 7, 3) == pytest.approx(1 - 1 / 120)
    assert trajectory.pass_hat_k(10, 7, 3) == pytest.approx(35 / 120)
    assert trajectory.pass_at_k(5, 5, 5) == 1.0 and trajectory.pass_hat_k(5, 4, 5) == 0.0
    assert trajectory.pass_at_k(3, 0, 2) == 0.0
    with pytest.raises(ValueError):
        trajectory.pass_at_k(3, 4, 1)


# --- economics and user signals --------------------------------------------------------------


def test_cost_per_success_counts_failures_and_overhead():
    assert economics.cost_per_success([0.01, 0.02, 0.03], successes=2, overhead=0.04) == pytest.approx(0.05)
    assert economics.cost_per_success([0.01], successes=0) is None


def test_distribution_and_drift():
    d = economics.distribution([1, 2, 3, 4])
    assert d["mean"] == 2.5 and d["p50"] == 2.5
    assert economics.drift(125, 100) == 0.25 and economics.drift(1, 0) is None


def test_rephrase_rate_in_english_and_arabic():
    sessions = [
        ["import documents for oman dairy", "which documents for importing dairy into oman", "thanks"],
        ["ما هي غرامة بيع غذاء فاسد", "غرامة بيع غذاء فاسد في الإمارات"],
    ]
    assert economics.rephrase_rate(sessions, threshold=0.4) == pytest.approx(2 / 3)
    assert economics.rephrase_rate([["one"]]) is None


def test_abandonment_escalation_and_n_day_return():
    assert economics.abandonment_rate([{"succeeded": True}, {"succeeded": False}, {}]) == pytest.approx(2 / 3)
    assert economics.escalation_rate([True, False, False, False]) == 0.25
    activity = {
        "a": [date(2026, 12, 1), date(2026, 12, 3)],
        "b": [date(2026, 12, 1), date(2026, 12, 20)],
        "c": [date(2026, 12, 2)],
    }
    assert economics.n_day_return(activity, 7) == pytest.approx(1 / 3)
    assert economics.n_day_return({}, 7) is None


# --- report -----------------------------------------------------------------------------------


def test_summarize_and_markdown_cover_every_group():
    runs = [
        Run(
            "q1",
            "ask",
            800,
            success=True,
            claimed_success=True,
            events=[StreamEvent(10, "status"), tok(300), tok(320)],
            tokens=900,
            cost_usd=0.002,
            steps=4,
            claims_total=3,
            claims_supported=3,
            context_tokens=900,
            context_limit=1000,
        ),
        Run(
            "q1",
            "ask",
            900,
            success=True,
            claimed_success=True,
            events=[tok(400), tok(450)],
            tokens=1000,
            cost_usd=0.002,
            steps=4,
        ),
        Run(
            "q1",
            "ask",
            3000,
            success=False,
            claimed_success=True,
            events=[tok(2000)],
            tokens=1500,
            cost_usd=0.004,
            steps=9,
            tool_calls=[ToolCall("search", {}, ok=False, error="timeout"), ToolCall("search", {"q": 1})],
            escalated=True,
        ),
        Run("c1", "case", 5000, success=True, claimed_success=True, overhead_cost_usd=0.002, steps=12),
    ]
    s = report.summarize(runs, k=3)
    assert s["runs"] == 4 and s["tasks"] == 2
    assert s["outcome"]["end_state_pass_rate"] == 0.75
    assert s["outcome"]["unsupported_success"]["rate"] == 0.25
    assert s["outcome"]["groundedness"] == 1.0
    assert s["trajectory"]["tasks_with_k_trials"] == 1
    assert s["trajectory"]["pass_at_k"] == 1.0 and s["trajectory"]["pass_hat_k"] == 0.0
    assert s["trajectory"]["context_warnings"] == 1
    assert s["trajectory"]["reliability"]["recovery_rate"] == 1.0
    assert s["economics"]["cost_per_success_usd"] == pytest.approx(0.010 / 3)
    unmeasured = report.summarize([Run("t", "w", 1, success=True)])
    assert unmeasured["economics"]["cost_per_success_usd"] is None  # n/a, not free
    assert s["latency"]["e2e_by_workflow"]["case"]["n"] == 1
    md = report.to_markdown(s)
    for heading in (
        "Streaming and latency",
        "Outcome and grounding",
        "Trajectory and reliability",
        "Economics",
        "| case |",
    ):
        assert heading in md
