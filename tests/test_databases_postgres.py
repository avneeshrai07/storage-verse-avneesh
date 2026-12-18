from __future__ import annotations

import asyncio

import pytest

from pg_fakes import PoolFactory, ScriptedPool
from storage_verse_avneesh import (
    BackendNotFoundError,
    SQLDatabase,
    StorageConfigError,
    get_cache,
    get_database,
)
from storage_verse_avneesh.databases.engines.sql.postgres import postgres_backend
from storage_verse_avneesh.databases.engines.sql.postgres.postgres_backend import DatabaseManager

DB_ENV_VARS = ("ENVIRONMENT", "DATABASE_URL", "DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME")


@pytest.fixture(autouse=True)
def _clean_db_env(monkeypatch):
    for var in DB_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


# ── the client ──────────────────────────────────────────────────

def test_get_database_postgres_returns_database_manager():
    assert isinstance(get_database("postgres"), DatabaseManager)


def test_get_database_postgres_is_a_singleton_for_same_config():
    assert get_database("postgres") is get_database("postgres")
    assert get_database("postgres", dsn="postgresql://u:p@h/db") is get_database("postgres", dsn="postgresql://u:p@h/db")


def test_get_database_postgres_rejects_unknown_config():
    with pytest.raises(ValueError, match="unknown config"):
        get_database("postgres", url="postgres://localhost/db")


def test_postgres_is_not_reachable_through_get_cache():
    with pytest.raises(BackendNotFoundError):
        get_cache("postgres")


def test_database_manager_satisfies_sql_protocol():
    assert isinstance(DatabaseManager(), SQLDatabase)


def test_repr_never_contains_password_or_dsn():
    with_dsn = repr(DatabaseManager(dsn="postgresql://admin:hunter2@h/db"))
    with_fields = repr(DatabaseManager(host="h", user="admin", password="hunter2", database="db"))
    assert "hunter2" not in with_dsn and "hunter2" not in with_fields
    assert "admin:" not in with_dsn


@pytest.mark.parametrize("kwargs", [
    {"dsn": "postgresql://h/db", "host": "h"},
    {"dsn": "postgresql://h/db", "user": "u"},
    {"min_size": 5, "max_size": 2},
    {"max_size": 0},
    {"min_size": -1},
])
def test_invalid_config_raises(kwargs):
    with pytest.raises(StorageConfigError):
        DatabaseManager(**kwargs)


# ── two users on the same database ──────────────────────────────

async def test_admin_and_app_users_get_separate_pools(monkeypatch):
    monkeypatch.setenv("DB_HOST", "db.internal")
    monkeypatch.setenv("DB_NAME", "shop")
    factory = PoolFactory(ScriptedPool(), ScriptedPool())
    monkeypatch.setattr(postgres_backend.asyncpg, "create_pool", factory)

    admin = get_database("postgres", user="admin", password="a-secret", alias="admin", max_size=3)
    app = get_database("postgres", user="app", password="b-secret", alias="app", max_size=20)

    assert admin is not app
    assert admin is get_database("postgres", user="admin", password="a-secret", alias="admin", max_size=3)

    pool_a, pool_b = await admin.get_pool(), await app.get_pool()
    assert pool_a is not pool_b
    by_user = {call["user"]: call for call in factory.calls}
    assert by_user["admin"]["password"] == "a-secret" and by_user["admin"]["max_size"] == 3
    assert by_user["app"]["password"] == "b-secret" and by_user["app"]["max_size"] == 20
    assert {c["host"] for c in factory.calls} == {"db.internal"}   # shared setting came from the environment
    assert {c["database"] for c in factory.calls} == {"shop"}


def test_different_users_are_separate_clients_even_without_alias():
    a = get_database("postgres", user="admin", password="x", host="h", database="d")
    b = get_database("postgres", user="app", password="x", host="h", database="d")
    assert a is not b


def test_alias_cannot_be_reused_for_a_different_user():
    get_database("postgres", user="admin", password="x", host="h", database="d", alias="primary")
    with pytest.raises(StorageConfigError, match="alias 'primary'"):
        get_database("postgres", user="app", password="x", host="h", database="d", alias="primary")


# ── how settings are resolved ───────────────────────────────────

def test_dsn_argument_wins_over_environment(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "local_environment")
    monkeypatch.setenv("DATABASE_URL", "postgresql://env/ignored")
    kwargs = DatabaseManager(dsn="postgresql://arg/used")._connect_kwargs()
    assert kwargs == {"dsn": "postgresql://arg/used"}


def test_ssl_argument_is_passed_with_dsn():
    assert DatabaseManager(dsn="postgresql://h/db", ssl="require")._connect_kwargs() == {
        "dsn": "postgresql://h/db", "ssl": "require",
    }


