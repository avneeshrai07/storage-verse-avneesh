# src/storage_verse_avneesh/secrets/__init__.py

"""
Secrets category - single entry point: get_secrets().

    secrets = get_secrets("env")
    password = await secrets.require("DB_PASSWORD")
"""

from __future__ import annotations

from typing import Any, Literal, Optional, Union

from ._register import registry
from .protocols import SecretsBackend

# backend name -> (module, pip extra). "env" needs no extra.
_BACKENDS = {
    "env": (".env.env_backend", ""),
}
registry.load(_BACKENDS, package=__name__)


# Known names autocomplete in editors; any other string is still accepted.
SecretsName = Union[Literal["env"], str]


def get_secrets(name: SecretsName, *, alias: Optional[str] = None, **config: Any) -> SecretsBackend:
    """
    Return the secrets client for `name` + config, creating it on first use.

        env: get_secrets("env")                    # reads os.environ
             get_secrets("env", prefix="MYAPP_")   # reads MYAPP_<name>
    """
    return registry.get(name, alias=alias, **config)


__all__ = ["get_secrets", "SecretsBackend", "registry"]
