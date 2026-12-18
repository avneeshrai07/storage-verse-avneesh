from __future__ import annotations

import pytest

from storage_verse_avneesh import SQLDatabase, get_database
from storage_verse_avneesh.databases.engines.sql.postgres.postgres_backend import DatabaseManager


def test_get_database_postgres_returns_database_manager():
    assert isinstance(get_database("postgres"), DatabaseManager)


def test_get_database_postgres_is_a_singleton():
    assert get_database("postgres") is get_database("postgres")


def test_get_database_postgres_rejects_config_kwargs():
    with pytest.raises(ValueError, match="takes no config kwargs"):
        get_database("postgres", url="postgres://localhost/db")


def test_postgres_is_not_reachable_through_get_cache():
    from storage_verse_avneesh import BackendNotFoundError, get_cache

    with pytest.raises(BackendNotFoundError):
        get_cache("postgres")


def test_database_manager_satisfies_sql_protocol():
    assert isinstance(DatabaseManager(), SQLDatabase)


async def test_get_pool_raises_without_required_env_vars(monkeypatch):
    for var in ("ENVIRONMENT", "DB_HOST", "DB_USER", "DB_PASSWORD", "DB_NAME"):
        monkeypatch.delenv(var, raising=False)

    manager = DatabaseManager()
    with pytest.raises(RuntimeError, match="not set in env"):
        await manager.get_pool()


async def test_close_on_manager_with_no_pool_is_a_no_op():
    manager = DatabaseManager()
    await manager.close()  # should not raise even though no pool was ever created
