from __future__ import annotations
import logging
from typing import Optional

import redis.asyncio as redis

from storage_verse_avneesh.cache._register import register
from storage_verse_avneesh.exceptions import StorageConnectionError, StorageOperationError

logger = logging.getLogger(__name__)
BACKEND_NAME = "redis"
DISPLAY_NAME = "Redis"
SUPPORTS_PUBSUB = True
SUPPORTS_TRANSACTIONS = True
NOTES = "Standard Redis (self-hosted or managed), connected over a pooled TCP connection."


class RedisStore:
    """
    Key-value store backed by a Redis server, reachable at `url`.

    Uses a blocking pool (max_connections=50 by default, override with
    max_connections=...): when every connection is busy a caller waits for
    one (up to `timeout`, default 20s) instead of failing. redis-py's
    default pool raises "Too many connections" past 100 simultaneous calls.
    """

    def __init__(self, url: str, **client_kwargs):
        pool = redis.BlockingConnectionPool.from_url(url, decode_responses=True, **client_kwargs)
        self._client = redis.Redis(connection_pool=pool, auto_close_connection_pool=True)

    async def get(self, key: str) -> Optional[str]:
        try:
            return await self._client.get(key)
        except redis.RedisError as exc:
            raise StorageOperationError(f"redis GET {key!r} failed: {exc}") from exc

    async def set(self, key: str, value: str, ttl_seconds: Optional[int] = None) -> bool:
        try:
            return bool(await self._client.set(key, value, ex=ttl_seconds))
        except redis.RedisError as exc:
            raise StorageOperationError(f"redis SET {key!r} failed: {exc}") from exc

    async def delete(self, key: str) -> int:
        try:
            return await self._client.delete(key)
        except redis.RedisError as exc:
            raise StorageOperationError(f"redis DELETE {key!r} failed: {exc}") from exc

    async def exists(self, key: str) -> bool:
        try:
            return bool(await self._client.exists(key))
        except redis.RedisError as exc:
            raise StorageOperationError(f"redis EXISTS {key!r} failed: {exc}") from exc

    async def expire(self, key: str, ttl_seconds: int) -> bool:
        try:
            return bool(await self._client.expire(key, ttl_seconds))
        except redis.RedisError as exc:
            raise StorageOperationError(f"redis EXPIRE {key!r} failed: {exc}") from exc

    async def incr(self, key: str, amount: int = 1) -> int:
        try:
            return await self._client.incrby(key, amount)
        except redis.RedisError as exc:
            raise StorageOperationError(f"redis INCR {key!r} failed: {exc}") from exc

    async def ping(self) -> bool:
        try:
            return await self._client.ping()
        except redis.RedisError as exc:
            raise StorageConnectionError(f"redis PING failed: {exc}") from exc

    async def close(self) -> None:
        await self._client.aclose()

    async def rpush(self, key: str, *values: str) -> int:
        try:
            return await self._client.rpush(key, *values)
        except redis.RedisError as exc:
            raise StorageOperationError(f"redis RPUSH {key!r} failed: {exc}") from exc

    async def ltrim(self, key: str, start: int, stop: int) -> bool:
        try:
            return bool(await self._client.ltrim(key, start, stop))
        except redis.RedisError as exc:
            raise StorageOperationError(f"redis LTRIM {key!r} failed: {exc}") from exc

    async def lrange(self, key: str, start: int, stop: int) -> list[str]:
        try:
            return await self._client.lrange(key, start, stop)
        except redis.RedisError as exc:
            raise StorageOperationError(f"redis LRANGE {key!r} failed: {exc}") from exc


@register(BACKEND_NAME)
def build_redis_store(**config) -> RedisStore:
    """Construct a RedisStore. Required: url (e.g. redis://localhost:6379/0)."""
    if "url" not in config:
        raise ValueError("redis backend requires a 'url' argument, e.g. redis://localhost:6379/0")
    return RedisStore(**config)
