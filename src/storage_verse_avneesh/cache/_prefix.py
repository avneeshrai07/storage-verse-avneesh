# src/storage_verse_avneesh/cache/_prefix.py

"""
Key prefix: let several projects share one Redis without their keys colliding.

    cache = get_cache("redis", url=REDIS_URL, prefix="myapp:")
    await cache.set("user:1", "A")      # stored in Redis as "myapp:user:1"

Works with every cache backend. Everything you pass as a key is prefixed -
including the keys behind get_or_set and lock() - and nothing else changes.
The prefix is used exactly as given: include the separator yourself.
"""

from __future__ import annotations

from typing import Any, Optional

from storage_verse_avneesh.cache._extras import CacheExtras
from storage_verse_avneesh.exceptions import StorageConfigError


def pop_prefix(config: dict) -> Optional[str]:
    """Take `prefix` out of a backend's config, validating it. None when not given."""
    if "prefix" not in config:
        return None
    prefix = config.pop("prefix")
    if prefix is None:
        return None
    if not isinstance(prefix, str) or not prefix:
        raise StorageConfigError(f"cache prefix must be a non-empty string, got {prefix!r}")
    return prefix


def with_prefix(store: Any, prefix: Optional[str]) -> Any:
    """`store` itself, or a PrefixedCache around it when a prefix was given."""
    return store if prefix is None else PrefixedCache(store, prefix)


class PrefixedCache(CacheExtras):
    def __init__(self, inner: Any, prefix: str):
        self._inner = inner
        self.prefix = prefix

    def __getattr__(self, name: str) -> Any:
        # Backend-specific extras (e.g. the redis client) stay reachable.
        if name == "_inner":
            raise AttributeError(name)
        return getattr(self._inner, name)

    def _k(self, key: str) -> str:
        return self.prefix + key

    async def get(self, key: str) -> Optional[str]:
        return await self._inner.get(self._k(key))

    async def set(self, key: str, value: str, ttl_seconds: Optional[int] = None) -> bool:
        return await self._inner.set(self._k(key), value, ttl_seconds)

    async def delete(self, key: str) -> int:
        return await self._inner.delete(self._k(key))

    async def exists(self, key: str) -> bool:
        return await self._inner.exists(self._k(key))

    async def expire(self, key: str, ttl_seconds: int) -> bool:
        return await self._inner.expire(self._k(key), ttl_seconds)

    async def incr(self, key: str, amount: int = 1) -> int:
        return await self._inner.incr(self._k(key), amount)

    async def ping(self) -> bool:
        return await self._inner.ping()

    async def close(self) -> None:
        await self._inner.close()

    async def rpush(self, key: str, *values: str) -> int:
        return await self._inner.rpush(self._k(key), *values)

    async def ltrim(self, key: str, start: int, stop: int) -> bool:
        return await self._inner.ltrim(self._k(key), start, stop)

    async def lrange(self, key: str, start: int, stop: int) -> list[str]:
        return await self._inner.lrange(self._k(key), start, stop)

    async def set_if_absent(self, key: str, value: str, ttl_seconds: Optional[int] = None) -> bool:
        return await self._inner.set_if_absent(self._k(key), value, ttl_seconds)

    async def delete_if_equals(self, key: str, value: str) -> bool:
        return await self._inner.delete_if_equals(self._k(key), value)
