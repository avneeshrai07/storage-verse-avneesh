from __future__ import annotations
import logging
from collections.abc import Callable
from typing import Any

from ._register import _REGISTRY
from .exceptions import BackendNotFoundError

logger = logging.getLogger(__name__)


def get_constructor(name: str) -> Callable[..., Any]:
    """Return the registered constructor function for `name`."""
    key = name.strip()
    if key not in _REGISTRY:
        raise BackendNotFoundError(
            f"No backend registered as {key!r}. Available: {list_backends()}"
        )
    return _REGISTRY[key]


def list_backends() -> list[str]:
    return sorted(_REGISTRY.keys())


def is_registered(name: str) -> bool:
    return name.strip() in _REGISTRY
