"""Upstash against a real database (set TEST_UPSTASH_URL and TEST_UPSTASH_TOKEN; skipped otherwise)."""

from __future__ import annotations

import asyncio
import os
import time
import uuid

import pytest

import storage_verse_avneesh as sv
from storage_verse_avneesh import StorageError, get_cache

pytestmark = pytest.mark.integration


@pytest.fixture(scope="session")
def creds() -> tuple[str, str]:
    url, token = os.environ.get("TEST_UPSTASH_URL"), os.environ.get("TEST_UPSTASH_TOKEN")
    if url and token:
        return url, token
    if os.environ.get("REQUIRE_UPSTASH"):
        pytest.fail("TEST_UPSTASH_URL / TEST_UPSTASH_TOKEN not set but REQUIRE_UPSTASH is")
    pytest.skip("TEST_UPSTASH_URL / TEST_UPSTASH_TOKEN not set")


@pytest.fixture
async def cache(creds):
    return get_cache("upstash", url=creds[0], token=creds[1])


@pytest.fixture
async def key(cache):
    prefix = f"sv-test:{uuid.uuid4().hex[:10]}:"
    used: list[str] = []

    def make(name: str) -> str:
        used.append(prefix + name)
        return prefix + name

    yield make
    for k in used:
        await cache.delete(k)


async def test_set_get_delete_exists(cache, key):
    k = key("greeting")
    assert await cache.get(k) is None
    assert await cache.set(k, "hello") is True
    assert await cache.get(k) == "hello" and await cache.exists(k) is True
    assert await cache.delete(k) == 1
    assert await cache.exists(k) is False


async def test_ttl_expires_the_key(cache, key):
    k = key("ttl")
    await cache.set(k, "v", ttl_seconds=1)
    assert await cache.get(k) == "v"
    await asyncio.sleep(2.2)
    assert await cache.get(k) is None


async def test_incr_is_atomic_across_concurrent_callers(cache, key):
    k = key("counter")
    await asyncio.gather(*(cache.incr(k) for _ in range(40)))
    assert await cache.get(k) == "40"


async def test_rolling_window_with_list_operations(cache, key):
    k = key("recent")
    for i in range(6):
        await cache.rpush(k, str(i))
        await cache.ltrim(k, -3, -1)
    assert await cache.lrange(k, 0, -1) == ["3", "4", "5"]


async def test_json_get_or_set_and_lock(cache, key):
    k = key("user")
    calls = []

    async def loader():
        calls.append(1)
        await asyncio.sleep(0.2)
        return {"name": "A"}

    results = await asyncio.gather(*(cache.get_or_set(k, loader, ttl_seconds=30, json=True) for _ in range(8)))
    assert results == [{"name": "A"}] * 8 and len(calls) == 1
    assert await cache.get_json(k) == {"name": "A"}


async def test_unlock_script_only_deletes_the_holders_value(cache, key):
    k = key("lock")
    assert await cache.set_if_absent(k, "mine", ttl_seconds=10) is True
    assert await cache.set_if_absent(k, "theirs", ttl_seconds=10) is False
    assert await cache.delete_if_equals(k, "theirs") is False
    assert await cache.get(k) == "mine"
    assert await cache.delete_if_equals(k, "mine") is True
    async with cache.lock(key("job"), ttl_seconds=10):
        pass


async def test_ping_health_and_connect_all(cache):
    assert await cache.ping() is True
    await sv.connect_all()
    report = await sv.health()
    assert any(c["backend"] == "upstash" and c["ok"] for c in report["checks"])


async def test_close_then_the_same_client_works_again(cache, key):
    k = key("again")
    await cache.set(k, "1")
    await cache.close()
    assert await cache.get(k) == "1"


async def test_works_from_a_second_event_loop(cache, key):
    k = key("loops")
    await cache.set(k, "from-loop-1")
    from_other_loop = await asyncio.get_running_loop().run_in_executor(None, lambda: asyncio.run(cache.get(k)))
    assert from_other_loop == "from-loop-1"
    assert await cache.get(k) == "from-loop-1"          # and back on the first loop


async def test_a_wrong_token_fails_with_a_clean_error_and_quickly(creds):
    bad = get_cache("upstash", url=creds[0], token="not-the-token", alias="bad-token")
    started = time.monotonic()
    with pytest.raises(StorageError):
        await bad.get("anything")
    assert time.monotonic() - started < 15


async def test_prefix_keeps_two_projects_apart_on_one_database(creds):
    tag = uuid.uuid4().hex[:8]
    a = get_cache("upstash", url=creds[0], token=creds[1], prefix=f"sv-test:{tag}:a:", alias="proj-a")
    b = get_cache("upstash", url=creds[0], token=creds[1], prefix=f"sv-test:{tag}:b:", alias="proj-b")
    raw = get_cache("upstash", url=creds[0], token=creds[1], alias="raw")
    try:
        await a.set("user", "from-a")
        await b.set("user", "from-b")
        assert await a.get("user") == "from-a" and await b.get("user") == "from-b"
        assert await raw.get(f"sv-test:{tag}:a:user") == "from-a"            # what is really stored
        assert await a.get_or_set("hot", lambda: "built", ttl_seconds=30) == "built"
        async with a.lock("job", ttl_seconds=10):
            assert await raw.exists(f"sv-test:{tag}:a:job") is True
    finally:
        for k in ("user", "hot"):
            await raw.delete(f"sv-test:{tag}:a:{k}")
        await raw.delete(f"sv-test:{tag}:b:user")
