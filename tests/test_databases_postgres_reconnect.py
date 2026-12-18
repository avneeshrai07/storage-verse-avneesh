from __future__ import annotations

import asyncio

import asyncpg
import pytest

from pg_fakes import PoolFactory, ScriptedPool
from storage_verse_avneesh.databases.engines.sql.postgres import postgres_backend
from storage_verse_avneesh.databases.engines.sql.postgres.postgres_backend import DatabaseManager
from storage_verse_avneesh.exceptions import StorageConnectionError, StorageOperationError


def _manager(monkeypatch, *pools: ScriptedPool) -> tuple[DatabaseManager, PoolFactory]:
    factory = PoolFactory(*pools)
    monkeypatch.setattr(postgres_backend.asyncpg, "create_pool", factory)
    return DatabaseManager(dsn="postgresql://h/db", retry_delay=0), factory


LOST = asyncpg.ConnectionDoesNotExistError("connection was closed in the middle of operation")


# ── the connection could not be obtained: always safe to retry ──

async def test_pool_is_rebuilt_when_a_connection_cannot_be_acquired(monkeypatch):
    broken = ScriptedPool(acquire_errors=[ConnectionRefusedError("db restarting")])
    healthy = ScriptedPool(outcomes=["UPDATE 1"])
    manager, factory = _manager(monkeypatch, broken, healthy)

    assert await manager.execute("UPDATE t SET x = 1") == "UPDATE 1"

    assert broken.terminated
    assert len(factory.calls) == 2


