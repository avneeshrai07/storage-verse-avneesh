from __future__ import annotations

import pytest

import storage_verse_avneesh  # noqa: F401  -- registers every installed backend
from storage_verse_avneesh.cache import registry as cache_registry
from storage_verse_avneesh.cache._extras import CacheExtras
from storage_verse_avneesh.lifecycle import CATEGORIES

FAKE_BACKEND_NAME = "test-fake-backend"


class FakeStore(CacheExtras):
    """In-memory stand-in for a real cache backend - no network involved."""

    def __init__(self, **config):
        self.config = config
        self.data: dict[str, str] = {}
        self.lists: dict[str, list[str]] = {}
        self.closed = False

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, ttl_seconds=None):
        self.data[key] = value
        return True

    async def delete(self, key):
        deleted = 0
        if self.data.pop(key, None) is not None:
            deleted = 1
        elif self.lists.pop(key, None) is not None:
            deleted = 1
        return deleted

    async def exists(self, key):
        return key in self.data or key in self.lists

    async def expire(self, key, ttl_seconds):
        return key in self.data or key in self.lists

    async def incr(self, key, amount=1):
        self.data[key] = str(int(self.data.get(key, "0")) + amount)
        return int(self.data[key])

    async def ping(self):
        return True

    async def close(self):
        self.closed = True

    async def rpush(self, key, *values):
        self.lists.setdefault(key, []).extend(values)
        return len(self.lists[key])

    async def ltrim(self, key, start, stop):
        items = self.lists.get(key)
        if items is None:
            return False
        # Python slicing is exclusive at the end; Redis LTRIM is inclusive.
        stop_index = None if stop == -1 else stop + 1
        self.lists[key] = items[start:stop_index]
        return True

    async def lrange(self, key, start, stop):
        items = self.lists.get(key, [])
        stop_index = None if stop == -1 else stop + 1
        return items[start:stop_index]

    async def set_if_absent(self, key, value, ttl_seconds=None):
        if key in self.data:
            return False
        self.data[key] = value
        return True

    async def delete_if_equals(self, key, value):
        if self.data.get(key) == value:
            del self.data[key]
            return True
        return False


@pytest.fixture
def fake_backend():
    """Register a network-free fake cache backend for the duration of a test."""

    @cache_registry.register(FAKE_BACKEND_NAME)
    def _build_fake_store(**config):
        return FakeStore(**config)

    yield FAKE_BACKEND_NAME
    cache_registry.unregister(FAKE_BACKEND_NAME)


@pytest.fixture(autouse=True)
async def _isolate_clients():
    """Every test starts and ends with no live clients in any category."""
    for registry in CATEGORIES.values():
        await registry.close_all()
    yield
    for registry in CATEGORIES.values():
        await registry.close_all()
