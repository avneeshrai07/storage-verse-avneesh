from __future__ import annotations

import pytest

from storage_verse_avneesh._register import register, _REGISTRY

FAKE_BACKEND_NAME = "test-fake-backend"


class _FakeStore:
    """In-memory stand-in for a real backend — no network involved."""

    def __init__(self, **config):
        self.config = config
        self.data: dict[str, str] = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, ttl_seconds=None):
        self.data[key] = value
        return True

    async def delete(self, key):
        return 1 if self.data.pop(key, None) is not None else 0

    async def exists(self, key):
        return key in self.data

    async def expire(self, key, ttl_seconds):
        return key in self.data

    async def incr(self, key, amount=1):
        self.data[key] = str(int(self.data.get(key, "0")) + amount)
        return int(self.data[key])

    async def ping(self):
        return True

    async def close(self):
        pass


@pytest.fixture
def fake_backend():
    """Register a network-free fake backend for registry/factory tests."""

    @register(FAKE_BACKEND_NAME)
    def _build_fake_store(**config):
        return _FakeStore(**config)

    yield FAKE_BACKEND_NAME
    _REGISTRY.pop(FAKE_BACKEND_NAME, None)
