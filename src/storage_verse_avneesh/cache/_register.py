# src/storage_verse_avneesh/cache/_register.py

"""The cache category's Registry, and the @register decorator its backends use."""

from __future__ import annotations

from .._registry import Registry

registry = Registry("cache")
register = registry.register