def test_environment_only_local_environment_reads_database_url(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "local_environment")
    monkeypatch.setenv("DATABASE_URL", "postgresql://env/db")
    assert DatabaseManager()._connect_kwargs() == {"dsn": "postgresql://env/db", "ssl": "require"}


def test_environment_only_other_environments_read_db_vars(monkeypatch):
    for var, value in {"DB_HOST": "h", "DB_PORT": "6543", "DB_USER": "u", "DB_PASSWORD": "p", "DB_NAME": "d"}.items():
        monkeypatch.setenv(var, value)
    assert DatabaseManager()._connect_kwargs() == {
        "host": "h", "port": 6543, "user": "u", "password": "p", "database": "d",
    }


def test_arguments_override_environment_field_by_field(monkeypatch):
    for var, value in {"DB_HOST": "env-host", "DB_USER": "env-user", "DB_PASSWORD": "env-pw", "DB_NAME": "env-db"}.items():
        monkeypatch.setenv(var, value)
    kwargs = DatabaseManager(user="arg-user", port=5433)._connect_kwargs()
    assert kwargs == {
        "host": "env-host", "port": 5433, "user": "arg-user", "password": "env-pw", "database": "env-db",
    }


def test_port_defaults_to_5432():
    kwargs = DatabaseManager(host="h", user="u", password="p", database="d")._connect_kwargs()
    assert kwargs["port"] == 5432


def test_missing_field_names_the_argument_and_variable():
    with pytest.raises(RuntimeError, match=r"DB_PASSWORD is not set in env .*pass password="):
        DatabaseManager(host="h", user="u", database="d")._connect_kwargs()


def test_local_environment_without_database_url_raises(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "local_environment")
    with pytest.raises(RuntimeError, match="DATABASE_URL is not set"):
        DatabaseManager()._connect_kwargs()


async def test_get_pool_raises_without_required_env_vars():
    with pytest.raises(RuntimeError, match="not set in env"):
        await DatabaseManager().get_pool()


async def test_pool_settings_reach_asyncpg(monkeypatch):
    factory = PoolFactory(ScriptedPool())
    monkeypatch.setattr(postgres_backend.asyncpg, "create_pool", factory)
    manager = DatabaseManager(
        dsn="postgresql://h/db", min_size=1, max_size=4, statement_cache_size=0,
        connect_timeout=3.0, command_timeout=7.0,
    )
    await manager.get_pool()
    call = factory.calls[0]
    assert (call["min_size"], call["max_size"], call["statement_cache_size"]) == (1, 4, 0)
    assert (call["timeout"], call["command_timeout"]) == (3.0, 7.0)
    assert call["init"] == manager._init_connection_codecs


# ── pool lifecycle ──────────────────────────────────────────────

async def test_get_pool_is_lazy_and_reuses_the_pool_without_querying(monkeypatch):
    factory = PoolFactory(ScriptedPool())
    monkeypatch.setattr(postgres_backend.asyncpg, "create_pool", factory)
    manager = DatabaseManager(dsn="postgresql://h/db")

    assert factory.calls == []                       # creating the manager connected to nothing
    first = await manager.get_pool()
    second = await manager.get_pool()

    assert first is second
    assert len(factory.calls) == 1
    assert first.acquire_count == 0                  # no per-call health-check query


async def test_concurrent_first_calls_create_one_pool(monkeypatch):
    factory = PoolFactory(ScriptedPool())
    monkeypatch.setattr(postgres_backend.asyncpg, "create_pool", factory)
    manager = DatabaseManager(dsn="postgresql://h/db")

    pools = await asyncio.gather(*(manager.get_pool() for _ in range(10)))

    assert len(factory.calls) == 1
    assert len({id(p) for p in pools}) == 1


async def test_pool_from_another_event_loop_is_replaced(monkeypatch):
    old, new = ScriptedPool(), ScriptedPool()
    factory = PoolFactory(old, new)
    monkeypatch.setattr(postgres_backend.asyncpg, "create_pool", factory)
    manager = DatabaseManager(dsn="postgresql://h/db")
    await manager.get_pool()

    other_loop = asyncio.new_event_loop()
    try:
        manager._pool_loop = other_loop              # as if created by an earlier asyncio.run()
        assert await manager.get_pool() is new
    finally:
        other_loop.close()
    assert old.terminated


async def test_close_pool_closes_and_allows_a_fresh_pool_later(monkeypatch):
    first, second = ScriptedPool(), ScriptedPool()
    monkeypatch.setattr(postgres_backend.asyncpg, "create_pool", PoolFactory(first, second))
    manager = DatabaseManager(dsn="postgresql://h/db")
    await manager.get_pool()

    await manager.close()

    assert first.closed
    assert await manager.get_pool() is second


async def test_close_on_manager_with_no_pool_is_a_no_op():
    await DatabaseManager().close()  # should not raise even though no pool was ever created
