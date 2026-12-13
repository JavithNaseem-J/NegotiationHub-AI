"""LangGraph checkpointer factory selecting InMemorySaver locally or AsyncPostgresSaver on Neon."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Literal, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection, Connection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool, ConnectionPool

_REAL_ASYNC_POOL = AsyncConnectionPool


@dataclass(frozen=True, slots=True)
class CheckpointerConfig:
    """Resolved checkpointer backend configuration."""

    backend: Literal["memory", "postgres"]
    conn_string: str | None
    max_pool_size: int


def build_checkpointer_config(
    db_url: str | None,
    *,
    max_pool_size: int = 4,
) -> CheckpointerConfig:
    """Normalize DB URL into a checkpointer config enforcing max_pool_size <= 5 (ADR-004)."""
    if not db_url or db_url.startswith("sqlite"):
        return CheckpointerConfig(backend="memory", conn_string=None, max_pool_size=0)

    bounded_size = max(1, min(5, max_pool_size))
    if db_url.startswith("postgres://"):
        conn_string = "postgresql://" + db_url.removeprefix("postgres://")
    elif db_url.startswith("postgresql+psycopg://"):
        conn_string = "postgresql://" + db_url.removeprefix("postgresql+psycopg://")
    else:
        conn_string = db_url

    return CheckpointerConfig(
        backend="postgres",
        conn_string=conn_string,
        max_pool_size=bounded_size,
    )


def _pg_connect_kwargs() -> dict[str, Any]:
    return {
        "autocommit": True,
        "prepare_threshold": None,
        "row_factory": dict_row,
        "connect_timeout": 10,
    }


def _build_async_pg_pool(
    conn_string: str,
    max_size: int,
) -> AsyncConnectionPool[AsyncConnection[dict[str, Any]]]:
    dict_conn = cast("type[AsyncConnection[dict[str, Any]]]", AsyncConnection)
    return AsyncConnectionPool(
        conninfo=conn_string,
        connection_class=dict_conn,
        min_size=1,
        max_size=max_size,
        open=False,
        kwargs=_pg_connect_kwargs(),
    )


def _build_sync_pg_pool(
    conn_string: str,
    max_size: int,
) -> ConnectionPool[Connection[dict[str, Any]]]:
    dict_conn = cast("type[Connection[dict[str, Any]]]", Connection)
    return ConnectionPool(
        conninfo=conn_string,
        connection_class=dict_conn,
        min_size=1,
        max_size=max_size,
        open=False,
        kwargs=_pg_connect_kwargs(),
    )


class _AsyncBridgedPostgresSaver(PostgresSaver):
    """Thread-offloaded PostgresSaver fallback for Windows ProactorEventLoop runtimes."""

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        return await asyncio.to_thread(self.get_tuple, config)

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        def _collect() -> list[CheckpointTuple]:
            return list(self.list(config, filter=filter, before=before, limit=limit))

        for item in await asyncio.to_thread(_collect):
            yield item

    async def adelete_thread(self, thread_id: str) -> None:
        await asyncio.to_thread(self.delete_thread, thread_id)


def _needs_proactor_sync_bridge(pool: Any) -> bool:
    return (
        sys.platform == "win32"
        and isinstance(pool, _REAL_ASYNC_POOL)
        and isinstance(asyncio.get_running_loop(), asyncio.ProactorEventLoop)
    )


def create_checkpointer(db_url: str | None = None) -> BaseCheckpointSaver[Any]:
    """Return an InMemorySaver synchronously; Postgres requires open_async_checkpointer()."""
    cfg = build_checkpointer_config(db_url)
    if cfg.backend == "memory":
        return InMemorySaver()
    raise RuntimeError(
        "Postgres checkpointer must be opened via open_async_checkpointer() lifespan"
    )


@asynccontextmanager
async def open_async_checkpointer(
    db_url: str | None = None,
    *,
    max_pool_size: int = 4,
) -> AsyncIterator[BaseCheckpointSaver[Any]]:
    """Open bounded AsyncPostgresSaver in FastAPI lifespan (running setup idempotently)."""
    cfg = build_checkpointer_config(db_url, max_pool_size=max_pool_size)
    if cfg.backend == "memory" or cfg.conn_string is None:
        yield InMemorySaver()
        return

    pool = _build_async_pg_pool(cfg.conn_string, cfg.max_pool_size)
    if _needs_proactor_sync_bridge(pool):
        sync_pool = _build_sync_pg_pool(cfg.conn_string, cfg.max_pool_size)
        await asyncio.to_thread(sync_pool.open)
        try:
            bridged = _AsyncBridgedPostgresSaver(sync_pool)
            await asyncio.to_thread(bridged.setup)
            yield bridged
        finally:
            await asyncio.to_thread(sync_pool.close)
        return

    await pool.open()
    try:
        saver = AsyncPostgresSaver(pool)
        await saver.setup()
        yield saver
    finally:
        await pool.close()
