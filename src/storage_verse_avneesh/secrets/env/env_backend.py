# src/storage_verse_avneesh/secrets/env/env_backend.py

from __future__ import annotations

import os
from typing import Optional

from storage_verse_avneesh.exceptions import SecretNotFoundError
from storage_verse_avneesh.secrets._register import register

BACKEND_NAME = "env"
DISPLAY_NAME = "Environment variables"
NOTES = (
    "Reads secrets from the process environment at call time, so values "
    "loaded later (e.g. by python-dotenv) are still seen. Optional prefix: "
    "get_secrets('env', prefix='MYAPP_') makes get('DB_PASSWORD') read "
    "MYAPP_DB_PASSWORD. No extra dependencies."
)


class EnvSecrets:
    """Secrets read from environment variables, optionally namespaced by a prefix."""

    def __init__(self, prefix: str = ""):
        self._prefix = prefix

    def _key(self, name: str) -> str:
        return f"{self._prefix}{name}"

    async def get(self, name: str, default: Optional[str] = None) -> Optional[str]:
        return os.environ.get(self._key(name), default)

    async def require(self, name: str) -> str:
        value = os.environ.get(self._key(name))
        if value is None:
            raise SecretNotFoundError(f"environment variable {self._key(name)!r} is not set")
        return value

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        pass

    def __repr__(self) -> str:
        return f"EnvSecrets(prefix={self._prefix!r})"


@register(BACKEND_NAME)
def build_env_secrets(**config) -> EnvSecrets:
    """Secrets from environment variables. Optional: prefix (e.g. "MYAPP_")."""
    unknown = set(config) - {"prefix"}
    if unknown:
        raise ValueError(f"env secrets backend got unknown config {sorted(unknown)}; only 'prefix' is accepted")
    return EnvSecrets(**config)
