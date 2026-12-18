from __future__ import annotations

import time
from typing import Callable, Optional

from storage_verse_avneesh.cache._extras import CacheExtras
from storage_verse_avneesh.cache._prefix import pop_prefix, with_prefix
from storage_verse_avneesh.cache._register import register
from storage_verse_avneesh.exceptions import StorageOperationError

BACKEND_NAME = "memory"
DISPLAY_NAME = "In-memory"
SUPPORTS_PUBSUB = False
SUPPORTS_TRANSACTIONS = False
NOTES = (
    "A real cache that lives in this process: same methods, TTLs and list "
    "operations as redis, no server needed. For unit tests and local "
    "development. Not shared between processes and lost on exit."
)


class MemoryStore(CacheExtras):
    """Dict-backed cache with TTLs. Takes no configuration (an optional `clock` is for tests)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._data: dict[str, str] = {}
        self._lists: dict[str, list[str]] = {}
        self._expires: dict[str, float] = {}

    # -- expiry -----------------------------------------------------------

    def _alive(self, key: str) -> bool:
        deadline = self._expires.get(key)
        if deadline is not None and self._clock() >= deadline:
            self._data.pop(key, None)
            self._lists.pop(key, None)
            del self._expires[key]
            return False
        return key in self._data or key in self._lists

    def _set_ttl(self, key: str, ttl_seconds: Optional[int]) -> None:
        if ttl_seconds is None:
            self._expires.pop(key, None)
        else:
            self._expires[key] = self._clock() + ttl_seconds

    # -- CacheBackend ---------------------------------------------------------

    async def get(self, key: str) -> Optional[str]:
        return self._data.get(key) if self._alive(key) else None

    async def set(self, key: str, value: str, ttl_seconds: Optional[int] = None) -> bool:
        self._alive(key)
        self._lists.pop(key, None)
        self._data[key] = value
        self._set_ttl(key, ttl_seconds)
        return True

    async def delete(self, key: str) -> int:
        existed = self._alive(key)
        self._data.pop(key, None)
        self._lists.pop(key, None)
        self._expires.pop(key, None)
        return int(existed)

    async def exists(self, key: str) -> bool:
        return self._alive(key)

    async def expire(self, key: str, ttl_seconds: int) -> bool:
        if not self._alive(key):
            return False
        self._set_ttl(key, ttl_seconds)
        return True

    async def incr(self, key: str, amount: int = 1) -> int:
        current = self._data.get(key) if self._alive(key) else "0"
        try:
            value = int(current) + amount
        except (TypeError, ValueError):
            raise StorageOperationError(f"memory INCR {key!r} failed: value is not an integer") from None
        self._data[key] = str(value)
        return value

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        pass

    async def rpush(self, key: str, *values: str) -> int:
        self._alive(key)
        items = self._lists.setdefault(key, [])
        items.extend(values)
        return len(items)

    async def ltrim(self, key: str, start: int, stop: int) -> bool:
        if not self._alive(key) or key not in self._lists:
            return True                      # like Redis: trimming a missing list is a no-op
        items = self._lists[key]
        length = len(items)
        start = max(start + length, 0) if start < 0 else start
        stop = stop + length if stop < 0 else stop
        kept = items[start:stop + 1]         # Redis ranges include the end
        if kept:
            self._lists[key] = kept
        else:
            del self._lists[key]
            self._expires.pop(key, None)
        return True

    async def lrange(self, key: str, start: int, stop: int) -> list[str]:
        if not self._alive(key) or key not in self._lists:
            return []
        items = self._lists[key]
        length = len(items)
        start = max(start + length, 0) if start < 0 else start
        stop = stop + length if stop < 0 else stop
        return items[start:stop + 1]

    # -- primitives for locks --------------------------------------------------

    async def set_if_absent(self, key: str, value: str, ttl_seconds: Optional[int] = None) -> bool:
        if self._alive(key):
            return False
        return await self.set(key, value, ttl_seconds)

    async def delete_if_equals(self, key: str, value: str) -> bool:
        if self._alive(key) and self._data.get(key) == value:
            await self.delete(key)
            return True
        return False


@register(BACKEND_NAME)
def build_memory_store(**config):
    """Construct a MemoryStore. Only option: prefix="myapp:" (useful to mirror a prefixed redis in tests)."""
    prefix = pop_prefix(config)
    if config:
        raise ValueError(f"memory backend takes no configuration, got {sorted(config)}")
    return with_prefix(MemoryStore(), prefix)
