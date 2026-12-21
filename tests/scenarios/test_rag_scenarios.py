"""RAG optimisation layer: hybrid search, filters, rerank, dedup, MMR, parent expansion,
compression, fallback retriever. (PDF: RAG Retrieval Optimization Layer, Chunking,
Top-20 RAG bottlenecks, 15 techniques.)"""

import asyncio

import pytest
from ghidha_ports.fakes import FailingRetriever
from ghidha_ports.models import Chunk, Passage, RetrievalFilter
from ghidha_ports.ports import RetrievalUnavailable
from ghidha_rag.context import compress, dedup, fit_budget, mmr
from ghidha_rag.embeddings_local import HashingEmbedder, cosine, embed_one
from ghidha_rag.rerank import LexicalReranker
from ghidha_rag.retrieval import FallbackRetriever, LocalRetriever, RetrievalPipeline

from tests.conftest import ROOT, run_graph


def test_local_embedder_is_deterministic_and_normalised():
    a, b = embed_one("chilled yogurt import"), embed_one("chilled yogurt import")
    assert a == b and abs(cosine(a, a) - 1) < 1e-9
    assert cosine(embed_one("استيراد الألبان"), embed_one("الاستيراد للألبان")) > cosine(
        embed_one("استيراد الألبان"), embed_one("penalties for fraud")
    )


async def test_hashing_embedder_port():
    vecs = await HashingEmbedder().embed(["a", "b"])
    assert len(vecs) == 2 and len(vecs[0]) == 512


@pytest.mark.parametrize("mode", ["bm25", "vector", "hybrid"])
async def test_every_search_mode_returns_filtered_results(mode):
    r = LocalRetriever.from_corpus_dir(ROOT / "corpus", mode=mode)
    hits = await r.search(["halal certificate poultry"], jurisdictions=["KW"])
    assert hits and {h.jurisdiction for h in hits} == {"KW"}


def _chunk(key, text, juris="AE", visibility=None, topics=None, eff="2026-07-28"):
    return Chunk(
        id=key.replace(":", "_"),
        citation_key=key,
        parent_key=key.split("#")[0],
        jurisdiction=juris,
        instrument="x",
        section="s",
        title=key,
        text=text,
        match_text=text.lower(),
        language="en",
        topics=topics or [],
        effective_date=eff,
        source_file="t",
        corpus_version="t",
        visibility=visibility or ["public"],
    )


async def test_permission_aware_retrieval_hides_other_tenants_documents():
    chunks = [
        _chunk("AE-PROFILE:public", "import clearance documents"),
        _chunk("AE-PROFILE:private", "import clearance documents for acme", visibility=["acme"]),
    ]
    r = LocalRetriever(chunks)
    other = await r.search(["import clearance"], jurisdictions=[], flt=RetrievalFilter(tenant_id="globex"))
    mine = await r.search(["import clearance"], jurisdictions=[], flt=RetrievalFilter(tenant_id="acme"))
    anon = await r.search(["import clearance"], jurisdictions=[])
    assert {h.citation_key for h in other} == {"AE-PROFILE:public"} == {h.citation_key for h in anon}
    assert {h.citation_key for h in mine} == {"AE-PROFILE:public", "AE-PROFILE:private"}


async def test_topic_and_date_in_force_filters():
    chunks = [
        _chunk("AE-PROFILE:old", "labelling rules", topics=["labelling"], eff="2020-01-01"),
        _chunk("AE-PROFILE:new", "labelling rules amended", topics=["labelling"], eff="2027-06-01"),
        _chunk("AE-PROFILE:other", "labelling penalties", topics=["penalties"]),
    ]
    r = LocalRetriever(chunks)
    hits = await r.search(
        ["labelling"], jurisdictions=[], flt=RetrievalFilter(topics=["labelling"], as_of="2026-12-21")
    )
    assert [h.citation_key for h in hits] == ["AE-PROFILE:old"]


def test_dedup_drops_the_same_gso_list_repeated_per_country(retriever):
    ae = Passage(
        citation_key="AE-PROFILE:x",
        jurisdiction="AE",
        title="UAE · x",
        text="UAE\n" + "GSO 9 labelling " * 40,
    )
    sa = Passage(
        citation_key="SA-PROFILE:x",
        jurisdiction="SA",
        title="KSA · x",
        text="KSA\n" + "GSO 9 labelling " * 40,
    )
    other = Passage(
        citation_key="SA-PROFILE:y", jurisdiction="SA", title="y", text="t\nhalal slaughter certificate rules"
    )
    assert [p.citation_key for p in dedup([ae, sa, other])] == ["AE-PROFILE:x", "SA-PROFILE:y"]


