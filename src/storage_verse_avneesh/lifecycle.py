# src/storage_verse_avneesh/lifecycle.py

"""
Process-wide lifecycle across all three categories.

    await connect_all()   # optional, at startup: fail fast on bad config
    await health()        # for a /healthz endpoint
    await close_all()     # at shutdown
"""

from __future__ import annotations

from typing import Any

from ._registry import DEFAULT_HEALTH_TIMEOUT_SECONDS, Registry
from .cache import registry as _cache_registry
from .databases import registry as _databases_registry
from .secrets import registry as _secrets_registry

# Category name -> its registry. Order matters: secrets are warmed up first
# and closed last, since databases may come to depend on them.
CATEGORIES: dict[str, Registry] = {
    "secrets": _secrets_registry,
    "cache": _cache_registry,
    "databases": _databases_registry,
}


async def connect_all() -> None:
    """
    Open every client created so far (via get_cache/get_database/get_secrets)
    now, instead of on first use, so a wrong URL or password fails at app
    startup rather than on the first request. Optional: without it,
    connections open lazily. Raises StorageConnectionError naming every
    client that failed.
    """
    for registry in CATEGORIES.values():
        await registry.connect_all()


async def health(timeout: float = DEFAULT_HEALTH_TIMEOUT_SECONDS) -> dict[str, Any]:
    """
    Ping every client concurrently and report per-client status and latency.
    Never raises: returns {"ok": bool, "checks": [{category, backend, alias,
    ok, latency_ms, error}, ...]}, ready to serve from a /healthz endpoint.
    """
    checks: list[dict[str, Any]] = []
    for registry in CATEGORIES.values():
        checks.extend(await registry.health(timeout=timeout))
    return {"ok": all(check["ok"] for check in checks), "checks": checks}


async def close_all() -> None:
    """Close every client in every category and forget them. Call once on app shutdown."""
    for registry in reversed(list(CATEGORIES.values())):
        await registry.close_all()
