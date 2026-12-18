# src/storage_verse_avneesh/exceptions.py

"""
Every exception this library raises inherits from StorageError, so a
project can catch one family no matter which backend runs underneath.
"""

from __future__ import annotations


class StorageError(Exception):
    """Base class for every exception this library raises."""


class BackendNotFoundError(StorageError):
    """Raised when a requested backend name isn't registered in that category."""


class BackendUnavailableError(BackendNotFoundError):
    """Raised when a backend exists but its optional dependency isn't installed. The message names the pip extra to install."""


class StorageConfigError(StorageError, ValueError):
    """Raised for invalid configuration, e.g. an alias reused with different settings."""


class StorageConnectionError(StorageError):
    """Raised when a backend can't be reached (connect/ping failure)."""


class StorageOperationError(StorageError):
    """Raised when a backend operation (get/set/fetch/...) fails."""


class SecretNotFoundError(StorageError, KeyError):
    """Raised by a secrets backend's require() when the secret doesn't exist."""

    def __str__(self) -> str:
        # KeyError's default str() wraps the message in quotes; keep it readable.
        return str(self.args[0]) if self.args else ""


class StorageUnavailableError(StorageConnectionError):
    """
    Raised immediately, without touching the backend, while its circuit
    breaker is open: it failed several times in a row and is being given a
    cool-down. Catch StorageConnectionError to handle this and a real
    connection failure the same way.
    """


class StorageLockError(StorageOperationError):
    """Raised when a cache lock couldn't be acquired within its wait time."""
