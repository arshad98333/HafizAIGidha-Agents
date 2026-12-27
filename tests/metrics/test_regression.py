"""Paired per-item regression checks: averages can hide items that got worse."""

from agent_metrics import Run
from agent_metrics.regression import (
    first_rank,
    newly_failing,
    newly_passing,
    paired_diff,
    rank_changes,
    task_outcomes,
    to_markdown,
)

# The counterexample: a typo fix puts the right source first for the typo question and pushes
# it to second place for the clean one. Hit@1 and MRR stay exactly the same.
BEFORE_RANK = {"typo": 2, "clean": 1}
AFTER_RANK = {"typo": 1, "clean": 2}


def mrr(ranks: dict[str, int | None]) -> dict[str, float]:
    return {k: (1 / r if r else 0.0) for k, r in ranks.items()}


def hit1(ranks: dict[str, int | None]) -> float:
    return sum(r == 1 for r in ranks.values()) / len(ranks)


def test_averages_hide_the_swap():
    assert hit1(BEFORE_RANK) == hit1(AFTER_RANK) == 0.5
    before, after = mrr(BEFORE_RANK), mrr(AFTER_RANK)
    assert sum(before.values()) == sum(after.values())


def test_rank_changes_names_the_lost_first_hit():
    ch = rank_changes(BEFORE_RANK, AFTER_RANK)
    assert ch.lost_first_hit == ["clean"]
    assert ch.gained_first_hit == ["typo"]
    assert ch.moved_down == ["clean"] and ch.moved_up == ["typo"]
    assert ch.counts()["unchanged"] == 0


def test_paired_diff_flags_regression_masked_by_flat_mean():
    d = paired_diff(mrr(BEFORE_RANK), mrr(AFTER_RANK), "mrr")
    assert [c.id for c in d.regressed] == ["clean"]
    assert [c.id for c in d.improved] == ["typo"]
    assert d.mean_before == d.mean_after
    assert d.masked is True
    assert "Warning" in to_markdown(d)
    assert d.as_dict()["masked_by_mean"] is True


def test_paired_diff_not_masked_when_mean_drops():
    d = paired_diff({"a": 1.0, "b": 1.0}, {"a": 0.5, "b": 1.0})
    assert d.masked is False and len(d.regressed) == 1


def test_items_in_only_one_run_are_listed_not_counted():
    d = paired_diff({"a": 1.0, "gone": 1.0}, {"a": 1.0, "new": 0.0})
    assert d.only_before == ["gone"] and d.only_after == ["new"]
    assert d.n == 1 and not d.regressed


def test_regressions_sorted_worst_first():
    d = paired_diff({"a": 1.0, "b": 1.0, "c": 1.0}, {"a": 0.9, "b": 0.1, "c": 0.5})
    assert [c.id for c in d.regressed] == ["b", "c", "a"]


def test_rank_dropped_out_and_came_in():
    ch = rank_changes({"x": 1, "y": None, "z": 3}, {"x": None, "y": 4, "z": 3})
    assert ch.lost_first_hit == ["x"] and ch.dropped_out == ["x"]
    assert ch.came_in == ["y"]
    assert ch.unchanged == 1
    assert ch.as_dict()["lost_first_hit"] == {"n": 1, "ids": ["x"]}


def test_first_rank_from_reciprocal_rank():
    assert first_rank(1.0) == 1
    assert first_rank(0.5) == 2
    assert first_rank(1 / 3) == 3
    assert first_rank(0.0) is None


def test_newly_failing_and_passing():
    before = {"a": True, "b": False, "c": True}
    after = {"a": False, "b": True, "c": True, "d": False}
    assert newly_failing(before, after) == ["a"]
    assert newly_passing(before, after) == ["b"]


def test_task_outcomes_need_every_trial():
    def run(task: str, ok: bool | None) -> Run:
        return Run(task_id=task, workflow="ask", e2e_ms=1.0, success=ok)

    runs = [run("t1", True), run("t1", False), run("t2", True), run("t2", True), run("t3", None)]
    assert task_outcomes(runs) == {"t1": False, "t2": True}
