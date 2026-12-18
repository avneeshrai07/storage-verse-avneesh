from __future__ import annotations

import pytest

from storage_verse_avneesh import StorageConfigError, get_cache
from storage_verse_avneesh.cache._prefix import PrefixedCache
from storage_verse_avneesh.cache.memory.memory_backend import MemoryStore


@pytest.fixture
def pair():
    inner = MemoryStore()
    return inner, PrefixedCache(inner, "myapp:")


async def test_keys_are_prefixed_in_the_underlying_store(pair):
    inner, cache = pair
    await cache.set("user:1", "A", ttl_seconds=60)
    assert await inner.get("myapp:user:1") == "A"
    assert await inner.get("user:1") is None
    assert await cache.get("user:1") == "A"


async def test_every_key_method_is_prefixed(pair):
    inner, cache = pair
    await cache.set("k", "v")
    assert await cache.exists("k") and await inner.exists("myapp:k")
    assert await cache.expire("k", 30) is True
    assert await cache.incr("n", 2) == 2 and await inner.get("myapp:n") == "2"
    await cache.rpush("l", "a", "b", "c")
    await cache.ltrim("l", -2, -1)
    assert await cache.lrange("l", 0, -1) == ["b", "c"] == await inner.lrange("myapp:l", 0, -1)
    assert await cache.delete("k") == 1 and not await inner.exists("myapp:k")


async def test_two_prefixes_on_one_backend_do_not_collide():
    shared = MemoryStore()
    a, b = PrefixedCache(shared, "a:"), PrefixedCache(shared, "b:")
    await a.set("user", "from-a")
    await b.set("user", "from-b")
    assert await a.get("user") == "from-a" and await b.get("user") == "from-b"
    await a.delete("user")
    assert await b.get("user") == "from-b"


async def test_json_get_or_set_and_locks_use_the_prefix_too(pair):
    inner, cache = pair
    await cache.set_json("cfg", {"a": 1})
    assert await inner.get_json("myapp:cfg") == {"a": 1}

    assert await cache.get_or_set("hot", lambda: "built") == "built"
    assert await inner.get("myapp:hot") == "built"
    assert not await inner.exists("myapp:lock:hot")           # lock key was prefixed, then released

    async with cache.lock("job"):
        assert await inner.exists("myapp:job") is True
        assert await inner.exists("job") is False


async def test_ping_and_close_pass_through_unprefixed(pair):
    _, cache = pair
    assert await cache.ping() is True
    await cache.close()


def test_get_cache_accepts_prefix_for_every_backend():
    mem = get_cache("memory", prefix="x:")
    assert isinstance(mem, PrefixedCache) and mem.prefix == "x:"
    redis = get_cache("redis", url="redis://localhost:6379/0", prefix="x:")
    assert isinstance(redis, PrefixedCache)
    assert redis._client is not None                           # backend attributes stay reachable
    up = get_cache("upstash", url="https://e.upstash.io", token="t", prefix="x:")
    assert isinstance(up, PrefixedCache)


def test_no_prefix_means_no_wrapper():
    assert not isinstance(get_cache("memory", alias="plain"), PrefixedCache)
    assert not isinstance(get_cache("memory", alias="none", prefix=None), PrefixedCache)


@pytest.mark.parametrize("bad", ["", 5, b"x:"])
def test_a_bad_prefix_is_rejected(bad):
    with pytest.raises(StorageConfigError, match="prefix"):
        get_cache("memory", alias="bad", prefix=bad)


def test_same_url_with_different_prefixes_are_different_clients():
    a = get_cache("redis", url="redis://localhost:6379/5", prefix="a:")
    b = get_cache("redis", url="redis://localhost:6379/5", prefix="b:")
    assert a is not b and a is get_cache("redis", url="redis://localhost:6379/5", prefix="a:")


async def test_redis_commands_carry_the_prefix(monkeypatch):
    sent = []

    class Stub:
        async def get(self, key):
            sent.append(key)
            return "v"

    cache = get_cache("redis", url="redis://localhost:6379/6", prefix="app:")
    monkeypatch.setattr(cache._inner, "_make_client", lambda: Stub())
    assert await cache.get("user:1") == "v"
    assert sent == ["app:user:1"]


async def test_override_works_on_a_prefixed_client(pair):
    from storage_verse_avneesh import override

    cache = get_cache("redis", url="redis://127.0.0.1:1/7", prefix="app:")
    with override(cache):
        await cache.set("k", "v")
        assert await cache.get("k") == "v"
    assert isinstance(cache, PrefixedCache)
