"""
storage_verse_avneesh - one entry point per storage category.

    # storage_configs.py (the only file in your project that touches this library)
    from storage_verse_avneesh import get_cache, get_database, get_secrets

    secrets = get_secrets("env")
    cache   = get_cache("redis", url=REDIS_URL)
    db      = get_database("postgres")

Import `cache` / `db` / `secrets` from there anywhere in the project.
Nothing connects at import time; the first awaited call opens the pool,
and the same arguments always return the same client.
"""

from .cache import CacheBackend, get_cache
from .databases import SQLDatabase, get_database
from .exceptions import (
    BackendNotFoundError,
    BackendUnavailableError,
    SecretNotFoundError,
    StorageConfigError,
    StorageConnectionError,
    StorageError,
    StorageLockError,
    StorageOperationError,
    StorageUnavailableError,
)
from .help import backend_info, help, list_backends
from .lifecycle import close_all, connect_all, health, storage_lifespan
from .secrets import SecretsBackend, get_secrets
from .testing import override

__all__ = [
    # entry points
    "get_cache",
    "get_database",
    "get_secrets",
    # lifecycle
    "connect_all",
    "health",
    "close_all",
    "storage_lifespan",
    # testing
    "override",
    # discovery
    "help",
    "list_backends",
    "backend_info",
    # protocols
    "CacheBackend",
    "SQLDatabase",
    "SecretsBackend",
    # exceptions
    "StorageError",
    "BackendNotFoundError",
    "BackendUnavailableError",
    "StorageConfigError",
    "StorageConnectionError",
    "StorageOperationError",
    "StorageUnavailableError",
    "StorageLockError",
    "SecretNotFoundError",
]
