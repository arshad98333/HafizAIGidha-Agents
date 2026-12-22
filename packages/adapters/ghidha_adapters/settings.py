"""Settings from environment (populated by azd from Bicep outputs). No secrets: every Azure
call uses Microsoft Entra ID: managed identity in Azure, Azure CLI locally (identity.py)."""

from __future__ import annotations

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GHIDHA_", env_file=".env", extra="ignore")

    env: Literal["local", "dev", "staging", "prod"] = "local"
    use_fakes: bool = True  # local default: no Azure calls

    # Models: always through the APIM AI gateway (retries + region failover live there).
    apim_gateway_url: str = ""  # e.g. https://apim-ghidha-dev.azure-api.net/openai-gw
    openai_api_version: str = "2025-04-01-preview"
    fast_deployment: str = "fast"
    strong_deployment: str = "strong"
    alternate_deployment: str = ""  # Foundry catalog model behind the same gateway
    alternate_enabled: bool = False
    embedding_deployment: str = "embedding"
    embedding_dimensions: int = 3072
    model_timeout_s: float = 30.0

    # Retrieval
    search_endpoint: str = ""
    search_index: str = "legal-corpus"  # alias; moves only after the retrieval eval passes
    search_api_version: str = "2025-08-01-preview"
    semantic_ranker: bool = True

    # Safety
    content_safety_endpoint: str = ""  # AI Services endpoint for Prompt Shields

    # Identity (Entra ID). auth_disabled is refused outside local/dev.
    auth_disabled: bool = False
    entra_tenant_id: str = ""
    entra_api_audience: str = ""  # api://<app-id>

    # Web UI sign-in with Microsoft Entra ID (External ID can add Google as a sign-in option).
    # Entra proves who the user is; roles come from the role store (admins manage them in the
    # UI). Emails in admin_emails are always Admin.
    entra_spa_client_id: str = ""  # app registration of the web UI (SPA); empty = sign-in off
    # single tenant, v2.0: https://login.microsoftonline.com/<tenant-id>/v2.0 (workforce) or
    # https://<subdomain>.ciamlogin.com/<tenant-id>/v2.0 (External ID, Google federation)
    entra_authority: str = ""
    # Roles a self-registered account gets on its first sign-in ("" = wait for an admin).
    signup_default_roles: str = ""
    # Per-account token allowances (quotas.py); admins override them per account.
    token_limit_daily: int = 250_000
    token_limit_monthly: int = 5_000_000
    admin_emails: str = ""  # comma-separated, e.g. "arshad@arshadify.online"
    session_secret: str = ""  # optional override; otherwise generated once and kept in Blob Storage
    session_ttl_minutes: int = 480
    default_tenant_id: str = "default"  # tenant of web-UI users until multi-tenant sign-up
    web_dist_dir: str = "apps/web/dist"  # built UI; served at /app when present

    # Observability
    applicationinsights_connection_string: str = ""

    # Resilience and cost
    temperature_supported: bool = False  # GPT-5 family: leave False
    first_token_timeout_s: float = 6.0
    model_total_timeout_s: float = 30.0
    breaker_failures: int = 3
    breaker_cooldown_s: float = 30.0
    search_timeout_s: float = 3.0  # then the local index serves (fallback retriever)
    redis_host: str = ""  # Azure Managed Redis host; empty = in-process cache
    redis_port: int = 10000
    redis_principal_id: str = ""  # object ID of the API identity (Entra username for Redis)
    postgres_host: str = ""  # Entra-only PostgreSQL: durable Case-graph checkpoints (checkpoint.py)
    postgres_user: str = ""  # the API managed identity's name (its Entra admin principal)
    postgres_database: str = "ghidha"
    postgres_pool_max: int = 10
    postgres_open_timeout_s: float = 30.0
    storage_account_url: str = ""  # https://<account>.blob.core.windows.net; empty = in-memory
    exact_cache_enabled: bool = True
    semantic_cache_enabled: bool = False  # off for advice (see cache.py)
    output_screen_enabled: bool = True
    rate_limit_per_minute: int = 30  # per user, accepted requests only
    rate_limit_burst: int = 10

    # Agents
    research_agent_enabled: bool = True  # bounded tool-using agent in the case graph
    long_term_memory_enabled: bool = True

    # Behaviour
    thresholds_signed_off: bool = False
    judge_threshold: float = 0.9
    corpus_dir: str = "corpus"
    rule_pack_dir: str = "data/sources/guardrails"


def get_settings() -> Settings:
    s = Settings()
    if s.auth_disabled and s.env in ("staging", "prod"):
        raise RuntimeError("GHIDHA_AUTH_DISABLED is not allowed in staging or prod")
    return s
