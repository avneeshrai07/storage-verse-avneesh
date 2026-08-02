from .exceptions import (
    StorageError,
    BackendNotFoundError,
    StorageConnectionError,
    StorageOperationError,
)
from .factory import get_store, close_all
from .help import help, list_backends, backend_info
from .protocols import CacheBackend

# CRITICAL: triggers @register() decorators
from .backends.cache.redis import redis_backend       # noqa: F401
from .backends.cache.upstash import upstash_backend   # noqa: F401
from .backends.database import postgres_backend        # noqa: F401

__all__ = [
    "StorageError",
    "BackendNotFoundError",
    "StorageConnectionError",
    "StorageOperationError",
    "get_store",
    "close_all",
    "help",
    "list_backends",
    "backend_info",
    "CacheBackend",
]
