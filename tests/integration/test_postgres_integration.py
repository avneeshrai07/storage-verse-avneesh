"""Postgres behaviour against a real server (see conftest.py for how to point at one)."""

from __future__ import annotations

import asyncio
import datetime
import time
import uuid
from dataclasses import dataclass
from urllib.parse import urlparse

import pytest

import storage_verse_avneesh as sv
from storage_verse_avneesh import StorageConnectionError, StorageOperationError, get_database

pytestmark = pytest.mark.integration


@dataclass(frozen=True)
class Role:
    name: str
    password: str


def _app_client(pg_dsn: str, role: Role, *, password: str | None = None, alias: str = "app", **settings):
    url = urlparse(pg_dsn)
    return get_database(
        "postgres",
        host=url.hostname, port=url.port or 5432, database=url.path.lstrip("/") or "postgres",
        user=role.name, password=password or role.password,
        alias=alias, **settings,
    )


@pytest.fixture
async def admin(pg_dsn):
    return get_database("postgres", dsn=pg_dsn, alias="admin", max_size=4)


@pytest.fixture
async def schema(admin):
    name = f"sv_test_{uuid.uuid4().hex[:10]}"
    await admin.execute(f'CREATE SCHEMA "{name}"')
    yield name
    await admin.execute(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')


@pytest.fixture
async def app_role(admin, schema):
    """A limited login role - the 'normal user' next to the admin."""
    role = Role(name=f"sv_app_{uuid.uuid4().hex[:10]}", password=uuid.uuid4().hex)
    await admin.execute(f"CREATE ROLE \"{role.name}\" LOGIN PASSWORD '{role.password}'")
    await admin.execute(f'GRANT USAGE ON SCHEMA "{schema}" TO "{role.name}"')
    yield role
    await _drop_sessions(admin, role)
    # The role owns nothing; its only privileges are grants inside the test schema. Dropping the
    # schema removes them (DROP OWNED BY would need superuser rights on managed servers like Neon).
    await admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
    await admin.execute(f'DROP ROLE "{role.name}"')


@pytest.fixture
async def app(pg_dsn, app_role):
    return _app_client(pg_dsn, app_role, min_size=1, max_size=3)


async def _drop_sessions(admin, role: Role) -> None:
    """Make the server drop every connection of `role`, like a restart or failover would."""
    await admin.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = $1", role.name
    )


# ── plain queries ───────────────────────────────────────────────

async def test_queries_roundtrip(admin, schema):
    table = f'"{schema}".items'
    assert await admin.execute(f"CREATE TABLE {table} (id int PRIMARY KEY, name text)") == "CREATE TABLE"
    assert await admin.execute(f"INSERT INTO {table} VALUES ($1, $2)", 1, "a") == "INSERT 0 1"
    await admin.execute(f"INSERT INTO {table} VALUES ($1, $2)", 2, "b")

    assert dict(await admin.fetchrow(f"SELECT * FROM {table} WHERE id = $1", 1)) == {"id": 1, "name": "a"}
    assert [r["name"] for r in await admin.fetch(f"SELECT * FROM {table} ORDER BY id")] == ["a", "b"]
    assert await admin.fetchval(f"SELECT count(*) FROM {table}") == 2
    assert await admin.fetchrow(f"SELECT * FROM {table} WHERE id = $1", 99) is None
    assert await admin.ping() is True


async def test_sql_error_is_wrapped_and_the_pool_stays_usable(admin, schema):
    table = f'"{schema}".items'
    await admin.execute(f"CREATE TABLE {table} (id int PRIMARY KEY)")
    await admin.execute(f"INSERT INTO {table} VALUES (1)")

    with pytest.raises(StorageOperationError, match="duplicate key"):
        await admin.execute(f"INSERT INTO {table} VALUES (1)")

    assert await admin.fetchval("SELECT 1") == 1


async def test_date_and_time_codecs_roundtrip(admin, schema):
    # The pool registers custom date/time codecs; microseconds are what broke before.
    table = f'"{schema}".moments'
    await admin.execute(f"CREATE TABLE {table} (d date, t time)")
    moments = [
        (datetime.date(2026, 12, 18), datetime.time(14, 3, 21, 482913)),
        (datetime.date(2000, 1, 1), datetime.time(9, 0, 0)),
    ]
    for d, t in moments:
        await admin.execute(f"INSERT INTO {table} VALUES ($1, $2)", d, t)

    rows = await admin.fetch(f"SELECT d, t FROM {table} ORDER BY d DESC")
    assert [(r["d"], r["t"]) for r in rows] == moments


async def test_transaction_commits_and_rolls_back(admin, schema):
    table = f'"{schema}".items'
    await admin.execute(f"CREATE TABLE {table} (id int PRIMARY KEY)")

    async with admin.transaction() as conn:
        await conn.execute(f"INSERT INTO {table} VALUES (1)")

    with pytest.raises(ValueError):
        async with admin.transaction() as conn:
            await conn.execute(f"INSERT INTO {table} VALUES (2)")
            raise ValueError("business logic error")

    with pytest.raises(StorageOperationError):
        async with admin.transaction() as conn:
            await conn.execute(f"INSERT INTO {table} VALUES (3)")
            await conn.execute(f"INSERT INTO {table} VALUES (1)")   # duplicate key

    assert [r["id"] for r in await admin.fetch(f"SELECT id FROM {table}")] == [1]


