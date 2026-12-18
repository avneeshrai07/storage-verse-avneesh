from __future__ import annotations
import asyncio
import logging
import os
import random
from contextlib import asynccontextmanager
from datetime import date, time
from typing import Any, Optional

import asyncpg

from storage_verse_avneesh.databases._register import register
from storage_verse_avneesh.exceptions import StorageConnectionError, StorageOperationError

logger = logging.getLogger(__name__)
BACKEND_NAME = "postgres"
DISPLAY_NAME = "PostgreSQL"
SUPPORTS_TRANSACTIONS = True   # via manager.transaction() or pool.acquire() -> conn.transaction()
SUPPORTS_PUBSUB = False        # asyncpg supports LISTEN/NOTIFY on a raw connection, but this manager doesn't wrap it
NOTES = (
    "Not a CacheBackend - there's no get/set here. Use execute()/fetch()/"
    "fetchrow()/fetchval() for queries and transaction() for multi-statement "
    "transactions - all pull from the managed pool automatically. Drop to "
    "`pool = await manager.get_pool()` directly for anything these don't cover. "
    "Configuration comes from environment variables, not get_database() kwargs - "
    "get_database('postgres') takes no config and always returns the same manager. "
    "See ENVIRONMENT / DATABASE_URL / DB_HOST / DB_PORT / DB_USER / DB_PASSWORD / DB_NAME."
)


