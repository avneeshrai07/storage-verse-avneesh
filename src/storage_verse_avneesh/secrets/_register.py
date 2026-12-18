# src/storage_verse_avneesh/secrets/_register.py

"""The secrets category's Registry, and the @register decorator its backends use."""

from __future__ import annotations

from .._registry import Registry

registry = Registry("secrets")
register = registry.register
