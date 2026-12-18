from __future__ import annotations

import redis.asyncio as aioredis

from storage_verse_avneesh import get_cache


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
