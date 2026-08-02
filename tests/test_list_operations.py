from __future__ import annotations

from storage_verse_avneesh.factory import get_store
from storage_verse_avneesh.protocols import CacheBackend


async def test_rpush_returns_new_length(fake_backend):
    store = get_store(fake_backend, url="fake://test-rpush")
    assert await store.rpush("mylist", "a") == 1
    assert await store.rpush("mylist", "b", "c") == 3


async def test_lrange_returns_pushed_items_in_order(fake_backend):
    store = get_store(fake_backend, url="fake://test-lrange")
    await store.rpush("mylist", "one", "two", "three")
    assert await store.lrange("mylist", 0, -1) == ["one", "two", "three"]


async def test_lrange_respects_bounds(fake_backend):
    store = get_store(fake_backend, url="fake://test-lrange-bounds")
    await store.rpush("mylist", "one", "two", "three", "four")
    assert await store.lrange("mylist", -2, -1) == ["three", "four"]
    assert await store.lrange("mylist", 0, 1) == ["one", "two"]


async def test_ltrim_keeps_only_the_specified_range(fake_backend):
    store = get_store(fake_backend, url="fake://test-ltrim")
    await store.rpush("mylist", "one", "two", "three", "four", "five")
    assert await store.ltrim("mylist", -3, -1) is True
    assert await store.lrange("mylist", 0, -1) == ["three", "four", "five"]


async def test_ltrim_on_missing_key_returns_false(fake_backend):
    store = get_store(fake_backend, url="fake://test-ltrim-missing")
    assert await store.ltrim("nosuchlist", 0, -1) is False


async def test_lrange_on_missing_key_returns_empty_list(fake_backend):
    store = get_store(fake_backend, url="fake://test-lrange-missing")
    assert await store.lrange("nosuchlist", 0, -1) == []


async def test_rolling_window_pattern_matches_intended_use_case(fake_backend):
    # The pattern this was actually added for: a bounded rolling window of
    # recent items -- push, trim to the last N, read back.
    store = get_store(fake_backend, url="fake://test-rolling-window")
    for i in range(5):
        await store.rpush("recent", f"item-{i}")
        await store.ltrim("recent", -3, -1)

    assert await store.lrange("recent", 0, -1) == ["item-2", "item-3", "item-4"]


async def test_fake_backend_still_satisfies_cache_protocol_with_list_ops(fake_backend):
    store = get_store(fake_backend, url="fake://test-protocol-with-lists")
    assert isinstance(store, CacheBackend)
