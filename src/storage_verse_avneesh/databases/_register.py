# src/storage_verse_avneesh/databases/_register.py

"""The databases category's Registry, and the @register decorator its backends use."""

from __future__ import annotations

from .._registry import Registry

registry = Registry("databases")
register = registry.register
