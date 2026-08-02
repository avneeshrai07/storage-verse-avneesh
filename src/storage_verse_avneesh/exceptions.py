# src/storage_verse_avneesh/exceptions.py

from __future__ import annotations


class StorageError(Exception):
    """Base class for every exception this library raises."""


class BackendNotFoundError(StorageError):
    """Raised when a requested backend name isn't registered."""


class StorageConnectionError(StorageError):
    """Raised when a backend can't be reached (connect/ping failure)."""


class StorageOperationError(StorageError):
    """Raised when a backend operation (get/set/delete/...) fails."""
