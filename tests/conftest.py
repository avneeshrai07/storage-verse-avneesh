from __future__ import annotations

import pytest

from storage_verse_avneesh._register import register, _REGISTRY

FAKE_BACKEND_NAME = "test-fake-backend"


class _FakeStore:
    """In-memory stand-in for a real backend — no network involved."""

    def __init__(self, **config):
        self.config = config
        self.data: dict[str, str] = {}
        self.lists: dict[str, list[str]] = {}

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
        pass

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


@pytest.fixture
def fake_backend():
    """Register a network-free fake backend for registry/factory tests."""

    @register(FAKE_BACKEND_NAME)
    def _build_fake_store(**config):
        return _FakeStore(**config)

    yield FAKE_BACKEND_NAME
    _REGISTRY.pop(FAKE_BACKEND_NAME, None)
