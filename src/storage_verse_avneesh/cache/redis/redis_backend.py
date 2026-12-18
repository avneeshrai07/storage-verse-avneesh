from __future__ import annotations
import asyncio
import logging
from typing import Optional

import redis.asyncio as redis
from redis.asyncio.retry import Retry
from redis.backoff import ExponentialBackoff

from storage_verse_avneesh.cache._base import CacheClient
from storage_verse_avneesh.cache._prefix import pop_prefix, with_prefix
from storage_verse_avneesh.cache._register import register
from storage_verse_avneesh.exceptions import StorageConnectionError

logger = logging.getLogger(__name__)
BACKEND_NAME = "redis"
DISPLAY_NAME = "Redis"
SUPPORTS_PUBSUB = True
SUPPORTS_TRANSACTIONS = True
NOTES = "Standard Redis (self-hosted or managed), connected over a pooled TCP connection."

# Delete a key only if it still holds our value - how a lock is released safely.
_DELETE_IF_EQUALS = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"
)


class RedisStore(CacheClient):
    """
    Key-value store backed by a Redis server, reachable at `url`.

    Uses a blocking pool (max_connections=50 by default, override with
    max_connections=...): when every connection is busy a caller waits for
    one (up to `timeout`, default 20s) instead of failing. redis-py's
    default pool raises "Too many connections" past 100 simultaneous calls.

    Dropped connections are handled by redis-py itself, with these defaults
    (pass any of them to get_cache('redis', ...) to change it):

    - health_check_interval=30   a connection idle for 30s is pinged before
                                 use, so one a server or firewall silently
                                 closed is replaced instead of failing a call
    - socket_connect_timeout=5   don't wait forever on an unreachable host (with the
                                 retries, a call can take up to ~20s to give up)
    - socket_timeout=10          a command that gets no reply in 10s fails
                                 instead of hanging the caller
    - retry=3 attempts           a command that hits a connection error is
                                 retried with 0.1s, 0.2s, 0.4s backoff (redis-py's
                                 own default is 10 attempts)

    A retried command may run twice if the connection drops after the server
    already applied it (INCR, RPUSH). Pass retry=None to turn retries off.

    After breaker_threshold (default 5) connection failures in a row, calls
    fail at once with StorageUnavailableError for breaker_reset seconds
    (default 30) before one trial call is let through. breaker_threshold=0
    turns this off.
    """

    LABEL = "redis"
    WRAPPED = (redis.RedisError, asyncio.TimeoutError)

    def __init__(
        self,
        url: str,
        *,
        breaker_threshold: int = 5,
        breaker_reset: float = 30.0,
        operation_timeout: Optional[float] = None,
        **client_kwargs,
    ):
        super().__init__(
            breaker_threshold=breaker_threshold, breaker_reset=breaker_reset,
            operation_timeout=operation_timeout,
        )
        client_kwargs.setdefault("health_check_interval", 30)
        client_kwargs.setdefault("socket_connect_timeout", 5)
        client_kwargs.setdefault("socket_timeout", 10)
        client_kwargs.setdefault("retry", Retry(ExponentialBackoff(cap=2.0, base=0.1), 3))
        self._url = url
        self._client_kwargs = client_kwargs

    def _make_client(self) -> redis.Redis:
        pool = redis.BlockingConnectionPool.from_url(self._url, decode_responses=True, **self._client_kwargs)
        return redis.Redis(connection_pool=pool)

    def _is_connection_error(self, exc: BaseException) -> bool:
        return isinstance(exc, (redis.ConnectionError, redis.TimeoutError, OSError))

    async def _close_raw(self, raw: redis.Redis) -> None:
        await raw.aclose(close_connection_pool=True)

    async def get(self, key: str) -> Optional[str]:
        return await self._call("GET", key, lambda c: c.get(key))

    async def set(self, key: str, value: str, ttl_seconds: Optional[int] = None) -> bool:
        return bool(await self._call("SET", key, lambda c: c.set(key, value, ex=ttl_seconds)))

    async def delete(self, key: str) -> int:
        return await self._call("DELETE", key, lambda c: c.delete(key))

    async def exists(self, key: str) -> bool:
        return bool(await self._call("EXISTS", key, lambda c: c.exists(key)))

    async def expire(self, key: str, ttl_seconds: int) -> bool:
        return bool(await self._call("EXPIRE", key, lambda c: c.expire(key, ttl_seconds)))

    async def incr(self, key: str, amount: int = 1) -> int:
        return await self._call("INCR", key, lambda c: c.incrby(key, amount))

    async def ping(self) -> bool:
        return bool(await self._call("PING", None, lambda c: c.ping(), error=StorageConnectionError))

    async def rpush(self, key: str, *values: str) -> int:
        return await self._call("RPUSH", key, lambda c: c.rpush(key, *values))

    async def ltrim(self, key: str, start: int, stop: int) -> bool:
        return bool(await self._call("LTRIM", key, lambda c: c.ltrim(key, start, stop)))

    async def lrange(self, key: str, start: int, stop: int) -> list[str]:
        return await self._call("LRANGE", key, lambda c: c.lrange(key, start, stop))

    async def set_if_absent(self, key: str, value: str, ttl_seconds: Optional[int] = None) -> bool:
        """Set `key` only if it doesn't exist yet. True if this call set it."""
        return bool(await self._call("SETNX", key, lambda c: c.set(key, value, nx=True, ex=ttl_seconds)))

    async def delete_if_equals(self, key: str, value: str) -> bool:
        """Delete `key` only if it still holds `value`, atomically. True if it was deleted."""
        return bool(await self._call("DEL-IF", key, lambda c: c.eval(_DELETE_IF_EQUALS, 1, key, value)))


@register(BACKEND_NAME)
def build_redis_store(**config):
    """Construct a RedisStore. Required: url (e.g. redis://localhost:6379/0). Optional: prefix="myapp:" for every key."""
    prefix = pop_prefix(config)
    if "url" not in config:
        raise ValueError("redis backend requires a 'url' argument, e.g. redis://localhost:6379/0")
    return with_prefix(RedisStore(**config), prefix)
