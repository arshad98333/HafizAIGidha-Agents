"""Wire ports to adapters from settings. The only place that knows which Azure service
backs which port. With `use_fakes` everything runs offline with the same graph code."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ghidha_agents.ask_graph import AskDeps
from ghidha_agents.cache import InMemoryCache, SemanticCache
from ghidha_agents.case_graph import CaseDeps
from ghidha_agents.fallback import Timeouts
from ghidha_agents.guardrails import GuardrailPipeline
from ghidha_agents.harness import AgentHarness
from ghidha_agents.long_term_memory import LongTermMemory
from ghidha_agents.memory import SessionMemory
from ghidha_agents.resilience import Breakers
from ghidha_agents.tools import ToolRegistry
from ghidha_domain.rule_pack import load_rule_pack
from ghidha_ports.fakes import FakeChatModel, FakeOutputScreen, FakePromptShield
from ghidha_ports.ports import Cache, ChatModel, OutputScreen, PromptShield, Retriever
from ghidha_rag.rerank import LexicalReranker, PassThroughReranker
from ghidha_rag.retrieval import FallbackRetriever, LocalRetriever, RetrievalPipeline

from .blob_store import BlobObjectStore, InMemoryObjectStore, ObjectStore
from .settings import Settings, get_settings


def _corpus_version(settings: Settings) -> str:
    latest = Path(settings.corpus_dir) / "LATEST"
    return latest.read_text().strip() if latest.exists() else "unknown"


def build_retriever(settings: Settings | None = None) -> Retriever:
    """Azure AI Search with the shipped local index as fallback; local only when offline."""
    settings = settings or get_settings()
    local = LocalRetriever.from_corpus_dir(Path(settings.corpus_dir))
    if settings.use_fakes or not settings.search_endpoint:
        return local
    from .azure_openai import AzureEmbedder, make_client
    from .azure_search import AzureSearchRetriever

    client = make_client(settings.apim_gateway_url, settings.openai_api_version, settings.model_timeout_s)
    azure = AzureSearchRetriever(
        settings.search_endpoint,
        settings.search_index,
        settings.search_api_version,
        AzureEmbedder(client, settings.embedding_deployment, settings.embedding_dimensions),
        corpus_version=_corpus_version(settings),
        semantic=settings.semantic_ranker,
    )
    return FallbackRetriever(azure, local, timeout_s=settings.search_timeout_s)


def build_pipeline(settings: Settings) -> RetrievalPipeline:
    retriever = build_retriever(settings)
    azure = isinstance(retriever, FallbackRetriever)
    # The semantic ranker reranks inside AI Search; offline we use the lexical reranker.
    reranker = PassThroughReranker() if azure else LexicalReranker()
    return RetrievalPipeline(retriever, reranker)


def build_models(settings: Settings) -> dict[str, ChatModel]:
    if settings.use_fakes:
        return {"fast": FakeChatModel("fast"), "strong": FakeChatModel("strong")}
    from .azure_openai import AzureChatModel, make_client

    client = make_client(settings.apim_gateway_url, settings.openai_api_version, settings.model_timeout_s)
    t = settings.temperature_supported
    models: dict[str, ChatModel] = {
        "fast": AzureChatModel(client, settings.fast_deployment, "fast", t),
        "strong": AzureChatModel(client, settings.strong_deployment, "strong", t),
    }
    if settings.alternate_enabled and settings.alternate_deployment:
        models["alternate"] = AzureChatModel(client, settings.alternate_deployment, "alternate", t)
    return models


def build_shield(settings: Settings) -> PromptShield:
    if settings.use_fakes or not settings.content_safety_endpoint:
        return FakePromptShield()
    from .content_safety import AzurePromptShield

    return AzurePromptShield(settings.content_safety_endpoint)


def build_output_screen(settings: Settings) -> OutputScreen | None:
    if not settings.output_screen_enabled:
        return None
    if settings.use_fakes or not settings.content_safety_endpoint:
        return FakeOutputScreen()
    from .content_safety import AzureOutputScreen

    return AzureOutputScreen(settings.content_safety_endpoint)


def build_cache(settings: Settings) -> Cache | None:
    if not settings.exact_cache_enabled:
        return None
    if settings.redis_host and not settings.use_fakes:
        from .redis_cache import RedisCache

        return RedisCache(redis_client(settings))
    return InMemoryCache()


def redis_client(settings: Settings) -> Any:
    """Azure Managed Redis with Entra ID (access keys are disabled on the server)."""
    import redis.asyncio as redis

    from .identity import EntraRedisCredentials

    return redis.Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        ssl=True,
        credential_provider=EntraRedisCredentials(settings.redis_principal_id),  # no access key
        health_check_interval=30,
        socket_timeout=2,
        retry_on_timeout=True,
    )


def build_usage_counter(settings: Settings) -> Any | None:
    """Shared token-usage counters (Redis) for per-account limits; None = keep them in memory."""
    if settings.redis_host and not settings.use_fakes:
        from .redis_usage import RedisUsageCounter

        return RedisUsageCounter(redis_client(settings))
    return None


def build_object_store(settings: Settings) -> ObjectStore:
    if settings.storage_account_url and not settings.use_fakes:
        return BlobObjectStore(settings.storage_account_url)
    return InMemoryObjectStore()


def build_ask_deps(settings: Settings | None = None) -> AskDeps:
    settings = settings or get_settings()
    shield = build_shield(settings)
    screen = build_output_screen(settings)
    return AskDeps(
        models=build_models(settings),
        pipeline=build_pipeline(settings),
        shield=shield,
        rule_pack=load_rule_pack(Path(settings.rule_pack_dir)),
        output_screen=screen,
        guardrails=GuardrailPipeline(shield, screen),
        cache=build_cache(settings),
        semantic_cache=SemanticCache() if settings.semantic_cache_enabled else None,
        memory=SessionMemory(),
        breakers=Breakers(settings.breaker_failures, settings.breaker_cooldown_s),
        timeouts=Timeouts(settings.first_token_timeout_s, settings.model_total_timeout_s),
        judge_threshold=settings.judge_threshold,
        allow_alternate=settings.alternate_enabled,
        thresholds_signed_off=settings.thresholds_signed_off,
    )


def build_case_deps(
    ask: AskDeps, settings: Settings | None = None, memory: LongTermMemory | None = None
) -> CaseDeps:
    settings = settings or get_settings()
    tools = ToolRegistry(ask.pipeline)
    guardrails = ask.guardrails or GuardrailPipeline(ask.shield, ask.output_screen)
    return CaseDeps(
        models=ask.models,
        tools=tools,
        breakers=ask.breakers,
        judge_threshold=ask.judge_threshold,
        harness=AgentHarness(ask.models, tools, guardrails, ask.breakers),
        research_agent=settings.research_agent_enabled,
        memory=memory if settings.long_term_memory_enabled else None,
    )