def test_mmr_prefers_diverse_passages():
    same = [
        Passage(
            citation_key=f"K{i}",
            jurisdiction="AE",
            title="import clearance",
            text="import clearance documents certificate " * 20,
        )
        for i in range(3)
    ]
    diff = Passage(
        citation_key="D", jurisdiction="AE", title="halal", text="halal slaughter certificate meat " * 20
    )
    picked = mmr("import clearance halal", [*same, diff], k=2, lam=0.5)
    assert "D" in [p.citation_key for p in picked]


def test_compression_keeps_query_lines_and_marks_passage():
    text = (
        "Title\n"
        + "\n".join(f"line {i} about nothing" for i in range(200))
        + "\nshelf life on arrival is 50%\n"
    )
    p = compress(
        Passage(citation_key="A", jurisdiction="BH", title="t", text=text), "shelf life arrival", 400
    )
    assert (
        p.compressed
        and len(p.text) <= 400
        and "shelf life on arrival" in p.text
        and p.text.startswith("Title")
    )


def test_fit_budget_respects_token_budget():
    ps = [Passage(citation_key=f"K{i}", jurisdiction="AE", title="t", text="word " * 3000) for i in range(6)]
    out = fit_budget(ps, "word", top_k=6, token_budget=2000)
    assert sum(len(p.text) // 4 for p in out) <= 2000 + len(out)


async def test_parent_expansion_cites_the_section_and_lists_children(retriever):
    pipe = RetrievalPipeline(retriever, LexicalReranker(), top_k=6)
    res = await pipe.run(
        ["documents needed to import food into Bahrain"],
        question="documents needed to import food into Bahrain",
        jurisdictions=["BH"],
    )
    merged = [p for p in res.passages if p.covers]
    assert merged, "a small multi-part section should be expanded to its parent"
    assert all(p.citation_key == p.parent_key or ":" in p.citation_key for p in merged)
    assert res.diagnostics()["timings_ms"].keys() >= {"search", "rerank", "context"}


async def test_pipeline_output_stays_within_token_budget(retriever):
    pipe = RetrievalPipeline(retriever, LexicalReranker(), top_k=8, token_budget=1500)
    res = await pipe.run(["import"], question="import requirements", jurisdictions=["OM"])
    assert sum(len(p.text) // 4 + 1 for p in res.passages) <= 1500


async def test_fallback_retriever_uses_local_index_when_primary_fails(retriever):
    fb = FallbackRetriever(FailingRetriever(), retriever, timeout_s=1)
    fb.corpus_version = retriever.corpus_version
    hits = await fb.search(["halal"], jurisdictions=["QA"])
    assert hits and fb.last_used == "secondary"


async def test_fallback_retriever_times_out_slow_primary(retriever):
    class Slow:
        corpus_version = "x"

        async def search(self, *a, **k):
            await asyncio.sleep(5)

    fb = FallbackRetriever(Slow(), retriever, timeout_s=0.05)
    assert await fb.search(["halal"], jurisdictions=["QA"]) and fb.last_used == "secondary"


async def test_both_retrievers_down_raises_retrieval_unavailable():
    fb = FallbackRetriever(FailingRetriever(), FailingRetriever(), timeout_s=0.1)
    with pytest.raises(RetrievalUnavailable):
        await fb.search(["x"], jurisdictions=[])


async def test_ask_with_retrieval_down_never_crashes_and_generates_nothing(make_graph):
    pipe = RetrievalPipeline(
        FallbackRetriever(FailingRetriever(), FailingRetriever(), 0.1), LexicalReranker()
    )
    graph, deps = make_graph(pipeline=pipe)
    final, _ = await run_graph(graph, "What are the halal requirements in Qatar?")
    assert final["outcome"] == "no_sources" and final["answer"] == ""
    assert "temporarily unavailable" in final["notices"][0]
    assert deps.models["fast"].calls == [] and deps.models["strong"].calls == []


async def test_ask_survives_primary_search_outage_via_local_fallback(make_graph, retriever):
    fb = FallbackRetriever(FailingRetriever(), retriever, 0.1)
    graph, _ = make_graph(pipeline=RetrievalPipeline(fb, LexicalReranker()))
    final, _ = await run_graph(graph, "What are the halal requirements in Qatar?")
    assert final["outcome"] == "answered" and final["retrieval"]["served_by"] == "secondary"


def test_ablation_hybrid_beats_single_mode_on_seed_set():
    from evals.runners.retrieval_eval import run

    ds = ROOT / "evals/datasets/retrieval_seed.jsonl"
    res = {
        c: asyncio.run(run(ds, "local", c))["summary"]["overall"]["mrr"] for c in ("bm25", "vector", "hybrid")
    }
    assert res["hybrid"] >= max(res["bm25"], res["vector"])
