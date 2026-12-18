from __future__ import annotations

import pytest

import storage_verse_avneesh as sv
from storage_verse_avneesh import CacheBackend, StorageOperationError, get_cache
from storage_verse_avneesh.cache.memory.memory_backend import MemoryStore


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def mem(clock):
    return MemoryStore(clock=clock)


def test_memory_is_a_registered_cache_backend():
    cache = get_cache("memory")
    assert isinstance(cache, CacheBackend)
    assert sv.backend_info("memory", category="cache")["display_name"] == "In-memory"


def test_memory_takes_no_configuration():
    with pytest.raises(ValueError, match="no configuration"):
        get_cache("memory", url="redis://x")


async def test_set_get_delete_exists(mem):
    assert await mem.get("k") is None and not await mem.exists("k")
    assert await mem.set("k", "v") is True
    assert await mem.get("k") == "v" and await mem.exists("k")
    assert await mem.delete("k") == 1 and await mem.delete("k") == 0
    assert await mem.get("k") is None


async def test_ttl_expires_the_key(mem, clock):
    await mem.set("k", "v", ttl_seconds=10)
    clock.now = 9
    assert await mem.get("k") == "v"
    clock.now = 10
    assert await mem.get("k") is None and not await mem.exists("k")


async def test_set_without_ttl_clears_an_old_ttl(mem, clock):
    await mem.set("k", "v", ttl_seconds=10)
    await mem.set("k", "v2")
    clock.now = 100
    assert await mem.get("k") == "v2"


async def test_expire_sets_a_ttl_on_an_existing_key_only(mem, clock):
    assert await mem.expire("missing", 5) is False
    await mem.set("k", "v")
    assert await mem.expire("k", 5) is True
    clock.now = 6
    assert await mem.get("k") is None


async def test_incr_counts_and_rejects_non_integers(mem):
    assert await mem.incr("n") == 1
    assert await mem.incr("n", 5) == 6
    await mem.set("s", "abc")
    with pytest.raises(StorageOperationError, match="not an integer"):
        await mem.incr("s")


async def test_list_operations_use_inclusive_redis_ranges(mem):
    assert await mem.rpush("l", "a", "b", "c", "d") == 4
    assert await mem.lrange("l", 0, -1) == ["a", "b", "c", "d"]
    assert await mem.lrange("l", 1, 2) == ["b", "c"]
    assert await mem.lrange("l", -2, -1) == ["c", "d"]
    assert await mem.ltrim("l", -2, -1) is True         # keep the last two: a rolling window
    assert await mem.lrange("l", 0, -1) == ["c", "d"]
    assert await mem.lrange("missing", 0, -1) == []
    assert await mem.ltrim("missing", 0, 1) is True


async def test_rolling_window_pattern(mem):
    for i in range(10):
        await mem.rpush("recent", str(i))
        await mem.ltrim("recent", -3, -1)
    assert await mem.lrange("recent", 0, -1) == ["7", "8", "9"]


async def test_lists_expire_and_deleting_works(mem, clock):
    await mem.rpush("l", "a")
    await mem.expire("l", 5)
    clock.now = 6
    assert await mem.lrange("l", 0, -1) == []
    await mem.rpush("l2", "x")
    assert await mem.delete("l2") == 1


async def test_set_if_absent_and_delete_if_equals(mem, clock):
    assert await mem.set_if_absent("lock", "a", ttl_seconds=5) is True
    assert await mem.set_if_absent("lock", "b", ttl_seconds=5) is False
    assert await mem.delete_if_equals("lock", "b") is False       # not the holder
    assert await mem.get("lock") == "a"
    assert await mem.delete_if_equals("lock", "a") is True
    assert await mem.set_if_absent("lock", "c", ttl_seconds=5) is True
    clock.now = 6
    assert await mem.set_if_absent("lock", "d", ttl_seconds=5) is True   # the old lock expired
