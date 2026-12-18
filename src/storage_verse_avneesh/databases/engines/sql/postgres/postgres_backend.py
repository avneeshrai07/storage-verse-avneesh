from __future__ import annotations
import asyncio
import logging
import os
import random
import re
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import date, time
from typing import Any, Awaitable, Callable, Optional

import asyncpg

from storage_verse_avneesh._breaker import (
    DEFAULT_FAILURE_THRESHOLD,
    DEFAULT_RESET_TIMEOUT,
    CircuitBreaker,
)
from storage_verse_avneesh.databases._register import register
from storage_verse_avneesh.exceptions import (
    StorageConfigError,
    StorageConnectionError,
    StorageOperationError,
)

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
    "Configure with get_database('postgres', dsn=...) or host/port/user/password/"
    "database; anything not passed falls back to environment variables "
    "(ENVIRONMENT / DATABASE_URL / DB_HOST / DB_PORT / DB_USER / DB_PASSWORD / "
    "DB_NAME). Different settings (or alias=...) give separate pools, e.g. one "
    "for an admin user and one for the app user."
)

# Settings get_database('postgres', ...) accepts.
_CONFIG_KEYS = frozenset({
    "dsn", "host", "port", "user", "password", "database", "ssl",
    "min_size", "max_size", "statement_cache_size",
    "connect_timeout", "command_timeout", "retry_delay",
    "breaker_threshold", "breaker_reset",
})
_CONNECTION_FIELDS = ("host", "port", "user", "password", "database")

# asyncpg raises InterfaceError both for a dead connection and for plain
# caller mistakes (e.g. wrong number of query arguments). Only the former
# is worth a retry, and it's only recognisable by message.
_CLOSED_MESSAGE = re.compile(r"connection is closed|connection was closed|pool is closed|pool is closing", re.I)

# Queries that only read. If the connection drops while one of these runs,
# running it again can't apply anything twice.
_READ_QUERY = re.compile(r"\s*\(?\s*(select|show|values|explain)\b", re.I)


def _describe(exc: BaseException) -> str:
    """Readable error text even for exceptions with no message (e.g. TimeoutError)."""
    text = str(exc)
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


