from __future__ import annotations
import logging
from typing import Optional

import httpx
from upstash_redis.asyncio import Redis as _UpstashClient

from storage_verse_avneesh.cache._base import CacheClient
from storage_verse_avneesh.cache._prefix import pop_prefix, with_prefix
from storage_verse_avneesh.cache._register import register
from storage_verse_avneesh.exceptions import StorageConnectionError

logger = logging.getLogger(__name__)
BACKEND_NAME = "upstash"
DISPLAY_NAME = "Upstash Redis"
SUPPORTS_PUBSUB = False
SUPPORTS_TRANSACTIONS = False
NOTES = (
    "Serverless, HTTP-based Redis-compatible store. No pub/sub and no "
    "multi-command transactions - both need a persistent connection, which "
    "Upstash's REST protocol doesn't provide."
)

_DELETE_IF_EQUALS = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"
)


class UpstashStore(CacheClient):
    """
    Key-value store backed by Upstash's REST Redis API.

    Each command is its own HTTP request, so there is no connection to lose,
    but requests can fail or hang. Defaults (pass any to get_cache('upstash', ...)):

    - rest_retries=3, rest_retry_interval=0.5   a failed request is retried
      after 0.5s (a fixed pause). A write whose response was lost can run twice.
    - operation_timeout=10   an overall limit per command, retries included.
      Upstash's own client has no timeout and would otherwise wait forever.

    Circuit breaker: see RedisStore (breaker_threshold / breaker_reset).
    """

    LABEL = "upstash"

    def __init__(
        self,
        url: str,
        token: str,
        *,
        rest_retries: int = 3,
        rest_retry_interval: float = 0.5,
        operation_timeout: Optional[float] = 10.0,
        breaker_threshold: int = 5,
        breaker_reset: float = 30.0,
        **client_kwargs,
    ):
        super().__init__(
            breaker_threshold=breaker_threshold, breaker_reset=breaker_reset,
            operation_timeout=operation_timeout,
        )
        self._url, self._token = url, token
        self._client_kwargs = dict(rest_retries=rest_retries, rest_retry_interval=rest_retry_interval, **client_kwargs)

    def _make_client(self) -> _UpstashClient:
        return _UpstashClient(url=self._url, token=self._token, **self._client_kwargs)

    def _is_connection_error(self, exc: BaseException) -> bool:
        return isinstance(exc, (httpx.TransportError, OSError))

    async def _close_raw(self, raw: _UpstashClient) -> None:
        await raw.close()

    async def get(self, key: str) -> Optional[str]:
        return await self._call("GET", key, lambda c: c.get(key))

    async def set(self, key: str, value: str, ttl_seconds: Optional[int] = None) -> bool:
        return (await self._call("SET", key, lambda c: c.set(key, value, ex=ttl_seconds))) is not None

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
        return bool(await self._call(
            "DEL-IF", key, lambda c: c.eval(_DELETE_IF_EQUALS, keys=[key], args=[value])
        ))


@register(BACKEND_NAME)
def build_upstash_store(**config):
    """Construct an UpstashStore. Required: url, token (from the Upstash console). Optional: prefix="myapp:" for every key."""
    prefix = pop_prefix(config)
    missing = [k for k in ("url", "token") if k not in config]
    if missing:
        raise ValueError(f"upstash backend requires {missing}, get them from the Upstash console")
    return with_prefix(UpstashStore(**config), prefix)
