# src/storage_verse_avneesh/testing.py

"""
Swap a client for a fake in tests, without touching storage_configs.py.

    from storage_verse_avneesh import override
    from myapp.storage_configs import cache, db

    def test_something():
        with override(cache):                 # a fresh in-memory cache
            ...
        with override(db, FakeDatabase()):    # any object with the same methods
            ...

Your code keeps using the very same `cache` / `db` objects it imported; inside
the block they behave like the replacement, and afterwards they are exactly as
they were. Works for any client (cache, database, secrets).
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator, Optional

from .exceptions import StorageConfigError


@contextmanager
def override(target: Any, replacement: Optional[Any] = None) -> Iterator[Any]:
    """
    Make `target` behave like `replacement` for the duration of the block.
    For a cache client, `replacement` defaults to a new in-memory cache; for
    anything else it is required. The replacement's current state is copied
    in, so pre-fill it before the block if a test needs data.
    """
    if replacement is None:
        from .cache import registry as cache_registry
        from .cache.memory.memory_backend import MemoryStore

        if not any(entry.instance is target for entry in cache_registry.entries()):
            raise StorageConfigError(
                "override(): pass the replacement explicitly - only cache clients default to an in-memory one"
            )
        replacement = MemoryStore()

    saved_class, saved_state = target.__class__, dict(target.__dict__)
    try:
        target.__class__ = replacement.__class__
    except TypeError as exc:
        raise StorageConfigError(f"override(): can't swap {type(target).__name__} for {type(replacement).__name__}: {exc}") from exc
    target.__dict__.clear()
    target.__dict__.update(replacement.__dict__)
    try:
        yield target
    finally:
        target.__class__ = saved_class
        target.__dict__.clear()
        target.__dict__.update(saved_state)
