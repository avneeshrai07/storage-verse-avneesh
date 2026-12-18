# src/storage_verse_avneesh/secrets/protocols.py

"""SecretsBackend protocol - the interface every secrets backend implements."""

from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable


@runtime_checkable
class SecretsBackend(Protocol):
    async def get(self, name: str, default: Optional[str] = None) -> Optional[str]:
        """Return the secret's value, or `default` if it doesn't exist."""
        ...

    async def require(self, name: str) -> str:
        """Return the secret's value; raise SecretNotFoundError if it doesn't exist."""
        ...

    async def ping(self) -> bool: ...
    async def close(self) -> None: ...
