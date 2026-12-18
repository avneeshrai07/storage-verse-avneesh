from __future__ import annotations
import logging
from typing import Optional

from upstash_redis.asyncio import Redis as _UpstashClient

from storage_verse_avneesh.cache._register import register
from storage_verse_avneesh.exceptions import StorageConnectionError, StorageOperationError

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


class UpstashStore:
    """Key-value store backed by Upstash's REST Redis API."""

    def __init__(self, url: str, token: str):
        self._client = _UpstashClient(url=url, token=token)

    async def get(self, key: str) -> Optional[str]:
        try:
            return await self._client.get(key)
        except Exception as exc:
            raise StorageOperationError(f"upstash GET {key!r} failed: {exc}") from exc

    async def set(self, key: str, value: str, ttl_seconds: Optional[int] = None) -> bool:
        try:
            result = await self._client.set(key, value, ex=ttl_seconds)
            return result is not None
        except Exception as exc:
            raise StorageOperationError(f"upstash SET {key!r} failed: {exc}") from exc

    async def delete(self, key: str) -> int:
        try:
            return await self._client.delete(key)
        except Exception as exc:
            raise StorageOperationError(f"upstash DELETE {key!r} failed: {exc}") from exc

    async def exists(self, key: str) -> bool:
        try:
            return bool(await self._client.exists(key))
        except Exception as exc:
            raise StorageOperationError(f"upstash EXISTS {key!r} failed: {exc}") from exc

    async def expire(self, key: str, ttl_seconds: int) -> bool:
        try:
            return bool(await self._client.expire(key, ttl_seconds))
        except Exception as exc:
            raise StorageOperationError(f"upstash EXPIRE {key!r} failed: {exc}") from exc

    async def incr(self, key: str, amount: int = 1) -> int:
        try:
            return await self._client.incrby(key, amount)
        except Exception as exc:
            raise StorageOperationError(f"upstash INCR {key!r} failed: {exc}") from exc

    async def ping(self) -> bool:
        try:
            response = await self._client.ping()
            return bool(response)
        except Exception as exc:
            raise StorageConnectionError(f"upstash PING failed: {exc}") from exc

    async def close(self) -> None:
        # REST-based client - no persistent connection to close, but keep
        # the method so every backend can be treated uniformly by callers.
        pass

    async def rpush(self, key: str, *values: str) -> int:
        try:
            return await self._client.rpush(key, *values)
        except Exception as exc:
            raise StorageOperationError(f"upstash RPUSH {key!r} failed: {exc}") from exc

    async def ltrim(self, key: str, start: int, stop: int) -> bool:
        try:
            return bool(await self._client.ltrim(key, start, stop))
        except Exception as exc:
            raise StorageOperationError(f"upstash LTRIM {key!r} failed: {exc}") from exc

    async def lrange(self, key: str, start: int, stop: int) -> list[str]:
        try:
            return await self._client.lrange(key, start, stop)
        except Exception as exc:
            raise StorageOperationError(f"upstash LRANGE {key!r} failed: {exc}") from exc


@register(BACKEND_NAME)
def build_upstash_store(**config) -> UpstashStore:
    """Construct an UpstashStore. Required: url, token (from the Upstash console)."""
    missing = [k for k in ("url", "token") if k not in config]
    if missing:
        raise ValueError(f"upstash backend requires {missing}, get them from the Upstash console")
    return UpstashStore(**config)
