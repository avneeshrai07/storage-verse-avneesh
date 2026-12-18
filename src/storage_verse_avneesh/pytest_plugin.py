# src/storage_verse_avneesh/pytest_plugin.py

"""
pytest fixtures for code that uses storage-verse-avneesh. pytest loads this
automatically once the library is installed - nothing to import or configure.

    def test_endpoint(storage_memory_caches):
        # every cache your app created is now an in-memory cache
        ...

    def test_with_a_fake_db(storage_override):
        storage_override(db, FakeDatabase())
        ...

Both undo themselves when the test ends. `override` and `get_cache("memory")`
do the same outside pytest.
"""

from __future__ import annotations

from contextlib import ExitStack
from typing import Any, Callable, Optional

import pytest

from .cache import registry as _cache_registry
from .testing import override


@pytest.fixture
def storage_override():
    """
    Call it as storage_override(client) or storage_override(client, fake) to
    swap a client for the rest of the test (see storage_verse_avneesh.override).
    """
    with ExitStack() as stack:
        def swap(target: Any, replacement: Optional[Any] = None) -> Any:
            return stack.enter_context(override(target, replacement))

        yield swap


@pytest.fixture
def storage_memory_caches():
    """
    Turn every cache client created so far (i.e. everything your
    storage_configs.py made) into a fresh in-memory cache for this test.
    Import your storage_configs before the test runs, or the clients won't
    exist yet. Yields the list of swapped clients.
    """
    with ExitStack() as stack:
        swapped = [stack.enter_context(override(entry.instance)) for entry in _cache_registry.entries()]
        yield swapped