# ── one pool, many callers ──────────────────────────────────────

async def test_many_concurrent_queries_share_a_small_pool(admin, app, app_role):
    work = asyncio.ensure_future(asyncio.gather(*(app.fetchval("SELECT pg_sleep(0.05)") for _ in range(40))))
    peak = 0
    while not work.done():
        peak = max(peak, await admin.fetchval(
            "SELECT count(*) FROM pg_stat_activity WHERE usename = $1", app_role.name))
        await asyncio.sleep(0.02)
    await work

    assert 2 <= peak <= 3     # 40 callers, never more than max_size=3 connections


# ── admin and a normal user on the same database ────────────────

async def test_admin_and_app_user_have_separate_pools_and_privileges(admin, app, app_role, schema):
    table = f'"{schema}".items'
    await admin.execute(f"CREATE TABLE {table} (id int PRIMARY KEY)")
    await admin.execute(f'GRANT SELECT, INSERT ON {table} TO "{app_role.name}"')

    assert await app.fetchval("SELECT current_user") == app_role.name
    assert await admin.fetchval("SELECT current_user") != app_role.name
    assert await admin.get_pool() is not await app.get_pool()

    await app.execute(f"INSERT INTO {table} VALUES (1)")
    assert await app.fetchval(f"SELECT count(*) FROM {table}") == 1

    with pytest.raises(StorageOperationError, match="permission denied"):
        await app.execute(f"DELETE FROM {table}")
    with pytest.raises(StorageOperationError, match="permission denied"):
        await app.execute(f'CREATE TABLE "{schema}".nope (id int)')

    await admin.execute(f"DELETE FROM {table}")          # the admin still can


# ── the server drops connections (restart, failover, idle timeout) ──

async def test_reads_survive_the_server_dropping_connections(admin, app, app_role):
    assert await app.fetchval("SELECT 1") == 1           # pool now holds a live connection
    await _drop_sessions(admin, app_role)

    assert await app.fetchval("SELECT 2") == 2           # no sleep: even a race is absorbed


async def test_writes_survive_idle_connections_dropped_by_the_server(admin, app, app_role, schema):
    table = f'"{schema}".items'
    await admin.execute(f"CREATE TABLE {table} (id int PRIMARY KEY)")
    await admin.execute(f'GRANT INSERT, SELECT ON {table} TO "{app_role.name}"')
    await app.fetchval("SELECT 1")
    await _drop_sessions(admin, app_role)
    await asyncio.sleep(0.5)                             # let asyncpg notice the closed sockets

    await app.execute(f"INSERT INTO {table} VALUES (1)")

    assert await admin.fetchval(f"SELECT count(*) FROM {table}") == 1


async def test_a_write_racing_a_dropped_connection_is_never_applied_twice(admin, app, app_role, schema):
    table = f'"{schema}".items'
    await admin.execute(f"CREATE TABLE {table} (id int)")      # no unique key: a duplicate would show
    await admin.execute(f'GRANT INSERT, SELECT ON {table} TO "{app_role.name}"')
    await app.fetchval("SELECT 1")
    await _drop_sessions(admin, app_role)

    try:
        await app.execute(f"INSERT INTO {table} VALUES (1)")   # no sleep: may race the dropped socket
        succeeded = True
    except StorageConnectionError:
        succeeded = False                                      # ambiguous failure: deliberately not retried

    count = await admin.fetchval(f"SELECT count(*) FROM {table}")
    assert count <= 1
    if succeeded:
        assert count == 1


async def test_pool_built_on_a_finished_event_loop_is_replaced(pg_dsn):
    db = get_database("postgres", dsn=pg_dsn, alias="loops")
    await asyncio.to_thread(lambda: asyncio.run(db.fetchval("SELECT 1")))   # e.g. a Celery task / script

    assert await db.fetchval("SELECT 2") == 2            # this loop gets its own pool


# ── startup and health ──────────────────────────────────────────

async def test_connect_all_and_health_report_a_working_database(pg_dsn):
    get_database("postgres", dsn=pg_dsn, alias="main")

    await sv.connect_all()
    report = await sv.health()

    assert report["ok"] is True
    (check,) = report["checks"]
    assert (check["category"], check["backend"], check["alias"]) == ("databases", "postgres", "main")
    assert check["latency_ms"] is not None and check["error"] is None


async def test_wrong_password_fails_fast_at_startup_and_health_reports_it(pg_dsn, app_role):
    _app_client(pg_dsn, app_role, password="not-the-password", alias="bad")

    started = time.perf_counter()
    with pytest.raises(StorageConnectionError, match="password authentication failed"):
        await sv.connect_all()
    assert time.perf_counter() - started < 5             # not 5 retries with backoff

    report = await sv.health()
    checks = {c["alias"]: c for c in report["checks"]}
    assert report["ok"] is False
    assert checks["admin"]["ok"] is True                  # one bad client doesn't mask the good one
    assert "password authentication failed" in checks["bad"]["error"]
