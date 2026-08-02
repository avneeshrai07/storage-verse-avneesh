from __future__ import annotations

import pytest

from storage_verse_avneesh.factory import get_store, close_all, _INSTANCES
from storage_verse_avneesh.exceptions import BackendNotFoundError


@pytest.fixture(autouse=True)
async def _clear_instances():
    _INSTANCES.clear()
    yield
    await close_all()


def test_get_store_returns_same_instance_for_same_config(fake_backend):
    a = get_store(fake_backend, url="fake://one")
    b = get_store(fake_backend, url="fake://one")
    assert a is b


def test_get_store_returns_different_instance_for_different_config(fake_backend):
    a = get_store(fake_backend, url="fake://one")
    b = get_store(fake_backend, url="fake://two")
    assert a is not b


def test_get_store_raises_for_unknown_backend():
    with pytest.raises(BackendNotFoundError):
        get_store("does-not-exist", url="whatever")


async def test_close_all_clears_cache_and_closes_instances(fake_backend):
    store = get_store(fake_backend, url="fake://one")
    await store.set("k", "v")

    await close_all()

    assert len(_INSTANCES) == 0
    new_store = get_store(fake_backend, url="fake://one")
    assert new_store is not store
    # the new instance shouldn't see the old instance's data
    assert await new_store.get("k") is None
