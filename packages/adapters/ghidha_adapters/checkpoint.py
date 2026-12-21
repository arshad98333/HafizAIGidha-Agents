"""Durable LangGraph checkpointer for the Case graph (human-review state).

With `GHIDHA_POSTGRES_HOST` set, cases are checkpointed in Azure Database for PostgreSQL, so a
case paused at H1–H4 survives restarts and can be resumed on any replica. Sign-in is keyless:
the server has password auth disabled, and every new pooled connection fetches a fresh Entra
token (`identity.postgres_conninfo`). Without a host (local, tests, dev without the case store)
state stays in memory and a warning is logged, because paused cases are then lost on restart.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from . import identity
from .settings import Settings

log = logging.getLogger(__name__)

POOL_MAX_LIFETIME_S = 45 * 60  # recycle connections well inside the Entra token lifetime


async def _noop() -> None:
    return None


def conninfo_factory(settings: Settings, credential: Any = None) -> Callable[[], Awaitable[str]]:
    """Called by the pool for every new connection, so each one signs in with a fresh token."""

    async def conninfo() -> str:
        return await asyncio.to_thread(
            identity.postgres_conninfo,
            settings.postgres_host,
            settings.postgres_user,
            settings.postgres_database,
            credential,
        )

    return conninfo


async def open_checkpointer(
    settings: Settings, credential: Any = None
) -> tuple[Any, Callable[[], Awaitable[None]]]:
    """Return (checkpointer, close). Fails fast if PostgreSQL is configured but unreachable:
    silently falling back to memory would lose reviewers' work without anyone noticing."""
    if not settings.postgres_host:
        log.warning("case_store_in_memory: GHIDHA_POSTGRES_HOST not set; paused cases are lost on restart")
        return InMemorySaver(), _noop

    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
        conninfo_factory(settings, credential),
        kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": 0},
        min_size=1,
        max_size=settings.postgres_pool_max,
        max_lifetime=POOL_MAX_LIFETIME_S,
        open=False,
    )
    await pool.open(wait=True, timeout=settings.postgres_open_timeout_s)
    saver = AsyncPostgresSaver(pool)
    await saver.setup()  # idempotent: creates/migrates the checkpoint tables
    log.info("case_store_postgres: host=%s db=%s", settings.postgres_host, settings.postgres_database)
    return saver, pool.close