class DatabaseManager:
    """
    Owns one asyncpg connection pool: created lazily on first use, reused
    for the life of the process, and rebuilt automatically when the
    database drops it. Each get_database('postgres', ...) with different
    settings is a separate manager with its own pool.
    """

    def __init__(
        self,
        *,
        dsn: Optional[str] = None,
        host: Optional[str] = None,
        port: Optional[int] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        database: Optional[str] = None,
        ssl: Any = None,
        min_size: int = 2,
        max_size: int = 20,
        statement_cache_size: int = 1000,
        connect_timeout: float = 10.0,
        command_timeout: Optional[float] = None,
        retry_delay: float = 0.2,
        breaker_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        breaker_reset: float = DEFAULT_RESET_TIMEOUT,
    ):
        if dsn is not None and any(v is not None for v in (host, port, user, password, database)):
            raise StorageConfigError(
                "postgres: pass either dsn= or host/port/user/password/database, not both"
            )
        if min_size < 0 or max_size < 1 or max_size < min_size:
            raise StorageConfigError(
                f"postgres: need 0 <= min_size <= max_size and max_size >= 1 "
                f"(got min_size={min_size}, max_size={max_size})"
            )
        self._dsn = dsn
        self._host, self._port, self._user = host, port, user
        self._password, self._database = password, database
        self._ssl = ssl
        self._min_size, self._max_size = min_size, max_size
        self._statement_cache_size = statement_cache_size
        self._connect_timeout = connect_timeout
        self._command_timeout = command_timeout
        self._retry_delay = retry_delay
        self._breaker = CircuitBreaker("postgres", breaker_threshold, breaker_reset)

        self._db_pool: Optional[asyncpg.pool.Pool] = None
        # A pool belongs to the event loop that created it. If this manager
        # is later used from a different loop (Celery task, asyncio.run() in
        # a script) the pool is replaced instead of failing with a cryptic
        # "attached to a different loop" error.
        self._pool_loop: Optional[asyncio.AbstractEventLoop] = None
        self._lock: Optional[asyncio.Lock] = None
        self._lock_loop: Optional[asyncio.AbstractEventLoop] = None

    def __repr__(self) -> str:
        # Never include the password or a DSN (which usually embeds it).
        if self._dsn:
            return "DatabaseManager(dsn=<redacted>)"
        return (
            f"DatabaseManager(host={self._host!r}, port={self._port!r}, "
            f"user={self._user!r}, database={self._database!r})"
        )

    def _lock_for(self, loop: asyncio.AbstractEventLoop) -> asyncio.Lock:
        if self._lock is None or self._lock_loop is not loop:
            self._lock = asyncio.Lock()
            self._lock_loop = loop
        return self._lock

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

    # ── configuration ───────────────────────────────────────────

    def _connect_kwargs(self) -> dict[str, Any]:
        """
        Work out how to connect. Priority: dsn= argument, then host/user/...
        arguments (any field not passed falls back to its DB_* environment
        variable), then the environment alone (the original behaviour:
        DATABASE_URL when ENVIRONMENT=local_environment, else DB_*).
        Raises RuntimeError naming whatever is missing.
        """
        env = os.getenv("ENVIRONMENT", "production")

        if self._dsn:
            kwargs: dict[str, Any] = {"dsn": self._dsn}
            if self._ssl is not None:
                kwargs["ssl"] = self._ssl
            return kwargs

        explicit = any(getattr(self, f"_{f}") is not None for f in _CONNECTION_FIELDS)
        if not explicit and env == "local_environment":
            dsn = os.getenv("DATABASE_URL")
            if not dsn:
                logger.error("DATABASE_URL is not set in env for environment %s", env)
                raise RuntimeError(f"DATABASE_URL is not set in env for environment {env}")
            return {"dsn": dsn, "ssl": self._ssl if self._ssl is not None else "require"}

        values = {
            "host": self._host or os.getenv("DB_HOST"),
            "user": self._user or os.getenv("DB_USER"),
            "password": self._password or os.getenv("DB_PASSWORD"),
            "database": self._database or os.getenv("DB_NAME"),
        }
        for field, value in values.items():
            if not value:
                var = f"DB_{'NAME' if field == 'database' else field.upper()}"
                logger.error("postgres %s is not set (argument or %s)", field, var)
                raise RuntimeError(
                    f"{var} is not set in env for environment {env} "
                    f"(or pass {field}= to get_database('postgres', ...))"
                )
        kwargs = dict(values, port=int(self._port or os.getenv("DB_PORT", "5432")))
        if self._ssl is not None:
            kwargs["ssl"] = self._ssl
        return kwargs

    async def _ensure_env(self):
        """Fail early, with a clear message, if the connection settings are incomplete."""
        self._connect_kwargs()

    # ── pool lifecycle ──────────────────────────────────────────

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
        Return this manager's connection pool, creating it on first use.

        Cheap: when the pool exists this is a plain attribute read - there is
        no health-check query. A dead pool or connection is detected by the
        query that hits it (see _run), which rebuilds what's needed. Raises
        on failure to create a pool (never returns None).
        """
        loop = asyncio.get_running_loop()
        pool = self._db_pool
        if pool is not None and self._pool_loop is loop:
            return pool

        async with self._lock_for(loop):
            pool = self._db_pool
            if pool is not None and self._pool_loop is loop:
                return pool
            if pool is not None:
                logger.info("Event loop changed; replacing DB pool created on the old loop")
                self._discard_pool(pool)

            kwargs = self._connect_kwargs()
            try:
                logger.info("Creating new DB pool...")
                self._db_pool = await asyncpg.create_pool(
                    **kwargs,
                    min_size=self._min_size,
                    max_size=self._max_size,
                    statement_cache_size=self._statement_cache_size,
                    timeout=self._connect_timeout,
                    command_timeout=self._command_timeout,
                    init=self._init_connection_codecs,  # CRITICAL: Date/Time codec fix
                )
                self._pool_loop = loop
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
                self._pool_loop = None
                raise

    def _discard_pool(self, pool: asyncpg.pool.Pool) -> None:
        """Drop a pool immediately (sockets closed without a graceful goodbye)."""
        if self._db_pool is pool:
            self._db_pool = None
            self._pool_loop = None
        try:
            pool.terminate()
        except Exception as exc:
            logger.warning("Terminating DB pool failed: %s", exc)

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
                # Retrying can't fix a wrong password or a permission error:
                # fail at once instead of backing off for ~15 seconds.
                if self._classify(e, acquired=False) is None:
                    raise StorageConnectionError(
                        f"postgres could not connect: {_describe(e)}"
                    ) from e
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
        loop = asyncio.get_running_loop()
        async with self._lock_for(loop):
            pool = self._db_pool
            if pool is None:
                return
            try:
                logger.info("Closing DB pool...")
                if self._pool_loop is loop:
                    await pool.close()
                else:
                    pool.terminate()  # created on another loop: can't await its close here
                logger.info("DB pool closed successfully.")
            except Exception as e:
                logger.error("Failed to close DB pool: %s", e)
            finally:
                self._db_pool = None
                self._pool_loop = None

    async def close(self) -> None:
        """Alias for close_pool() - lets close_all() treat every backend uniformly."""
        await self.close_pool()

    async def ping(self) -> bool:
        """Run SELECT 1 through the pool - used by health()."""
        return await self.fetchval("SELECT 1") == 1

    # ── failure handling ────────────────────────────────────────

    @staticmethod
    def _classify(exc: BaseException, acquired: bool) -> Optional[str]:
        """
        Decide what a failure means for retrying:

        "not_sent"   - it failed before the command reached the server
                       (couldn't get a connection, or the connection was
                       already closed). Always safe to retry.
        "maybe_sent" - the connection died while the command was running;
                       the server may or may not have applied it. Only safe
                       to retry for queries that don't change anything.
        None         - not a connection problem (SQL error, bad password,
                       command timeout, caller mistake): never retried.
        """
        if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
            # Timing out while *getting* a connection is a connection
            # problem; timing out while a command ran is a slow query.
            return None if acquired else "not_sent"
        if isinstance(exc, asyncpg.InterfaceError):
            return "not_sent" if _CLOSED_MESSAGE.search(str(exc)) else None
        if isinstance(exc, asyncpg.CannotConnectNowError):   # server still starting up
            return "not_sent"
        if isinstance(exc, (asyncpg.ConnectionDoesNotExistError, asyncpg.ConnectionFailureError)):
            return "maybe_sent" if acquired else "not_sent"
        if isinstance(exc, OSError):                          # refused, reset, unreachable, ...
            return "maybe_sent" if acquired else "not_sent"
        return None

    async def _recover(self, pool: Optional[asyncpg.pool.Pool], acquired: bool) -> None:
        """Get ready for a retry: fresh connections if one died, a fresh pool if we couldn't get one."""
        if pool is None:
            return
        if acquired:
            # Connections die one at a time; mark the rest stale so the
            # pool replaces them instead of handing out another dead one.
            try:
                await pool.expire_connections()
            except Exception as exc:
                logger.warning("Expiring DB connections failed: %s", exc)
        else:
            self._discard_pool(pool)

    def _guarded(self, outcome: BaseException | None) -> None:
        """Tell the circuit breaker how a call ended (None = it worked)."""
        if outcome is None or isinstance(outcome, StorageOperationError):
            self._breaker.record_success()           # the server answered (even with an error)
        elif isinstance(outcome, StorageConnectionError):
            self._breaker.record_failure()           # couldn't reach it / lost it
        else:
            self._breaker.abandon()                  # cancelled, or the caller's mistake

    async def _run(
        self,
        op: str,
        call: Callable[[asyncpg.Connection], Awaitable[Any]],
        *,
        retry_mid_command: bool,
    ) -> Any:
        """_run_once() behind the circuit breaker: fail fast while the database is known to be down."""
        self._breaker.before_call()
        try:
            result = await self._run_once(op, call, retry_mid_command=retry_mid_command)
        except BaseException as exc:
            self._guarded(exc)
            raise
        self._guarded(None)
        return result

    async def _run_once(
        self,
        op: str,
        call: Callable[[asyncpg.Connection], Awaitable[Any]],
        *,
        retry_mid_command: bool,
    ) -> Any:
        """
        Run `call(conn)` on a pooled connection. If the connection or pool
        turns out to be dead, rebuild what's needed and try once more.
        `retry_mid_command` says whether a failure *while the command ran*
        may also be retried (true only for queries that don't write).
        """
        for attempt in (1, 2):
            pool: Optional[asyncpg.pool.Pool] = None
            acquired = False
            try:
                pool = await self.get_pool()
                async with pool.acquire() as conn:
                    acquired = True
                    return await call(conn)
            except Exception as exc:
                kind = self._classify(exc, acquired)

                if kind is None:
                    if isinstance(exc, asyncpg.PostgresError):
                        if not acquired:  # e.g. wrong password: never got a connection, never retried
                            raise StorageConnectionError(f"postgres {op}: could not connect: {exc}") from exc
                        raise StorageOperationError(f"postgres {op} failed: {exc}") from exc
                    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
                        raise StorageOperationError(f"postgres {op} timed out") from exc
                    raise

                if kind == "maybe_sent" and not retry_mid_command:
                    raise StorageConnectionError(
                        f"postgres {op}: connection lost while the command was running; "
                        f"not retried because it may already have been applied ({_describe(exc)})"
                    ) from exc

                await self._recover(pool, acquired)
                if attempt == 2:
                    raise StorageConnectionError(
                        f"postgres {op} failed after reconnecting: {_describe(exc)}"
                    ) from exc
                logger.warning("postgres %s hit a dead connection (%s); retrying once", op, _describe(exc))
                await asyncio.sleep(self._retry_delay)

    # ── Query convenience methods ──────────────────────────────
    # Each pulls a connection from the managed pool (so callers never touch
    # get_pool() directly for ordinary queries) and wraps asyncpg's own
    # exceptions in this library's typed StorageOperationError, matching
    # how the cache backends (redis/upstash) already report failures.
    #
    # Retries: a failure before the command reaches the server is always
    # retried once. A connection lost *during* a command is retried only
    # for queries that read (SELECT/SHOW/VALUES/EXPLAIN); for anything else
    # it raises StorageConnectionError, because the change may have been
    # applied. Pass idempotent=True/False to override that guess.

    @staticmethod
    def _retry_mid_command(query: str, idempotent: Optional[bool]) -> bool:
        return bool(_READ_QUERY.match(query)) if idempotent is None else idempotent

    async def execute(self, query: str, *args: Any, timeout: Optional[float] = None, idempotent: Optional[bool] = None) -> str:
        """Run a query that doesn't return rows (INSERT/UPDATE/DELETE/DDL). Returns the command status string, e.g. "UPDATE 3"."""
        return await self._run(
            "EXECUTE", lambda conn: conn.execute(query, *args, timeout=timeout),
            retry_mid_command=self._retry_mid_command(query, idempotent),
        )

    async def fetch(self, query: str, *args: Any, timeout: Optional[float] = None, idempotent: Optional[bool] = None) -> list[asyncpg.Record]:
        """Run a query and return every matching row."""
        return await self._run(
            "FETCH", lambda conn: conn.fetch(query, *args, timeout=timeout),
            retry_mid_command=self._retry_mid_command(query, idempotent),
        )

    async def fetchrow(self, query: str, *args: Any, timeout: Optional[float] = None, idempotent: Optional[bool] = None) -> Optional[asyncpg.Record]:
        """Run a query and return the first matching row, or None."""
        return await self._run(
            "FETCHROW", lambda conn: conn.fetchrow(query, *args, timeout=timeout),
            retry_mid_command=self._retry_mid_command(query, idempotent),
        )

    async def fetchval(self, query: str, *args: Any, column: int = 0, timeout: Optional[float] = None, idempotent: Optional[bool] = None) -> Any:
        """Run a query and return a single scalar value from the first row (None if no rows)."""
        return await self._run(
            "FETCHVAL", lambda conn: conn.fetchval(query, *args, column=column, timeout=timeout),
            retry_mid_command=self._retry_mid_command(query, idempotent),
        )

    @asynccontextmanager
    async def transaction(self):
        """
        Acquire a connection and run a block inside a real transaction:

            async with manager.transaction() as conn:
                await conn.execute("UPDATE accounts SET balance = balance - $1 WHERE id = $2", amount, from_id)
                await conn.execute("UPDATE accounts SET balance = balance + $1 WHERE id = $2", amount, to_id)

        Commits on clean exit, rolls back automatically if the block raises.
        Only *getting* the connection is retried; once the block has started
        nothing is retried - a failure raises and the transaction rolls back.
        """
        async with AsyncExitStack() as stack:
            conn = await self._acquire(stack)
            try:
                async with conn.transaction():
                    yield conn
            except asyncpg.PostgresError as exc:
                raise StorageOperationError(f"postgres transaction failed: {exc}") from exc

    async def _acquire(self, stack: AsyncExitStack) -> asyncpg.Connection:
        """_acquire_once() behind the circuit breaker."""
        self._breaker.before_call()
        try:
            conn = await self._acquire_once(stack)
        except BaseException as exc:
            self._guarded(exc)
            raise
        self._guarded(None)
        return conn

    async def _acquire_once(self, stack: AsyncExitStack) -> asyncpg.Connection:
        """Acquire a pooled connection into `stack`, retrying once if the pool is dead."""
        for attempt in (1, 2):
            pool: Optional[asyncpg.pool.Pool] = None
            try:
                pool = await self.get_pool()
                return await stack.enter_async_context(pool.acquire())
            except Exception as exc:
                if self._classify(exc, acquired=False) is None:
                    if isinstance(exc, asyncpg.PostgresError):
                        raise StorageConnectionError(f"postgres transaction: could not connect: {exc}") from exc
                    raise
                await self._recover(pool, acquired=False)
                if attempt == 2:
                    raise StorageConnectionError(
                        f"postgres transaction could not get a connection: {_describe(exc)}"
                    ) from exc
                logger.warning("postgres could not get a connection (%s); retrying once", _describe(exc))
                await asyncio.sleep(self._retry_delay)


