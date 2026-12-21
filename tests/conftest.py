from __future__ import annotations

import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("GHIDHA_USE_FAKES", "true")
os.environ.setdefault("GHIDHA_AUTH_DISABLED", "true")
os.environ.setdefault("GHIDHA_CORPUS_DIR", str(ROOT / "corpus"))
os.environ.setdefault("GHIDHA_RULE_PACK_DIR", str(ROOT / "data/sources/guardrails"))

from ghidha_agents.ask_graph import AskDeps, build_ask_graph  # noqa: E402
from ghidha_domain.rule_pack import RulePack  # noqa: E402
from ghidha_ports.fakes import FakeChatModel, FakePromptShield  # noqa: E402
from ghidha_rag.rerank import LexicalReranker  # noqa: E402
from ghidha_rag.retrieval import LocalRetriever, RetrievalPipeline  # noqa: E402


@pytest.fixture(scope="session")
def retriever() -> LocalRetriever:
    return LocalRetriever.from_corpus_dir(ROOT / "corpus")


@pytest.fixture
def pipeline(retriever) -> RetrievalPipeline:
    return RetrievalPipeline(retriever, LexicalReranker())


@pytest.fixture
def make_graph(retriever):
    def _make(fast=None, strong=None, alternate=None, pipeline=None, rule_pack=None, **kw):
        models = {"fast": fast or FakeChatModel("fast"), "strong": strong or FakeChatModel("strong")}
        if alternate is not None:
            models["alternate"] = alternate
        deps = AskDeps(
            models=models,
            pipeline=pipeline or RetrievalPipeline(retriever, LexicalReranker()),
            shield=FakePromptShield(),
            rule_pack=rule_pack or RulePack(version="test", rules=[]),
            **kw,
        )
        return build_ask_graph(deps), deps

    return _make


async def run_graph(graph, question: str, **state):
    events: list[dict] = []
    final: dict = {}
    async for mode, chunk in graph.astream({"question": question, **state}, stream_mode=["custom", "values"]):
        if mode == "custom":
            events.append(chunk)
        else:
            final = chunk
    return final, events
