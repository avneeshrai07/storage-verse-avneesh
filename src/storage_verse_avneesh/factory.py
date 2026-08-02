# src/storage_verse_avneesh/factory.py

from __future__ import annotations

import inspect
import logging
from typing import Any

from .registry import get_constructor

logger = logging.getLogger(__name__)

# name + config -> already-constructed backend instance. This is what makes
# get_store() safe to call from anywhere in a codebase: the first call
# constructs the client (and its connection pool), every later call with the
# same name+config returns that exact same instance instead of reconnecting.
_INSTANCES: dict[tuple, Any] = {}


def _cache_key(name: str, config: dict[str, Any]) -> tuple:
    # Config values must be hashable (str/int/bool/None) - that's true for
    # every backend here (url, token, host, port, ...). If a future backend
    # needs an unhashable config value, it should accept it separately from
    # get_store()'s cached kwargs rather than breaking this assumption.
    return (name, tuple(sorted(config.items())))


def get_store(name: str, **config: Any) -> Any:
    """
    Return the cached client for `name` + this exact config, constructing
    it on first use. Call this from anywhere in your codebase - you always
    get back the same instance (and its underlying connection pool), never
    a fresh connection per call. Raises BackendNotFoundError for an unknown
    `name`, or whatever the backend's own constructor raises for bad config.
    """
    key = _cache_key(name, config)
    if key not in _INSTANCES:
        constructor = get_constructor(name)
        logger.info("storage-verse | constructing backend | name=%s", name)
        _INSTANCES[key] = constructor(**config)
    return _INSTANCES[key]


async def close_all() -> None:
    """Close every cached backend instance and clear the cache. Call this on app shutdown."""
    for instance in _INSTANCES.values():
        close = getattr(instance, "close", None)
        if close is None:
            continue
        result = close()
        if inspect.isawaitable(result):
            await result
    _INSTANCES.clear()
