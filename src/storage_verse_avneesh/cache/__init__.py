# src/storage_verse_avneesh/cache/__init__.py

"""
Cache category - single entry point: get_cache().

    cache = get_cache("redis", url=REDIS_URL)
    cache = get_cache("upstash", url=UPSTASH_URL, token=UPSTASH_TOKEN)
    cache = get_cache("memory")        # in-process; no server, for tests and local runs
"""

from __future__ import annotations

from typing import Any, Literal, Optional, Union

from ._register import registry
from .protocols import CacheBackend

# backend name -> (module, pip extra). A backend whose dependency isn't
# installed is skipped here and explains how to install it when requested.
_BACKENDS = {
    "redis": (".redis.redis_backend", "redis"),
    "upstash": (".upstash.upstash_backend", "upstash"),
    "memory": (".memory.memory_backend", "memory"),
}
registry.load(_BACKENDS, package=__name__)


# Known names autocomplete in editors; any other string is still accepted (custom backends).
CacheName = Union[Literal["redis", "upstash", "memory"], str]


def get_cache(name: CacheName, *, alias: Optional[str] = None, **config: Any) -> CacheBackend:
    """
    Return the cache client for `name` + config, creating it on first use.

    Call it once (e.g. in your storage_configs.py) and import the result
    anywhere: no connection is opened until the first awaited call, and
    every later call with the same arguments returns the same client.

        redis:   get_cache("redis", url="redis://localhost:6379/0")
        upstash: get_cache("upstash", url=..., token=...)
        memory:  get_cache("memory")

    Pass alias="..." for a separate client even when config is identical, and
    prefix="myapp:" to prefix every key (several projects can then share one Redis).
    """
    return registry.get(name, alias=alias, **config)


__all__ = ["get_cache", "CacheBackend", "registry"]
