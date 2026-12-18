"""Redis behaviour against a real server (see conftest.py for how to point at one)."""

from __future__ import annotations

import asyncio
import uuid

import pytest
import redis.asyncio as aioredis

import storage_verse_avneesh as sv
from storage_verse_avneesh import get_cache

pytestmark = pytest.mark.integration


@pytest.fixture
async def cache(redis_url):
    return get_cache("redis", url=redis_url)


@pytest.fixture
async def key(cache):
    """Makes unique key names for one test and deletes them afterwards."""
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
    assert await cache.get(k) == "hello"
    assert await cache.exists(k) is True
    assert await cache.delete(k) == 1
    assert await cache.delete(k) == 0
    assert await cache.exists(k) is False


async def test_ttl_expires_the_key(cache, key):
    k = key("short-lived")
    await cache.set(k, "v", ttl_seconds=1)
    assert await cache.get(k) == "v"

    await asyncio.sleep(1.3)

    assert await cache.get(k) is None


async def test_expire_sets_a_ttl_on_an_existing_key(cache, key):
    k = key("later")
    await cache.set(k, "v")
    assert await cache.expire(k, 1) is True
    assert await cache.expire(key("missing"), 1) is False

    await asyncio.sleep(1.3)

    assert await cache.exists(k) is False


async def test_incr_is_atomic_across_concurrent_callers(cache, key):
    k = key("counter")
    await asyncio.gather(*(cache.incr(k) for _ in range(200)))
    assert await cache.get(k) == "200"
    assert await cache.incr(k, amount=-50) == 150


async def test_rolling_window_with_list_operations(cache, key):
    k = key("recent")
    for i in range(5):
        await cache.rpush(k, f"item-{i}")
        await cache.ltrim(k, -3, -1)

    assert await cache.lrange(k, 0, -1) == ["item-2", "item-3", "item-4"]
    assert await cache.rpush(k, "a", "b") == 5
    assert await cache.lrange(key("never-written"), 0, -1) == []


async def test_ping_and_health(cache):
    assert await cache.ping() is True

    report = await sv.health()

    assert report["ok"] is True
    (check,) = report["checks"]
    assert (check["category"], check["backend"]) == ("cache", "redis")


async def test_two_aliases_are_independent_clients_on_one_server(redis_url, key):
    sessions = get_cache("redis", url=redis_url, alias="sessions")
    limits = get_cache("redis", url=redis_url, alias="limits")
    k = key("shared")

    await sessions.set(k, "from-sessions")

    assert sessions is not limits
    assert await limits.get(k) == "from-sessions"      # same server, two pools


async def test_survives_the_server_dropping_connections(cache, key, redis_url):
    k = key("persisted")
    await cache.set(k, "still-here")
    killer = aioredis.from_url(redis_url)
    try:
        try:
            await killer.execute_command("CLIENT", "KILL", "TYPE", "normal", "SKIPME", "yes")
        except aioredis.ResponseError as exc:
            pytest.skip(f"this server can't kill client connections: {exc}")
    finally:
        await killer.aclose()

    assert await cache.get(k) == "still-here"
    assert await cache.incr(key("after-kill")) == 1


async def test_close_all_then_new_client_works(redis_url, key):
    first = get_cache("redis", url=redis_url)
    k = key("reopened")
    await first.set(k, "1")

    await sv.close_all()
    second = get_cache("redis", url=redis_url)

    assert second is not first
    assert await second.get(k) == "1"
    await second.delete(k)
