"""The fixtures storage-verse ships. They arrive through the pytest11 entry point once the package is installed."""

from __future__ import annotations

import pytest

from storage_verse_avneesh import get_cache


@pytest.fixture
def app_cache():
    return get_cache("redis", url="redis://127.0.0.1:1/9")      # nothing listens there


async def test_storage_memory_caches_replaces_every_cache_client(app_cache, storage_memory_caches):
    assert app_cache in storage_memory_caches
    await app_cache.set("k", "v")                                # would fail: no Redis on that port
    assert await app_cache.get("k") == "v"


async def test_clients_are_back_to_normal_after_the_test(app_cache):
    assert type(app_cache).__name__ == "RedisStore"


async def test_storage_override_swaps_any_client_and_undoes_itself(app_cache, storage_override):
    class Fake:
        async def get(self, key):
            return "fake"

    storage_override(app_cache, Fake())
    assert await app_cache.get("anything") == "fake"


async def test_storage_override_defaults_to_memory_for_caches(app_cache, storage_override):
    storage_override(app_cache)
    await app_cache.set("a", "1")
    assert await app_cache.get("a") == "1"
