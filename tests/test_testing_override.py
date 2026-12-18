from __future__ import annotations

import pytest

from storage_verse_avneesh import StorageConfigError, get_cache, get_database, override


async def test_override_swaps_a_cache_for_an_in_memory_one_and_back():
    cache = get_cache("redis", url="redis://127.0.0.1:1/0")
    handle = cache                          # what the app imported from storage_configs
    original_class = type(cache)

    with override(cache):
        assert type(handle).__name__ == "MemoryStore"
        await handle.set("k", "v")
        assert await handle.get("k") == "v"          # no Redis anywhere

    assert type(handle) is original_class
    assert handle is get_cache("redis", url="redis://127.0.0.1:1/0")


async def test_state_written_inside_the_block_does_not_leak_out():
    cache = get_cache("redis", url="redis://127.0.0.1:1/1")
    with override(cache):
        await cache.set("k", "v")
    with override(cache):
        assert await cache.get("k") is None          # a fresh in-memory cache each time


async def test_override_can_use_a_prefilled_replacement():
    from storage_verse_avneesh.cache.memory.memory_backend import MemoryStore

    cache = get_cache("redis", url="redis://127.0.0.1:1/2")
    seeded = MemoryStore()
    await seeded.set("seed", "yes")
    with override(cache, seeded):
        assert await cache.get("seed") == "yes"


async def test_override_restores_on_error():
    cache = get_cache("redis", url="redis://127.0.0.1:1/3")
    with pytest.raises(RuntimeError):
        with override(cache):
            raise RuntimeError("test failed")
    assert type(cache).__name__ == "RedisStore"


async def test_override_a_database_needs_an_explicit_fake():
    db = get_database("postgres", dsn="postgresql://u:p@127.0.0.1:1/db")
    with pytest.raises(StorageConfigError, match="pass the replacement"):
        with override(db):
            pass

    class FakeDb:
        async def fetchval(self, query, *args):
            return 42

    with override(db, FakeDb()):
        assert await db.fetchval("SELECT 1") == 42
    assert type(db).__name__ == "DatabaseManager"