class DatabaseManager:
    """Owns the process-wide asyncpg connection pool: lazy creation, health checks, retry-with-backoff, and clean shutdown."""

    def __init__(self):
        self._db_pool: Optional[asyncpg.pool.Pool] = None
        self._pool_create_lock = asyncio.Lock()

    async def _init_connection_codecs(self, connection):
        """Register proper date/time codecs for asyncpg"""
        await connection.set_type_codec(
            'date',
            schema='pg_catalog',
            encoder=lambda v: v.isoformat() if isinstance(v, date) else None,
            decoder=lambda v: date.fromisoformat(v) if v else None,
            format='text'
        )
        await connection.set_type_codec(
            'time',
            schema='pg_catalog',
            # FIX: strftime('%H:%M:%S') / strptime('%H:%M:%S') dropped/crashed on
            # fractional seconds. Postgres' text output for `time` can include
            # microseconds (e.g. "14:03:21.482913"), and strptime with no '%f'
            # raises ValueError on that input. isoformat()/fromisoformat() round-trip
            # both "HH:MM:SS" and "HH:MM:SS.ffffff" correctly.
            encoder=lambda v: v.isoformat() if isinstance(v, time) else None,
            decoder=lambda v: time.fromisoformat(v) if v else None,
            format='text'
        )
        logger.debug("Date/Time codecs registered")

    async def _ensure_env(self):
        # Check environment type first
        env = os.getenv("ENVIRONMENT", "production")
        required_env_vars = ["DATABASE_URL"] if env == "local_environment" else ["DB_HOST", "DB_USER", "DB_PASSWORD", "DB_NAME"]

        for var in required_env_vars:
            if not os.getenv(var):
                logger.error("%s is not set in env for environment %s", var, env)
                raise RuntimeError(f"{var} is not set in env for environment {env}")

    async def _is_pool_alive(self, pool: Optional[asyncpg.pool.Pool]) -> bool:
        """Actively check pool by acquiring a connection and pinging the DB."""
        if pool is None:
            logger.debug("Pool is None")
            return False
        try:
            async with pool.acquire() as conn:
                await conn.execute("SELECT 1;")
            logger.debug("Pool health check OK")
            return True
        except Exception as e:
            logger.warning("Pool health check failed: %s", e)
            return False

    async def get_pool(self) -> asyncpg.pool.Pool:
        """
        Get or create a singleton database connection POOL with proper date/time support.
        Returns the existing pool if alive, creates a new one if needed.
        Raises on failure to create a pool (never returns None).
        """
        await self._ensure_env()

        # Fast path if pool already exists and is healthy
        if self._db_pool is not None and await self._is_pool_alive(self._db_pool):
            logger.debug("Reusing existing DB pool")
            return self._db_pool

        # Creation path guarded by lock
        async with self._pool_create_lock:
            # Double-check inside lock
            if self._db_pool is not None and await self._is_pool_alive(self._db_pool):
                logger.debug("Reusing existing DB pool (post-lock)")
                return self._db_pool

            try:
                logger.info("Creating new DB pool...")
                env = os.getenv("ENVIRONMENT", "production")

                pool_config = {
                    'min_size': 2,
                    'max_size': 20,
                    'statement_cache_size': 1000,
                    'timeout': 10.0,
                    'init': self._init_connection_codecs  # CRITICAL: Date/Time codec fix
                }

                if env == "local_environment":
                    # Use DATABASE_URL for local_environment
                    self._db_pool = await asyncpg.create_pool(
                        dsn=os.getenv("DATABASE_URL"),
                        ssl="require",
                        **pool_config
                    )
                else:
                    # Use individual connection params for other environments
                    self._db_pool = await asyncpg.create_pool(
                        host=os.getenv("DB_HOST"),
                        port=int(os.getenv("DB_PORT", "5432")),
                        user=os.getenv("DB_USER"),
                        password=os.getenv("DB_PASSWORD"),  # No encoding needed
                        database=os.getenv("DB_NAME"),
                        **pool_config
                    )

                logger.info("New DB pool established with date/time codec support")
                return self._db_pool
            except Exception as e:
                logger.error(
                    "DB pool creation failed (%s): %r",
                    type(e).__name__,
                    e,
                    exc_info=True
                )
                self._db_pool = None
                raise

    async def connect(self, max_retries: int = 5, initial_delay: float = 1.0, backoff_factor: float = 2.0, max_delay: float = 30.0) -> asyncpg.pool.Pool:
        """
        Repeatedly attempt to create a healthy DB pool with exponential backoff + jitter.
        Raises StorageConnectionError if no healthy pool could be established after max_retries.
        """
        await self._ensure_env()
        delay = initial_delay
        last_error: Optional[Exception] = None

        for attempt in range(1, max_retries + 1):
            logger.info("Attempt %d/%d to create DB pool", attempt, max_retries)

            try:
                pool = await self.get_pool()
                if pool is not None and await self._is_pool_alive(pool):
                    logger.info("Database connection POOL established.")
                    return pool
            except Exception as e:
                # FIX: previously any exception from get_pool() (e.g. a transient
                # network blip or the DB not being up yet) propagated straight out
                # of this method via the outer try/except below, so the retry loop
                # never actually ran more than once despite the backoff logic being
                # written. Now we catch per-attempt and keep retrying.
                last_error = e
                logger.warning("DB pool attempt %d/%d failed: %s", attempt, max_retries, e)

            if attempt < max_retries:
                sleep_base = min(delay, max_delay)
                jitter = random.uniform(0, sleep_base * 0.1)
                total_sleep = sleep_base + jitter
                logger.info("Retrying in %.2f seconds... (backoff factor=%.1f)", total_sleep, backoff_factor)
                await asyncio.sleep(total_sleep)
                delay *= backoff_factor

        # FIX: previously the loop could exhaust all retries and fall off the end of
        # the function, implicitly returning None despite the return type annotation
        # promising a Pool. Any caller doing `pool = await manager.connect()` then
        # `pool.acquire()` would hit an AttributeError on None instead of a clear
        # error. Now we raise explicitly.
        logger.error("DB pool creation failed after %d attempts: %s", max_retries, last_error)
        raise StorageConnectionError(
            f"DB pool creation failed after {max_retries} attempts"
        ) from last_error

    async def close_pool(self) -> None:
        """Close the DB pool if open."""
        async with self._pool_create_lock:
            if self._db_pool is not None:
                try:
                    logger.info("Closing DB pool...")
                    await self._db_pool.close()
                    self._db_pool = None
                    logger.info("DB pool closed successfully.")
                except Exception as e:
                    logger.error("Failed to close DB pool: %s", e)

    async def close(self) -> None:
        """Alias for close_pool() - lets close_all() treat every backend uniformly."""
        await self.close_pool()

    # ── Query convenience methods ──────────────────────────────
    # Each pulls a connection from the managed pool (so callers never touch
    # get_pool() directly for ordinary queries) and wraps asyncpg's own
    # exceptions in this library's typed StorageOperationError, matching
    # how the cache backends (redis/upstash) already report failures.

    async def execute(self, query: str, *args: Any, timeout: Optional[float] = None) -> str:
        """Run a query that doesn't return rows (INSERT/UPDATE/DELETE/DDL). Returns the command status string, e.g. "UPDATE 3"."""
        pool = await self.get_pool()
        try:
            async with pool.acquire() as conn:
                return await conn.execute(query, *args, timeout=timeout)
        except asyncpg.PostgresError as exc:
            raise StorageOperationError(f"postgres EXECUTE failed: {exc}") from exc

    async def fetch(self, query: str, *args: Any, timeout: Optional[float] = None) -> list[asyncpg.Record]:
        """Run a query and return every matching row."""
        pool = await self.get_pool()
        try:
            async with pool.acquire() as conn:
                return await conn.fetch(query, *args, timeout=timeout)
        except asyncpg.PostgresError as exc:
            raise StorageOperationError(f"postgres FETCH failed: {exc}") from exc

    async def fetchrow(self, query: str, *args: Any, timeout: Optional[float] = None) -> Optional[asyncpg.Record]:
        """Run a query and return the first matching row, or None."""
        pool = await self.get_pool()
        try:
            async with pool.acquire() as conn:
                return await conn.fetchrow(query, *args, timeout=timeout)
        except asyncpg.PostgresError as exc:
            raise StorageOperationError(f"postgres FETCHROW failed: {exc}") from exc

    async def fetchval(self, query: str, *args: Any, column: int = 0, timeout: Optional[float] = None) -> Any:
        """Run a query and return a single scalar value from the first row (None if no rows)."""
        pool = await self.get_pool()
        try:
            async with pool.acquire() as conn:
                return await conn.fetchval(query, *args, column=column, timeout=timeout)
        except asyncpg.PostgresError as exc:
            raise StorageOperationError(f"postgres FETCHVAL failed: {exc}") from exc

    async def ping(self) -> bool:
        """Run SELECT 1 through the pool - used by health()."""
        return await self.fetchval("SELECT 1") == 1

    @asynccontextmanager
    async def transaction(self):
        """
        Acquire a connection and run a block inside a real transaction:

            async with manager.transaction() as conn:
                await conn.execute("UPDATE accounts SET balance = balance - $1 WHERE id = $2", amount, from_id)
                await conn.execute("UPDATE accounts SET balance = balance + $1 WHERE id = $2", amount, to_id)

        Commits on clean exit, rolls back automatically if the block raises.
        """
        pool = await self.get_pool()
        try:
            async with pool.acquire() as conn:
                async with conn.transaction():
                    yield conn
        except asyncpg.PostgresError as exc:
            raise StorageOperationError(f"postgres transaction failed: {exc}") from exc


@register(BACKEND_NAME)
def build_postgres_manager(**config) -> DatabaseManager:
    """
    Construct the process-wide Postgres connection-pool manager. Takes no
    config kwargs - configure via ENVIRONMENT / DATABASE_URL / DB_HOST /
    DB_PORT / DB_USER / DB_PASSWORD / DB_NAME environment variables instead,
    read lazily the first time a pool is actually created.
    """
    if config:
        raise ValueError(
            f"postgres backend takes no config kwargs (got {list(config)}); "
            "configure it via DATABASE_URL / DB_HOST / DB_PORT / DB_USER / "
            "DB_PASSWORD / DB_NAME / ENVIRONMENT environment variables"
        )
    return DatabaseManager()
