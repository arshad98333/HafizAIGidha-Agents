"""Golden-set evaluation: metric correctness and the comparison-retrieval fix."""

from ghidha_rag.chunking import covers

from evals.runners.golden_eval import (
    answer_parts,
    auroc,
    bootstrap_ci,
    f1,
    in_context,
    ir_metrics,
    norm,
    paired_bootstrap_p,
    rouge_l,
    split_of,
)


def test_ir_metrics_on_a_hand_computed_ranking():
    gold = ["AE|x", "SA|y"]
    ranked = [set(), {"AE|x"}, set(), {"SA|y"}] + [set()] * 6
    m = ir_metrics(ranked, gold)
    assert m["hit@1"] == 0 and m["hit@3"] == 1 and m["recall@3"] == 0.5 and m["all@5"] == 1
    assert m["mrr"] == 0.5 and abs(m["map@10"] - (1 / 2 + 2 / 4) / 2) < 1e-9
    assert 0 < m["ndcg@10"] < 1 and m["precision@5"] == 2 / 5


def test_squad_style_answer_metrics():
    assert norm("The Ministry, of Climate!") == "ministry of climate"
    assert f1("Ministry of Climate Change", "Ministry of Climate Change and Environment") > 0.7
    assert abs(rouge_l("w x y z", "w y z") - 6 / 7) < 1e-9 and f1("x", "y") == 0.0
    assert answer_parts("Kuwait: A\nBahrain: B") == ["A", "B"]
    assert in_context("GSO 9", "Code: GSO 9 Title: labelling") and not in_context("GSO 99", "Code: GSO 9")


def test_statistics_helpers():
    lo, hi = bootstrap_ci([0.0, 1.0] * 50)
    assert lo < 0.5 < hi
    assert paired_bootstrap_p([1.0] * 50, [0.0] * 50) < 0.01
    assert auroc([0.9, 0.8, 0.1], [1, 1, 0]) == 1.0


def test_provenance_cover_rules_and_split_is_deterministic():
    assert covers(["standards_framework.key_standards[5]"], "standards_framework.key_standards[5].title")
    assert not covers(["standards_framework.key_standards[5]"], "standards_framework.key_standards[50].title")
    assert covers(["competent_authorities.primary"], "competent_authorities")  # section split over chunks
    assert split_of("RAG-0001") == split_of("RAG-0001") and split_of("RAG-0001") in ("dev", "test")


async def test_comparison_questions_get_both_countries_in_context(pipeline):
    q = "Compare Kuwait and Bahrain food law provisions for 'standards framework -> key standards[9] -> title'."
    res = await pipeline.run([q], question=q, jurisdictions=["KW", "BH"])
    juris = [p.jurisdiction for p in res.passages]
    assert "KW" in juris and "BH" in juris
    assert juris[:2] in (["KW", "BH"], ["BH", "KW"])  # interleaved, not one country first
