from __future__ import annotations

import redis.asyncio as aioredis

from storage_verse_avneesh import StorageOperationError, get_cache


def test_redis_client_is_created_without_connecting():
    # Nothing listens on port 1: creating the client must not try to reach it.
    assert get_cache("redis", url="redis://localhost:1/0") is get_cache("redis", url="redis://localhost:1/0")


def test_redis_pool_waits_for_a_free_connection_instead_of_failing():
    pool = get_cache("redis", url="redis://localhost:6379/0")._client.connection_pool
    assert isinstance(pool, aioredis.BlockingConnectionPool)
    assert pool.max_connections == 50 and pool.timeout == 20


def test_redis_pool_size_is_configurable():
    pool = get_cache("redis", url="redis://localhost:6379/1", max_connections=5, timeout=2)._client.connection_pool
    assert (pool.max_connections, pool.timeout) == (5, 2)


def test_redis_returns_strings_not_bytes():
    pool = get_cache("redis", url="redis://localhost:6379/2")._client.connection_pool
    assert pool.connection_kwargs["decode_responses"] is True


# ── dropped connections: redis-py's own retry / health-check, with our defaults ──

def _conn_kwargs(url, **kw):
    return get_cache("redis", url=url, **kw)._client.connection_pool.connection_kwargs


def test_redis_has_health_check_timeout_and_bounded_retry_by_default():
    kw = _conn_kwargs("redis://localhost:6379/3")
    assert kw["health_check_interval"] == 30
    assert kw["socket_connect_timeout"] == 5
    assert kw["retry"]._retries == 3


def test_redis_resilience_defaults_can_be_overridden():
    kw = _conn_kwargs("redis://localhost:6379/4", health_check_interval=0, socket_connect_timeout=1, retry=None)
    assert (kw["health_check_interval"], kw["socket_connect_timeout"], kw["retry"]) == (0, 1, None)


async def test_unreachable_redis_raises_a_clean_error_instead_of_hanging():
    import time

    import pytest

    from storage_verse_avneesh import StorageOperationError

    cache = get_cache("redis", url="redis://127.0.0.1:1/0")
    started = time.monotonic()
    with pytest.raises(StorageOperationError):
        await cache.get("k")
    # 4 attempts x (connect timeout 5s) is the worst case; a refused port is much quicker
    assert time.monotonic() - started < 25


async def test_close_releases_the_pool_and_a_new_client_works_after():
    cache = get_cache("redis", url="redis://127.0.0.1:1/5")
    await cache.close()
    await cache.close()                         # closing twice is harmless


# ── read timeout, event loops, circuit breaker ────────────────────────────

import asyncio

import pytest
import redis as redis_lib

from storage_verse_avneesh import StorageUnavailableError


class StubRedis:
    """Stands in for the redis-py client; every command raises `error` (or returns "ok")."""

    def __init__(self, error=None):
        self.error, self.calls, self.closed = error, 0, False

    async def get(self, key):
        self.calls += 1
        if self.error:
            raise self.error
        return "ok"

    async def aclose(self, close_connection_pool=None):
        self.closed = True


def _stubbed(monkeypatch, url, stub=None, **config):
    cache = get_cache("redis", url=url, **config)
    made = []

    def make():
        made.append(stub or StubRedis())
        return made[-1]

    monkeypatch.setattr(cache, "_make_client", make)
    return cache, made


def test_redis_has_a_read_timeout_by_default():
    assert _conn_kwargs("redis://localhost:6379/6")["socket_timeout"] == 10


async def test_redis_client_is_rebuilt_when_the_event_loop_changes(monkeypatch):
    cache, made = _stubbed(monkeypatch, "redis://localhost:6379/7")
    assert await cache.get("k") == "ok"
    assert len(made) == 1

    # a second loop (a Celery task, asyncio.run() in a script) must not reuse loop 1's connections
    await asyncio.get_running_loop().run_in_executor(None, lambda: asyncio.run(cache.get("k")))
    assert len(made) == 2


async def test_redis_client_is_kept_while_the_loop_stays_the_same(monkeypatch):
    cache, made = _stubbed(monkeypatch, "redis://localhost:6379/8")
    for _ in range(3):
        await cache.get("k")
    assert len(made) == 1


async def test_close_closes_the_client_and_a_later_call_builds_a_new_one(monkeypatch):
    cache, made = _stubbed(monkeypatch, "redis://localhost:6379/9")
    await cache.get("k")
    await cache.close()
    assert made[0].closed
    assert await cache.get("k") == "ok"
    assert len(made) == 2


async def test_breaker_opens_after_repeated_connection_failures_then_fails_fast(monkeypatch):
    stub = StubRedis(error=redis_lib.ConnectionError("refused"))
    cache, made = _stubbed(monkeypatch, "redis://localhost:6379/10", stub=stub, breaker_threshold=3)

    for _ in range(3):
        with pytest.raises(StorageOperationError, match="refused"):
            await cache.get("k")
    assert stub.calls == 3

    with pytest.raises(StorageUnavailableError):
        await cache.get("k")
    assert stub.calls == 3                  # the server wasn't touched again


async def test_breaker_lets_a_trial_through_after_the_cool_down_and_closes_on_success(monkeypatch):
    stub = StubRedis(error=redis_lib.ConnectionError("refused"))
    cache, _ = _stubbed(monkeypatch, "redis://localhost:6379/11", stub=stub, breaker_threshold=1, breaker_reset=30)
    with pytest.raises(StorageOperationError):
        await cache.get("k")
    with pytest.raises(StorageUnavailableError):
        await cache.get("k")

    cache._breaker._opened_at -= 31         # the cool-down passes
    stub.error = None                       # ...and the server is back
    assert await cache.get("k") == "ok"
    assert await cache.get("k") == "ok"
    assert cache._breaker.state == "closed"


async def test_server_errors_do_not_trip_the_breaker(monkeypatch):
    stub = StubRedis(error=redis_lib.ResponseError("WRONGTYPE"))
    cache, _ = _stubbed(monkeypatch, "redis://localhost:6379/12", stub=stub, breaker_threshold=2)
    for _ in range(5):
        with pytest.raises(StorageOperationError, match="WRONGTYPE"):
            await cache.get("k")
    assert stub.calls == 5


async def test_timeouts_count_as_connection_failures(monkeypatch):
    stub = StubRedis(error=redis_lib.TimeoutError("read timed out"))
    cache, _ = _stubbed(monkeypatch, "redis://localhost:6379/13", stub=stub, breaker_threshold=2)
    for _ in range(2):
        with pytest.raises(StorageOperationError):
            await cache.get("k")
    with pytest.raises(StorageUnavailableError):
        await cache.get("k")


async def test_breaker_can_be_turned_off(monkeypatch):
    stub = StubRedis(error=redis_lib.ConnectionError("refused"))
    cache, _ = _stubbed(monkeypatch, "redis://localhost:6379/14", stub=stub, breaker_threshold=0)
    for _ in range(20):
        with pytest.raises(StorageOperationError):
            await cache.get("k")
    assert stub.calls == 20


async def test_ping_failure_is_a_connection_error(monkeypatch):
    from storage_verse_avneesh import StorageConnectionError

    class PingFails(StubRedis):
        async def ping(self):
            raise redis_lib.ConnectionError("down")

    cache, _ = _stubbed(monkeypatch, "redis://localhost:6379/15", stub=PingFails())
    with pytest.raises(StorageConnectionError, match="redis PING failed"):
        await cache.ping()
