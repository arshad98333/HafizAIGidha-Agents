"""The eval gates compare runs item by item, so a flat average cannot hide a lost question."""

import json
import subprocess
import sys
from pathlib import Path

from evals.loop.compare import compare_items
from evals.runners.agent_metrics_eval import task_regressions

ROOT = Path(__file__).resolve().parents[2]


def retrieval_item(qid: str, rank: int | None, recall: float = 1.0) -> dict:
    return {
        "id": qid,
        "language": "en",
        "first_rank": rank,
        "recall@10": recall,
        "mrr": 1 / rank if rank else 0.0,
    }


def test_retrieval_swap_with_flat_average_is_an_item_regression():
    base = [retrieval_item("typo", 2), retrieval_item("clean", 1)]
    cur = [retrieval_item("typo", 1), retrieval_item("clean", 2)]
    rows, regressions = compare_items("retrieval", base, cur)
    assert regressions == ["clean: lost its first-ranked hit"]
    assert any("1 gained, 1 lost" in r for r in rows)


def test_retrieval_recall_drop_and_drop_out_are_regressions():
    base = [retrieval_item("a", 3), retrieval_item("b", 2)]
    cur = [retrieval_item("a", None, 0.0), retrieval_item("b", 2, 0.5)]
    _, regressions = compare_items("retrieval", base, cur)
    assert "a: first relevant source dropped out" in regressions
    assert any(r.startswith("b: recall@10") for r in regressions)


def test_unchanged_items_pass():
    items = [retrieval_item("a", 1), retrieval_item("b", 4)]
    _, regressions = compare_items("retrieval", items, items)
    assert regressions == []


def test_golden_gates_the_clean_form_and_reports_typo_variants_beside_it():
    base = [{"id": "q1", "first_rank": 1, "all@10": True, "context_recall": True, "variants": {"typos": 3}}]
    cur = [{"id": "q1", "first_rank": 2, "all@10": True, "context_recall": True, "variants": {"typos": 1}}]
    rows, regressions = compare_items("golden", base, cur)
    assert regressions == ["q1: lost its first-ranked hit"]
    table = "\n".join(rows)
    assert "rank 1, typos rank 3" in table and "rank 2, typos rank 1" in table
    assert "typos variant (reported, not gated): first-ranked hit 1 gained, 0 lost" in table


def test_golden_typo_only_change_is_reported_not_gated():
    base = [{"id": "q1", "first_rank": 1, "all@10": True, "context_recall": True, "variants": {"typos": 1}}]
    cur = [{"id": "q1", "first_rank": 1, "all@10": True, "context_recall": True, "variants": {"typos": 4}}]
    rows, regressions = compare_items("golden", base, cur)
    assert regressions == []
    assert "0 gained, 1 lost" in "\n".join(rows)


def test_answers_newly_ungrounded_question_is_a_regression():
    base = [{"id": "a1", "grounding_hit": True, "relevant_in_context": True, "citation_precision": 1.0}]
    cur = [{"id": "a1", "grounding_hit": False, "relevant_in_context": True, "citation_precision": 1.0}]
    _, regressions = compare_items("answers", base, cur)
    assert regressions == ["a1: grounding_hit newly failing"]


def test_agent_task_that_starts_failing_is_named():
    prev = {"ask": {"q1": True, "q2": False}, "case": {"c1": True}}
    cur = {"ask": {"q1": False, "q2": True}, "case": {"c1": True}, "research_agent": {"r1": True}}
    r = task_regressions(prev, cur)
    assert r["ask"]["newly_failing"] == ["q1"] and r["ask"]["newly_passing"] == ["q2"]
    assert r["case"] == {"shared": 1, "newly_failing": [], "newly_passing": []}
    assert r["research_agent"]["shared"] == 0


def test_compare_cli_fails_on_item_regression_even_when_averages_are_flat(tmp_path):
    summary = {"overall": {"recall@3": 1.0, "recall@10": 1.0, "mrr": 0.75, "ndcg@10": 0.8, "n": 2}}
    base = {"summary": summary, "items": [retrieval_item("typo", 2), retrieval_item("clean", 1)]}
    cur = {"summary": summary, "items": [retrieval_item("typo", 1), retrieval_item("clean", 2)]}
    (tmp_path / "b.json").write_text(json.dumps(base))
    (tmp_path / "c.json").write_text(json.dumps(cur))
    cmd = [sys.executable, "-m", "evals.loop.compare", "--kind", "retrieval"]
    cmd += ["--baseline", str(tmp_path / "b.json"), "--current", str(tmp_path / "c.json")]
    res = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    assert res.returncode == 1
    assert "1 item regression(s)" in res.stdout and "clean" in res.stdout
    allowed = subprocess.run([*cmd, "--max-item-regressions", "1"], capture_output=True, text=True, cwd=ROOT)
    assert allowed.returncode == 0


def test_committed_baselines_carry_per_item_records():
    for kind in ("retrieval", "answers", "golden"):
        data = json.loads((ROOT / f"evals/baselines/{kind}.json").read_text(encoding="utf-8"))
        assert data.get("items"), f"{kind} baseline has only averages"
        assert all("id" in x for x in data["items"])
