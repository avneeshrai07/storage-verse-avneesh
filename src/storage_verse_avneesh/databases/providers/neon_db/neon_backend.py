# src/storage_verse_avneesh/databases/providers/neon_db/neon_backend.py

"""
Neon (neon.tech) - serverless Postgres.

A provider is a connection profile: it reuses the Postgres engine (pool,
reconnect, query methods) and only fills in what Neon needs.

    db = get_database("neon")                       # reads NEON_DATABASE_URL
    db = get_database("neon", dsn=NEON_URL)
    admin = get_database("neon", dsn=ADMIN_URL, alias="admin")
"""

from __future__ import annotations

import os

from storage_verse_avneesh.databases._register import register
from storage_verse_avneesh.databases.engines.sql.postgres.postgres_backend import (
    build_postgres_manager,
)
from storage_verse_avneesh.exceptions import StorageConfigError

BACKEND_NAME = "neon"
DISPLAY_NAME = "Neon (serverless PostgreSQL)"
SUPPORTS_TRANSACTIONS = True
SUPPORTS_PUBSUB = False
NOTES = (
    "Postgres engine with Neon defaults. With no arguments it reads the "
    "connection string from NEON_DATABASE_URL (or DATABASE_URL). TLS is "
    "required, and the connect timeout is 30s because a suspended compute "
    "needs a moment to wake up on the first connection; idle connections "
    "dropped by an auto-suspended compute are reconnected automatically. "
    "Takes every setting the postgres backend takes. Both Neon endpoints "
    "work: the direct one, and the '-pooler' one (PgBouncer), which is the "
    "better choice for many short-lived clients. Session features "
    "(LISTEN/NOTIFY, session-level SET, advisory locks) need the direct one."
)

_CONNECTION_FIELDS = ("dsn", "host", "port", "user", "password", "database")
_ENV_VARS = ("NEON_DATABASE_URL", "DATABASE_URL")


@register(BACKEND_NAME)
def build_neon_manager(**config):
    """
    Same settings as get_database('postgres', ...), with these defaults:

        dsn                  from NEON_DATABASE_URL, then DATABASE_URL, when no
                             dsn / host / user / password / database is given
        ssl                  "require"
        connect_timeout      30 seconds (waking a suspended compute)
    """
    if all(config.get(field) is None for field in _CONNECTION_FIELDS):
        dsn = next((os.environ[v] for v in _ENV_VARS if os.environ.get(v)), None)
        if not dsn:
            raise StorageConfigError(
                "neon: pass dsn= (or host/user/password/database), or set "
                f"{' or '.join(_ENV_VARS)}"
            )
        config["dsn"] = dsn
    config.setdefault("ssl", "require")
    config.setdefault("connect_timeout", 30.0)
    return build_postgres_manager(**config)
