# src/storage_verse_avneesh/cache/_extras.py

"""
Features every cache backend gets for free, built on a few primitives each
backend implements: get, set, set_if_absent and delete_if_equals.

    await cache.set_json("user:1", {"name": "A"}, ttl_seconds=60)
    user = await cache.get_or_set("user:1", load_user, ttl_seconds=60, json=True)
    async with cache.lock("job:42", ttl_seconds=30):
        ...
"""

from __future__ import annotations

import asyncio
import inspect
import json as _json
import logging
import math
import time
import uuid
from typing import Any, Awaitable, Callable, Optional, Union

from storage_verse_avneesh.exceptions import StorageError, StorageLockError

logger = logging.getLogger(__name__)

_MISS = object()


class CacheLock:
    """A lock held in the cache, so it works across processes and servers. Use as `async with`."""

    def __init__(self, store: Any, key: str, ttl_seconds: float, wait: float, retry_interval: float):
        self._store = store
        self._key = key
        self._ttl = max(1, math.ceil(ttl_seconds))
        self._wait = wait
        self._retry_interval = retry_interval
        self._token = uuid.uuid4().hex     # proves the lock is still ours when releasing
        self._held = False

    async def acquire(self) -> None:
        deadline = time.monotonic() + self._wait
        while True:
            if await self._store.set_if_absent(self._key, self._token, self._ttl):
                self._held = True
                return
            if time.monotonic() >= deadline:
                raise StorageLockError(f"could not acquire lock {self._key!r} within {self._wait}s")
            await asyncio.sleep(self._retry_interval)

    async def release(self) -> None:
        """Release the lock if it is still ours (it expires on its own after ttl_seconds)."""
        if not self._held:
            return
        self._held = False
        try:
            await self._store.delete_if_equals(self._key, self._token)
        except StorageError as exc:     # never hide the caller's own exception behind this one
            logger.warning("releasing lock %r failed (it will expire on its own): %s", self._key, exc)

    async def __aenter__(self) -> "CacheLock":
        await self.acquire()
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.release()


class CacheExtras:
    """Mixin: JSON values, get_or_set and locks on top of a backend's primitives."""

    # ── JSON values ─────────────────────────────────────────────

    async def get_json(self, key: str) -> Any:
        """The value stored with set_json(), or None if the key is missing."""
        raw = await self.get(key)
        return None if raw is None else _json.loads(raw)

    async def set_json(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> bool:
        """Store any JSON-serialisable value (dict, list, number, string, ...)."""
        return await self.set(key, _json.dumps(value, separators=(",", ":")), ttl_seconds)

    # ── get_or_set ──────────────────────────────────────────────

    async def get_or_set(
        self,
        key: str,
        loader: Callable[[], Union[Any, Awaitable[Any]]],
        ttl_seconds: Optional[int] = None,
        *,
        json: bool = False,
        lock: bool = True,
        lock_ttl: int = 30,
        lock_wait: float = 10.0,
    ) -> Any:
        """
        Return the cached value, or call `loader()` (sync or async), store the
        result and return it. When a hot key is missing, only one caller runs
        the loader: others in this process wait for it, and with lock=True so
        do callers in other processes (via a cache lock). If the lock can't be
        had within `lock_wait` seconds the loader runs anyway.

        Values are strings unless json=True. A loader returning None is not
        cached when json=False (None can't be stored as a string).
        """
        hit = await self._read(key, json)
        if hit is not _MISS:
            return hit

        flights: dict = self.__dict__.setdefault("_flights", {})
        flight = flights.setdefault(key, [asyncio.Lock(), 0])
        flight[1] += 1
        try:
            async with flight[0]:                       # same process: one loader at a time
                if not lock:
                    return await self._fill(key, loader, ttl_seconds, json)
                distributed = self.lock(f"lock:{key}", ttl_seconds=lock_ttl, wait=lock_wait)
                try:
                    await distributed.acquire()
                except StorageLockError:
                    logger.warning("get_or_set(%r): lock wait expired; loading anyway", key)
                    return await self._fill(key, loader, ttl_seconds, json)
                try:
                    return await self._fill(key, loader, ttl_seconds, json)
                finally:
                    await distributed.release()
        finally:
            flight[1] -= 1
            if flight[1] == 0 and flights.get(key) is flight:
                del flights[key]

    async def _read(self, key: str, json: bool) -> Any:
        raw = await self.get(key)
        if raw is None:
            return _MISS
        return _json.loads(raw) if json else raw

    async def _fill(self, key: str, loader: Callable, ttl_seconds: Optional[int], json: bool) -> Any:
        hit = await self._read(key, json)               # someone may have filled it while we waited
        if hit is not _MISS:
            return hit
        value = loader()
        if inspect.isawaitable(value):
            value = await value
        if json:
            await self.set_json(key, value, ttl_seconds)
        elif value is not None:
            await self.set(key, value, ttl_seconds)
        return value

    # ── locks ───────────────────────────────────────────────────

    def lock(self, key: str, ttl_seconds: float = 30, wait: float = 10.0, retry_interval: float = 0.05) -> CacheLock:
        """
        A lock shared by every process using this cache:

            async with cache.lock("job:42", ttl_seconds=30):
                ...

        The lock frees itself after ttl_seconds if the holder dies. Waits up
        to `wait` seconds for it, then raises StorageLockError.
        """
        return CacheLock(self, key, ttl_seconds, wait, retry_interval)
