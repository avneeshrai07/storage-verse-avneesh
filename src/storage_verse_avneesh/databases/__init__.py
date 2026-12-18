# src/storage_verse_avneesh/databases/__init__.py

"""
Databases category - single entry point: get_database().

    db = get_database("postgres")

Engines (engines/sql/postgres, ...) own the pool and query methods;
providers (providers/neon_db, ...) will be connection profiles on top.
"""

from __future__ import annotations

from typing import Any, Literal, Optional, Union

from ._register import registry
from .protocols import SQLDatabase

# backend name -> (module, pip extra)
_BACKENDS = {
    "postgres": (".engines.sql.postgres.postgres_backend", "database"),
    "neon": (".providers.neon_db.neon_backend", "database"),
}
registry.load(_BACKENDS, package=__name__)


# Known names autocomplete in editors; any other string is still accepted.
DatabaseName = Union[Literal["postgres", "neon"], str]


def get_database(name: DatabaseName, *, alias: Optional[str] = None, **config: Any) -> SQLDatabase:
    """
    Return the database client for `name` + config, creating it on first use.

    Call it once (e.g. in your storage_configs.py) and import the result
    anywhere: the pool is created on the first awaited query, and every
    later call with the same arguments returns the same client.

        postgres: get_database("postgres")   # configured via DATABASE_URL / DB_* env vars
        neon:     get_database("neon")       # reads NEON_DATABASE_URL (or pass dsn=)
    """
    return registry.get(name, alias=alias, **config)


__all__ = ["get_database", "SQLDatabase", "registry"]