@register(BACKEND_NAME)
def build_postgres_manager(**config) -> DatabaseManager:
    """
    Construct a Postgres connection-pool manager. All settings are optional
    and fall back to environment variables:

        dsn                  full connection URL (or use host/port/user/password/database)
        host, port, user, password, database
                             individual fields; each falls back to DB_HOST / DB_PORT /
                             DB_USER / DB_PASSWORD / DB_NAME
        ssl                  passed to asyncpg (e.g. "require" or an ssl.SSLContext)
        min_size, max_size   pool size (default 2 / 20)
        statement_cache_size prepared-statement cache (default 1000; use 0 behind PgBouncer)
        connect_timeout      seconds to open a connection (default 10)
        command_timeout      default seconds per query (default none)
        retry_delay          pause before the one automatic retry (default 0.2s)
        breaker_threshold    connection failures in a row before calls fail at once with
                             StorageUnavailableError (default 5; 0 turns it off)
        breaker_reset        seconds to wait before trying the database again (default 30)

    With no arguments it behaves as before: ENVIRONMENT=local_environment
    reads DATABASE_URL, any other value reads DB_HOST/DB_USER/DB_PASSWORD/DB_NAME.
    Different settings (or alias=) give separate pools - e.g. one for an admin
    user and one for the app user.
    """
    unknown = sorted(set(config) - _CONFIG_KEYS)
    if unknown:
        raise ValueError(
            f"postgres backend got unknown config {unknown}; accepted: {sorted(_CONFIG_KEYS)}"
        )
    return DatabaseManager(**config)
