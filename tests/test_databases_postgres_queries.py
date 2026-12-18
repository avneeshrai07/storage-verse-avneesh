from __future__ import annotations

import asyncpg
import pytest

from storage_verse_avneesh.databases.engines.sql.postgres.postgres_backend import DatabaseManager
from storage_verse_avneesh.exceptions import StorageOperationError, StorageConnectionError


class _FakeTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False


class _FakeConn:
    def __init__(self, *, fail: bool = False):
        self.calls: list[tuple] = []
        self._fail = fail

    def _maybe_fail(self):
        if self._fail:
            raise asyncpg.PostgresError("simulated postgres failure")

    async def execute(self, query, *args, timeout=None):
        self.calls.append(("execute", query, args))
        self._maybe_fail()
        return "UPDATE 1"

    async def fetch(self, query, *args, timeout=None):
        self.calls.append(("fetch", query, args))
        self._maybe_fail()
        return [{"id": 1}]

    async def fetchrow(self, query, *args, timeout=None):
        self.calls.append(("fetchrow", query, args))
        self._maybe_fail()
        return {"id": 1}

    async def fetchval(self, query, *args, column=0, timeout=None):
        self.calls.append(("fetchval", query, args))
        self._maybe_fail()
        return 42

    def transaction(self):
        return _FakeTransaction()


class _FakeAcquireCtx:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc_info):
        return False


class _FakePool:
    def __init__(self, conn):
        self._conn = conn

    def acquire(self):
        return _FakeAcquireCtx(self._conn)


def _manager_with_fake_pool(monkeypatch, *, fail: bool = False) -> tuple[DatabaseManager, _FakeConn]:
    manager = DatabaseManager()
    conn = _FakeConn(fail=fail)
    pool = _FakePool(conn)

    async def fake_get_pool():
        return pool

    monkeypatch.setattr(manager, "get_pool", fake_get_pool)
    return manager, conn


async def test_execute_delegates_to_connection(monkeypatch):
    manager, conn = _manager_with_fake_pool(monkeypatch)
    result = await manager.execute("UPDATE t SET x = $1", 1)
    assert result == "UPDATE 1"
    assert conn.calls == [("execute", "UPDATE t SET x = $1", (1,))]


async def test_fetch_delegates_to_connection(monkeypatch):
    manager, conn = _manager_with_fake_pool(monkeypatch)
    rows = await manager.fetch("SELECT * FROM t")
    assert rows == [{"id": 1}]


async def test_fetchrow_delegates_to_connection(monkeypatch):
    manager, conn = _manager_with_fake_pool(monkeypatch)
    row = await manager.fetchrow("SELECT * FROM t WHERE id = $1", 1)
    assert row == {"id": 1}


async def test_fetchval_delegates_to_connection(monkeypatch):
    manager, conn = _manager_with_fake_pool(monkeypatch)
    val = await manager.fetchval("SELECT count(*) FROM t")
    assert val == 42


async def test_ping_runs_select_1(monkeypatch):
    manager, conn = _manager_with_fake_pool(monkeypatch)
    conn.fetchval = _return_one
    assert await manager.ping() is True


async def _return_one(query, *args, column=0, timeout=None):
    assert query == "SELECT 1"
    return 1


async def test_transaction_yields_connection_and_commits(monkeypatch):
    manager, conn = _manager_with_fake_pool(monkeypatch)
    async with manager.transaction() as tx_conn:
        assert tx_conn is conn
        await tx_conn.execute("INSERT INTO t VALUES (1)")
    assert ("execute", "INSERT INTO t VALUES (1)", ()) in conn.calls


@pytest.mark.parametrize("method_name,args", [
    ("execute", ("SELECT 1",)),
    ("fetch", ("SELECT 1",)),
    ("fetchrow", ("SELECT 1",)),
    ("fetchval", ("SELECT 1",)),
])
async def test_query_methods_wrap_postgres_errors(monkeypatch, method_name, args):
    manager, _ = _manager_with_fake_pool(monkeypatch, fail=True)
    method = getattr(manager, method_name)
    with pytest.raises(StorageOperationError):
        await method(*args)


async def test_transaction_wraps_postgres_errors_from_the_block(monkeypatch):
    manager, conn = _manager_with_fake_pool(monkeypatch, fail=True)
    with pytest.raises(StorageOperationError):
        async with manager.transaction() as tx_conn:
            await tx_conn.execute("INSERT INTO t VALUES (1)")


async def test_transaction_propagates_non_postgres_errors_unwrapped(monkeypatch):
    manager, conn = _manager_with_fake_pool(monkeypatch)
    with pytest.raises(ValueError, match="business logic error"):
        async with manager.transaction():
            raise ValueError("business logic error")


async def _noop():
    return None


async def test_connect_raises_storage_connection_error_after_retries(monkeypatch):
    manager = DatabaseManager()

    async def always_fails():
        raise ConnectionRefusedError("db is down")

    monkeypatch.setattr(manager, "get_pool", always_fails)
    monkeypatch.setattr(manager, "_ensure_env", _noop)

    with pytest.raises(StorageConnectionError, match="failed after 2 attempts"):
        await manager.connect(max_retries=2, initial_delay=0.01, max_delay=0.01)


async def test_connect_fails_immediately_when_retrying_cannot_help(monkeypatch):
    manager = DatabaseManager()
    attempts = []

    async def wrong_password():
        attempts.append(1)
        raise asyncpg.InvalidPasswordError("password authentication failed")

    monkeypatch.setattr(manager, "get_pool", wrong_password)
    monkeypatch.setattr(manager, "_ensure_env", _noop)

    with pytest.raises(StorageConnectionError, match="could not connect: .*password authentication failed"):
        await manager.connect(max_retries=5, initial_delay=10)

    assert attempts == [1]   # no backoff, no second attempt
