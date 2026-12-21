import pytest
from ghidha_ports.models import Passage
from ghidha_rag.retrieval import rrf, select_passages


def test_rrf_rewards_agreement():
    fused = dict(rrf([["a", "b", "c"], ["b", "a", "d"]]))
    assert fused["a"] == fused["b"] > fused["c"]


def test_select_passages_dedupes_and_respects_budget():
    big = "x" * 20000
    ps = [
        Passage(citation_key="A", jurisdiction="AE", title="t", text=big),
        Passage(citation_key="A", jurisdiction="AE", title="t", text="dup"),
        Passage(citation_key="B", jurisdiction="AE", title="t", text=big),
    ]
    out = select_passages(ps, token_budget=6000)
    assert [p.citation_key for p in out] == ["A"]


@pytest.mark.parametrize(
    "q,key",
    [
        ("What documents are needed to import chilled meat into the UAE?", "AE-PROFILE:import_clearance"),
        ("ما هي غرامة بيع غذاء فاسد في الإمارات؟", "AE-PROFILE:enforcement_and_penalties"),
        ("Bahrain shelf life on arrival كم النسبة؟", "BH-PROFILE:import_clearance.shelf_life_on_arrival"),
    ],
)
async def test_local_retriever_finds_expected_section(retriever, q, key):
    from ghidha_rag.glossary import detect_jurisdictions

    hits = await retriever.search([q], jurisdictions=detect_jurisdictions(q))
    assert key in [h.citation_key for h in hits[:5]]


async def test_jurisdiction_filter_is_applied(retriever):
    hits = await retriever.search(["import documents"], jurisdictions=["QA"])
    assert hits and all(h.jurisdiction == "QA" for h in hits)
