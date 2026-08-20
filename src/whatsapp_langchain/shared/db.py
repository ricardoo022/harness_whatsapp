"""PostgreSQL connection pool and database utilities.

Manages a singleton pool of asynchronous connections using psycopg.
The pool is created on application startup (lifespan) and closed on shutdown.

Usage:
    from whatsapp_langchain.shared.db import get_pool, close_pool, run_migrations

    # In the application's lifespan:
    pool = await get_pool()
    await run_migrations(pool)
    # ... app runs ...
    await close_pool()
"""

from contextlib import AsyncExitStack
from pathlib import Path

import structlog
from langchain_openai import OpenAIEmbeddings
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore
from langgraph.store.postgres.base import PostgresIndexConfig
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool
from pydantic import SecretStr

from whatsapp_langchain.shared.config import settings

logger = structlog.get_logger()

# Connection pool singleton
pool: AsyncConnectionPool | None = None


def _resolve_migrations_dir() -> Path:
    """Resolves the migrations directory for local dev and Docker.

    In development with source code, `__file__` points to:
    `.../src/whatsapp_langchain/shared/db.py` and the relative path works.

    In Docker with the package installed in site-packages, migrations live
    in `/app/db/migrations`, so we use cwd as a fallback.
    """
    candidates = [
        # Local dev (code in src/)
        Path(__file__).resolve().parents[3] / "db" / "migrations",
        # Docker/running from the project's WORKDIR
        Path.cwd() / "db" / "migrations",
        # Explicit fallback for this project's default image
        Path("/app/db/migrations"),
    ]

    for candidate in candidates:
        if candidate.is_dir():
            return candidate

    # Keeps behavior predictable even if the directory is missing
    return candidates[0]


# Migrations directory
MIGRATIONS_DIR = _resolve_migrations_dir()


async def get_pool() -> AsyncConnectionPool:
    """Returns the connection pool, creating it if needed.

    The pool is a singleton — subsequent calls return the same instance.

    Returns:
        psycopg's asynchronous connection pool.
    """
    global pool
    if pool is None:
        pool = AsyncConnectionPool(
            conninfo=settings.database_url,
            min_size=2,
            max_size=10,
            open=False,
        )
        await pool.open()
        db_host = settings.database_url.split("@")[-1]
        logger.info("db_pool_created", database_url=db_host)
    return pool


async def close_pool() -> None:
    """Closes the connection pool.

    Called on application shutdown to release resources.
    """
    global pool
    if pool is not None:
        await pool.close()
        pool = None
        logger.info("db_pool_closed")


async def run_migrations(db_pool: AsyncConnectionPool) -> None:
    """Applies pending SQL migrations to the database.

    Reads files from db/migrations/ and applies the ones not yet
    recorded in the _migrations table.

    Args:
        db_pool: psycopg connection pool.
    """
    async with db_pool.connection() as conn:
        conn: AsyncConnection

        # Ensures the tracking table exists
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS _migrations (
                id          SERIAL PRIMARY KEY,
                name        TEXT NOT NULL UNIQUE,
                applied_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        await conn.commit()

        # Fetches already-applied migrations
        cursor = await conn.execute("SELECT name FROM _migrations ORDER BY name")
        rows = await cursor.fetchall()
        applied = {row[0] for row in rows}

        # Reads and applies pending migrations
        sql_files = sorted(MIGRATIONS_DIR.glob("*.sql"))

        for sql_file in sql_files:
            if sql_file.name in applied:
                logger.debug("migration_already_applied", migration=sql_file.name)
                continue

            logger.info("migration_applying", migration=sql_file.name)
            sql = sql_file.read_text(encoding="utf-8")
            await conn.execute(sql.encode())
            await conn.execute(
                "INSERT INTO _migrations (name) VALUES (%s)",
                (sql_file.name,),
            )
            await conn.commit()
            logger.info("migration_applied", migration=sql_file.name)


def resolve_store_index_config() -> PostgresIndexConfig:
    """Builds the embeddings configuration for the AsyncPostgresStore."""
    api_key = settings.openrouter_api_key
    secret_key = SecretStr(api_key.get_secret_value()) if api_key else None
    embeddings = OpenAIEmbeddings(
        model=settings.embedding_model,
        base_url=settings.openrouter_base_url,
        api_key=secret_key,
    )

    return {
        "embed": embeddings,
        "dims": settings.embedding_dims,
        "fields": ["$"],
    }


async def open_checkpointer() -> tuple[AsyncExitStack, AsyncPostgresSaver]:
    """Opens the PostgreSQL checkpointer with an explicit lifecycle."""
    stack = AsyncExitStack()
    checkpointer = await stack.enter_async_context(
        AsyncPostgresSaver.from_conn_string(settings.database_url)
    )
    return stack, checkpointer


async def open_store() -> tuple[AsyncExitStack, AsyncPostgresStore] | tuple[None, None]:
    """Conditionally opens the vector store.

    The store is only created when MEMORY_ENABLED=true.
    """
    if not settings.memory_enabled:
        logger.info("store_skipped", reason="memory_disabled")
        return None, None

    stack = AsyncExitStack()
    store = await stack.enter_async_context(
        AsyncPostgresStore.from_conn_string(
            settings.database_url,
            index=resolve_store_index_config(),
        )
    )
    return stack, store


async def bootstrap_langgraph_schema() -> None:
    """Initializes LangGraph's checkpointer/store tables at startup.

    This avoids lazy schema creation while processing the first message
    and ensures the service only reaches a ready state after bootstrap.
    """
    logger.info(
        "langgraph_schema_bootstrap_starting",
        memory_enabled=settings.memory_enabled,
    )

    checkpointer_stack, checkpointer = await open_checkpointer()
    store_stack, store = await open_store()

    try:
        await checkpointer.setup()
        if store is not None:
            await store.setup()
    finally:
        if store_stack is not None:
            await store_stack.aclose()
        await checkpointer_stack.aclose()

    logger.info("langgraph_schema_bootstrap_done")


async def check_db_health() -> bool:
    """Checks whether the database is reachable.

    Runs SELECT 1 to confirm connectivity.

    Returns:
        True if the database responded, False otherwise.
    """
    try:
        db_pool = await get_pool()
        async with db_pool.connection() as conn:
            await conn.execute("SELECT 1")
        return True
    except Exception as e:
        logger.error("db_health_check_failed", error=str(e))
        return False
