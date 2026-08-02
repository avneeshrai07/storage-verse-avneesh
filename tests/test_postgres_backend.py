from __future__ import annotations

import pytest

from storage_verse_avneesh.factory import get_store, _INSTANCES
from storage_verse_avneesh.backends.database.postgres_backend import DatabaseManager


@pytest.fixture(autouse=True)
def _clear_instances():
    _INSTANCES.clear()
    yield
    _INSTANCES.clear()


def test_get_store_postgres_returns_database_manager():
    manager = get_store("postgres")
    assert isinstance(manager, DatabaseManager)


def test_get_store_postgres_is_a_singleton():
    a = get_store("postgres")
    b = get_store("postgres")
    assert a is b


def test_get_store_postgres_rejects_config_kwargs():
    with pytest.raises(ValueError, match="takes no config kwargs"):
        get_store("postgres", url="postgres://localhost/db")


async def test_get_pool_raises_without_required_env_vars(monkeypatch):
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("DB_HOST", raising=False)
    monkeypatch.delenv("DB_USER", raising=False)
    monkeypatch.delenv("DB_PASSWORD", raising=False)
    monkeypatch.delenv("DB_NAME", raising=False)

    manager = DatabaseManager()
    with pytest.raises(RuntimeError, match="not set in env"):
        await manager.get_pool()


async def test_close_on_manager_with_no_pool_is_a_no_op():
    manager = DatabaseManager()
    await manager.close()  # should not raise even though no pool was ever created
