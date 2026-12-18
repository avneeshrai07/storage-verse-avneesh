# src/storage_verse_avneesh/help.py

from __future__ import annotations

import inspect
import sys
from typing import Any, Optional

from ._registry import PACKAGE_NAME, Registry
from .cache import get_cache
from .databases import get_database
from .exceptions import BackendNotFoundError
from .lifecycle import CATEGORIES, close_all, connect_all, health
from .secrets import get_secrets


def _registry_for(category: str) -> Registry:
    try:
        return CATEGORIES[category]
    except KeyError:
        raise ValueError(f"Unknown category {category!r}. Categories: {sorted(CATEGORIES)}") from None


def _selected(category: Optional[str]) -> list[Registry]:
    return list(CATEGORIES.values()) if category is None else [_registry_for(category)]


def list_backends(category: Optional[str] = None) -> list[dict[str, Any]]:
    """
    List every backend: name, display name, category, and whether it can be
    used right now. A backend whose optional dependency isn't installed is
    listed with available=False and the pip command that installs it.
    Pass category="cache" / "databases" / "secrets" to filter.
    """
    result: list[dict[str, Any]] = []
    for registry in _selected(category):
        for name in registry.names():
            module = sys.modules[registry.get_constructor(name).__module__]
            result.append({
                "name": name,
                "display_name": getattr(module, "DISPLAY_NAME", name),
                "category": registry.category,
                "available": True,
            })
        for name, extra in registry.unavailable().items():
            result.append({
                "name": name,
                "display_name": name,
                "category": registry.category,
                "available": False,
                "install": f'pip install "{PACKAGE_NAME}[{extra}]"',
            })
    return result


def backend_info(name: str, category: Optional[str] = None) -> dict[str, Any]:
    """
    Return what a backend needs and what it supports: description (what to
    pass when creating it), notes, and capability flags such as
    supports_pubsub / supports_transactions. `category` is only needed if
    the same name exists in more than one category. Raises
    BackendNotFoundError for an unknown name.
    """
    registries = _selected(category)
    matches = [r for r in registries if r.is_registered(name)]
    if len(matches) > 1:
        raise ValueError(
            f"{name!r} exists in several categories {[r.category for r in matches]}; "
            "pass category=..."
        )
    if not matches:
        for registry in registries:
            if registry.is_unavailable(name):
                registry.get_constructor(name)  # raises BackendUnavailableError with the pip hint
        available = sorted(n for r in registries for n in r.names())
        raise BackendNotFoundError(f"No backend registered as {name!r}. Available: {available}")

    registry = matches[0]
    constructor = registry.get_constructor(name)
    module = sys.modules[constructor.__module__]
    info: dict[str, Any] = {
        "name": name.strip(),
        "display_name": getattr(module, "DISPLAY_NAME", name),
        "category": registry.category,
        "description": inspect.getdoc(constructor),
        "notes": getattr(module, "NOTES", None),
    }
    # Every SUPPORTS_* flag a backend module declares becomes supports_*.
    for attr, value in vars(module).items():
        if attr.startswith("SUPPORTS_"):
            info[attr.lower()] = value
    return info


_ENTRY_POINTS = [
    ("get_cache(name, *, alias=None, **config)", get_cache),
    ("get_database(name, *, alias=None, **config)", get_database),
    ("get_secrets(name, *, alias=None, **config)", get_secrets),
    ("await connect_all()", connect_all),
    ("await health(timeout=5.0)", health),
    ("await close_all()", close_all),
    ("list_backends(category=None)", list_backends),
    ("backend_info(name, category=None)", backend_info),
]


def help() -> None:
    """Print every callable this library exposes and what it's for."""
    print("storage_verse_avneesh - available callables")
    print("=" * 60)
    for signature, fn in _ENTRY_POINTS:
        print()
        print(signature)
        for line in (inspect.getdoc(fn) or "").splitlines():
            print(f"    {line}")
    print()
    for registry in CATEGORIES.values():
        print(f"{registry.category}: {', '.join(registry.names()) or '(none installed)'}")
