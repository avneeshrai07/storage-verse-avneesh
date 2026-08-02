from __future__ import annotations

from storage_verse_avneesh.factory import get_store
from storage_verse_avneesh.protocols import CacheBackend


async def test_fake_backend_get_set_roundtrip(fake_backend):
    store = get_store(fake_backend, url="fake://test")
    assert await store.get("missing") is None
    assert await store.set("k1", "v1") is True
    assert await store.get("k1") == "v1"


async def test_fake_backend_delete(fake_backend):
    store = get_store(fake_backend, url="fake://test-delete")
    await store.set("k1", "v1")
    assert await store.delete("k1") == 1
    assert await store.delete("k1") == 0


async def test_fake_backend_incr(fake_backend):
    store = get_store(fake_backend, url="fake://test-incr")
    assert await store.incr("counter") == 1
    assert await store.incr("counter", amount=5) == 6


async def test_fake_backend_expire_and_exists(fake_backend):
    store = get_store(fake_backend, url="fake://test-expire")
    await store.set("k1", "v1")
    assert await store.exists("k1") is True
    assert await store.expire("k1", 60) is True
    assert await store.exists("missing") is False


async def test_fake_backend_ping(fake_backend):
    store = get_store(fake_backend, url="fake://test-ping")
    assert await store.ping() is True


async def test_fake_backend_satisfies_cache_protocol(fake_backend):
    store = get_store(fake_backend, url="fake://test-protocol")
    assert isinstance(store, CacheBackend)
