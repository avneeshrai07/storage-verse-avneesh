# src/storage_verse_avneesh/help.py

from __future__ import annotations

import inspect
import sys
from typing import Any

from .factory import get_store
from .registry import get_constructor, list_backends as _list_backends


def _module_of(constructor: Any):
    return sys.modules[constructor.__module__]


def list_backends() -> list[dict[str, str]]:
    """List every registered backend's name, display name, and category."""
    result = []
    for name in _list_backends():
        constructor = get_constructor(name)
        module = _module_of(constructor)
        result.append({
            "name": name,
            "display_name": getattr(module, "DISPLAY_NAME", name),
            "category": getattr(module, "CATEGORY", "unknown"),
        })
    return result


def backend_info(name: str) -> dict[str, Any]:
    """
    Return what it takes to construct a specific backend via get_store(),
    and what it supports. Cache backends (redis, upstash) expose get/set/...;
    a database backend (postgres) instead exposes a connection-pool manager -
    check `category` and `notes` before assuming a get/set shape.
    """
    constructor = get_constructor(name)  # raises BackendNotFoundError if unknown
    module = _module_of(constructor)
    return {
        "name": name,
        "display_name": getattr(module, "DISPLAY_NAME", name),
        "category": getattr(module, "CATEGORY", "unknown"),
        "description": inspect.getdoc(constructor),
        "supports_pubsub": getattr(module, "SUPPORTS_PUBSUB", False),
        "supports_transactions": getattr(module, "SUPPORTS_TRANSACTIONS", False),
        "notes": getattr(module, "NOTES", None),
    }


def help() -> None:
    """Print every callable this library exposes and what it's for."""
    print("storage_verse_avneesh - available callables")
    print("=" * 60)
    print()

    print("list_backends()")
    print(f"    {inspect.getdoc(list_backends)}")
    print()

    print("backend_info(name)")
    print(f"    {inspect.getdoc(backend_info)}")
    print()

    print("get_store(name, **config)")
    doc = inspect.getdoc(get_store) or "No description available."
    for line in doc.splitlines():
        print(f"    {line}")
    print()

    print(f"See list_backends() for the {len(_list_backends())} registered backend names, "
          f"and backend_info(name) for what each one needs.")