async def test_pool_creation_failure_is_retried_once(monkeypatch):
    calls = []

    async def flaky_create_pool(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise OSError("network unreachable")
        return ScriptedPool(outcomes=[7])

    monkeypatch.setattr(postgres_backend.asyncpg, "create_pool", flaky_create_pool)
    manager = DatabaseManager(dsn="postgresql://h/db", retry_delay=0)

    assert await manager.fetchval("INSERT INTO t VALUES (1) RETURNING id") == 7
    assert len(calls) == 2


async def test_closed_connection_is_retried_even_for_writes(monkeypatch):
    pool = ScriptedPool(outcomes=[asyncpg.InterfaceError("connection is closed"), "INSERT 0 1"])
    manager, _ = _manager(monkeypatch, pool)

    assert await manager.execute("INSERT INTO t VALUES (1)") == "INSERT 0 1"

    assert pool.expired == 1
    assert len(pool.conn.calls) == 2     # the first attempt never reached the server


async def test_persistent_failure_raises_after_one_retry(monkeypatch):
    pools = [ScriptedPool(acquire_errors=[ConnectionRefusedError("down")]) for _ in range(2)]
    manager, factory = _manager(monkeypatch, *pools)

    with pytest.raises(StorageConnectionError, match="after reconnecting"):
        await manager.fetch("SELECT 1")

    assert len(factory.calls) == 2       # one retry, not a loop


# ── the connection died while the command ran ───────────────────

async def test_read_query_is_retried_when_connection_dies_mid_command(monkeypatch):
    pool = ScriptedPool(outcomes=[LOST, [{"id": 1}]])
    manager, factory = _manager(monkeypatch, pool)

    assert await manager.fetch("SELECT * FROM t") == [{"id": 1}]

    assert pool.expired == 1             # stale connections are replaced...
    assert len(factory.calls) == 1       # ...without throwing the pool away
    assert not pool.terminated


@pytest.mark.parametrize("query", [
    "UPDATE t SET x = 1",
    "INSERT INTO t VALUES (1)",
    "DELETE FROM t",
    "WITH d AS (DELETE FROM t RETURNING *) SELECT * FROM d",
])
async def test_write_query_is_not_retried_when_connection_dies_mid_command(monkeypatch, query):
    pool = ScriptedPool(outcomes=[LOST])
    manager, _ = _manager(monkeypatch, pool)

    with pytest.raises(StorageConnectionError, match="may already have been applied"):
        await manager.execute(query)

    assert len(pool.conn.calls) == 1


async def test_idempotent_true_opts_a_write_into_retry(monkeypatch):
    pool = ScriptedPool(outcomes=[LOST, "UPDATE 1"])
    manager, _ = _manager(monkeypatch, pool)

    assert await manager.execute("UPDATE t SET x = 1 WHERE id = 5", idempotent=True) == "UPDATE 1"


async def test_idempotent_false_opts_a_read_out_of_retry(monkeypatch):
    pool = ScriptedPool(outcomes=[LOST])
    manager, _ = _manager(monkeypatch, pool)

    with pytest.raises(StorageConnectionError):
        await manager.fetchval("SELECT nextval('seq')", idempotent=False)


@pytest.mark.parametrize("query,is_read", [
    ("SELECT 1", True),
    ("  select * from t", True),
    ("(SELECT 1) UNION (SELECT 2)", True),
    ("SHOW server_version", True),
    ("EXPLAIN SELECT 1", True),
    ("VALUES (1)", True),
    ("INSERT INTO t VALUES (1)", False),
    ("UPDATE t SET a = 1", False),
    ("CREATE TABLE t (a int)", False),
    ("selectivity_report()", False),
])
def test_read_query_detection(query, is_read):
    assert DatabaseManager._retry_mid_command(query, None) is is_read


# ── failures that must NOT trigger a reconnect ──────────────────

async def test_sql_errors_are_wrapped_and_never_retried(monkeypatch):
    pool = ScriptedPool(outcomes=[asyncpg.UniqueViolationError("duplicate key")])
    manager, factory = _manager(monkeypatch, pool)

    with pytest.raises(StorageOperationError, match="duplicate key"):
        await manager.execute("INSERT INTO t VALUES (1)")

    assert len(pool.conn.calls) == 1 and len(factory.calls) == 1


async def test_wrong_password_is_not_retried(monkeypatch):
    calls = []

    async def create_pool(**kwargs):
        calls.append(kwargs)
        raise asyncpg.InvalidPasswordError("password authentication failed")

    monkeypatch.setattr(postgres_backend.asyncpg, "create_pool", create_pool)
    manager = DatabaseManager(dsn="postgresql://h/db", retry_delay=0)

    with pytest.raises(StorageConnectionError, match="could not connect: password authentication failed"):
        await manager.fetch("SELECT 1")

    assert len(calls) == 1


async def test_caller_mistake_does_not_destroy_a_healthy_pool(monkeypatch):
    mistake = asyncpg.InterfaceError("the server expects 2 arguments for this query, 1 was passed")
    pool = ScriptedPool(outcomes=[mistake])
    manager, factory = _manager(monkeypatch, pool)

    with pytest.raises(asyncpg.InterfaceError):
        await manager.fetch("SELECT $1, $2", 1)

    assert not pool.terminated and pool.expired == 0
    assert len(factory.calls) == 1


async def test_slow_query_raises_operation_error_without_retry(monkeypatch):
    pool = ScriptedPool(outcomes=[asyncio.TimeoutError()])
    manager, _ = _manager(monkeypatch, pool)

    with pytest.raises(StorageOperationError, match="timed out"):
        await manager.fetch("SELECT pg_sleep(60)", timeout=0.01)

    assert len(pool.conn.calls) == 1


# ── transactions ────────────────────────────────────────────────

async def test_transaction_retries_only_getting_the_connection(monkeypatch):
    broken = ScriptedPool(acquire_errors=[ConnectionRefusedError("down")])
    healthy = ScriptedPool()
    manager, _ = _manager(monkeypatch, broken, healthy)
    ran = []

    async with manager.transaction() as conn:
        ran.append(await conn.execute("INSERT INTO t VALUES (1)"))

    assert broken.terminated
    assert ran == ["OK"]


async def test_transaction_never_retries_once_the_block_started(monkeypatch):
    pool = ScriptedPool(outcomes=[LOST])
    manager, factory = _manager(monkeypatch, pool)
    attempts = []

    with pytest.raises(StorageOperationError):
        async with manager.transaction() as conn:
            attempts.append(1)
            await conn.execute("INSERT INTO t VALUES (1)")

    assert attempts == [1]
    assert len(factory.calls) == 1


async def test_transaction_gives_up_if_no_connection_after_one_retry(monkeypatch):
    pools = [ScriptedPool(acquire_errors=[ConnectionRefusedError("down")]) for _ in range(2)]
    manager, _ = _manager(monkeypatch, *pools)

    with pytest.raises(StorageConnectionError, match="could not get a connection"):
        async with manager.transaction():
            pytest.fail("block must not run without a connection")


# ── circuit breaker: stop hammering a database that is down ──────────

from storage_verse_avneesh.exceptions import StorageUnavailableError


def _down_manager(monkeypatch, **config):
    attempts = []

    async def refused(**kwargs):
        attempts.append(1)
        raise ConnectionRefusedError("db is down")

    monkeypatch.setattr(postgres_backend.asyncpg, "create_pool", refused)
    return DatabaseManager(dsn="postgresql://h/db", retry_delay=0, **config), attempts


async def test_breaker_opens_after_repeated_failures_and_stops_touching_the_database(monkeypatch):
    manager, attempts = _down_manager(monkeypatch, breaker_threshold=3)

    for _ in range(3):
        with pytest.raises(StorageConnectionError):
            await manager.fetchval("SELECT 1")
    tried = len(attempts)
    assert tried == 6                       # 3 calls x (try + one retry)

    with pytest.raises(StorageUnavailableError):
        await manager.fetchval("SELECT 1")
    assert len(attempts) == tried           # failed instantly, nothing was attempted


async def test_breaker_closes_again_when_the_database_comes_back(monkeypatch):
    manager, _ = _down_manager(monkeypatch, breaker_threshold=1, breaker_reset=30)
    with pytest.raises(StorageConnectionError):
        await manager.fetchval("SELECT 1")
    with pytest.raises(StorageUnavailableError):
        await manager.fetchval("SELECT 1")

    manager._breaker._opened_at -= 31       # cool-down passes, and the database is back
    monkeypatch.setattr(postgres_backend.asyncpg, "create_pool", PoolFactory(ScriptedPool(outcomes=[1, 1])))
    assert await manager.fetchval("SELECT 1") == 1
    assert await manager.fetchval("SELECT 1") == 1
    assert manager._breaker.state == "closed"


async def test_sql_errors_do_not_trip_the_breaker(monkeypatch):
    bad_sql = asyncpg.UndefinedTableError('relation "nope" does not exist')
    manager, _ = _manager(monkeypatch, ScriptedPool(outcomes=[bad_sql] * 10))
    manager._breaker.failure_threshold = 2
    for _ in range(6):
        with pytest.raises(StorageOperationError):
            await manager.fetchval("SELECT * FROM nope")
    assert manager._breaker.state == "closed"


async def test_transactions_respect_the_breaker(monkeypatch):
    manager, _ = _down_manager(monkeypatch, breaker_threshold=1)
    with pytest.raises(StorageConnectionError):
        async with manager.transaction():
            pass
    with pytest.raises(StorageUnavailableError):
        async with manager.transaction():
            pass


async def test_breaker_can_be_turned_off_for_postgres(monkeypatch):
    manager, attempts = _down_manager(monkeypatch, breaker_threshold=0)
    for _ in range(10):
        with pytest.raises(StorageConnectionError):
            await manager.fetchval("SELECT 1")
    assert len(attempts) == 20
