# src/storage_verse_avneesh/_registry.py

"""
The one Registry class every category (cache, databases, secrets) uses.

Each category owns its own Registry instance, so backend names never
collide across categories and get_cache("postgres") fails clearly
instead of handing back a database.

A Registry does three jobs:

1. Knows which backends exist: backends register a constructor with the
   @register(name) decorator; a backend whose optional dependency isn't
   installed is remembered as "unavailable" with the pip extra to install.
2. Hands out one client per (name, config), or per alias, so a project
   calls get_cache(...) once in its storage_configs.py and every later
   call with the same arguments gets that exact same client and pool.
3. Drives the lifecycle of every client it handed out: connect_all(),
   health() and close_all().
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import logging
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Optional

from .exceptions import (
    BackendNotFoundError,
    BackendUnavailableError,
    StorageConfigError,
    StorageConnectionError,
)

logger = logging.getLogger(__name__)

PACKAGE_NAME = "storage-verse-avneesh"

# How long health() waits on a single client before reporting it as down.
DEFAULT_HEALTH_TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True)
class _Unavailable:
    extra: str            # pip extra that installs the missing dependency
    missing_module: str   # the module that failed to import


@dataclass
class _Entry:
    """One client this registry handed out."""

    name: str
    alias: Optional[str]
    config_key: tuple
    instance: Any

    @property
    def label(self) -> str:
        return self.alias or self.name


class Registry:
    """Backends and live clients of one category (cache, databases or secrets)."""

    def __init__(self, category: str) -> None:
        self.category = category
        self._constructors: dict[str, Callable[..., Any]] = {}
        self._unavailable: dict[str, _Unavailable] = {}
        self._entries: dict[Any, _Entry] = {}
        # The process that created the current clients. A forked child
        # (gunicorn --preload, Celery prefork) must never reuse its
        # parent's sockets, so a changed pid means "start fresh".
        self._pid = os.getpid()

    # ── registering backends ───────────────────────────────────

    def register(self, name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Decorator a backend module uses to register its constructor under `name`."""

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            self._constructors[name] = fn
            self._unavailable.pop(name, None)
            return fn

        return decorator

    def unregister(self, name: str) -> None:
        """Remove a backend (mainly for tests that register temporary fakes)."""
        self._constructors.pop(name, None)

    def load(self, backends: Mapping[str, tuple[str, str]], package: str) -> None:
        """
        Import each backend module so its @register decorator runs.

        `backends` maps backend name -> (relative module path, pip extra).
        A backend whose third-party dependency isn't installed is recorded
        as unavailable instead of breaking `import storage_verse_avneesh`;
        asking for it later raises BackendUnavailableError naming the extra.
        A missing module inside this library itself is a real bug and is
        re-raised, never hidden.
        """
        root = package.split(".")[0]
        for name, (module, extra) in backends.items():
            try:
                importlib.import_module(module, package)
            except ModuleNotFoundError as exc:
                missing = exc.name or ""
                if missing.split(".")[0] == root:
                    raise
                self._unavailable[name] = _Unavailable(extra=extra, missing_module=missing)
                logger.debug(
                    "storage-verse | %s backend %r unavailable (missing %s)",
                    self.category, name, missing,
                )

    # ── looking backends up ────────────────────────────────────

    def names(self) -> list[str]:
        """Names of every backend that can be used right now."""
        return sorted(self._constructors)

    def unavailable(self) -> dict[str, str]:
        """Backend name -> pip extra, for backends whose dependency isn't installed."""
        return {name: info.extra for name, info in sorted(self._unavailable.items())}

    def is_registered(self, name: str) -> bool:
        return name.strip() in self._constructors

    def is_unavailable(self, name: str) -> bool:
        return name.strip() in self._unavailable

    def get_constructor(self, name: str) -> Callable[..., Any]:
        key = name.strip()
        if key in self._constructors:
            return self._constructors[key]
        if key in self._unavailable:
            info = self._unavailable[key]
            raise BackendUnavailableError(
                f"{self.category} backend {key!r} needs an optional dependency that "
                f"isn't installed ({info.missing_module}). Install it with: "
                f"pip install \"{PACKAGE_NAME}[{info.extra}]\""
            )
        raise BackendNotFoundError(
            f"No {self.category} backend registered as {key!r}. "
            f"Available: {self.names()}"
        )

    # ── handing out clients ────────────────────────────────────

    def get(self, name: str, *, alias: Optional[str] = None, **config: Any) -> Any:
        """
        Return the client for `name` + `config`, constructing it on first use.

        Constructing a client must not open a connection: backends create
        their pool lazily on the first awaited call, so this is safe to run
        at import time (e.g. in a project's storage_configs.py), before any
        event loop exists.

        With `alias`, the client is stored under that alias instead of
        (name, config), so two separate clients with identical config are
        possible. Reusing an alias with a different backend or config
        raises StorageConfigError rather than silently returning the
        wrong client.
        """
        name = name.strip()
        self._reset_if_forked()

        config_key = _config_key(name, config)
        key = ("alias", alias) if alias is not None else config_key

        entry = self._entries.get(key)
        if entry is not None:
            if entry.config_key != config_key:
                raise StorageConfigError(
                    f"{self.category} alias {alias!r} is already used by backend "
                    f"{entry.name!r} with different config; pick another alias"
                )
            return entry.instance

        constructor = self.get_constructor(name)
        logger.info(
            "storage-verse | creating %s client | backend=%s alias=%s",
            self.category, name, alias,
        )
        instance = constructor(**config)
        self._entries[key] = _Entry(name=name, alias=alias, config_key=config_key, instance=instance)
        return instance

    def entries(self) -> list[_Entry]:
        """Every client this registry has handed out (in this process)."""
        self._reset_if_forked()
        return list(self._entries.values())

    def _reset_if_forked(self) -> None:
        pid = os.getpid()
        if pid == self._pid:
            return
        # Clients inherited from the parent share its sockets: drop them
        # without closing (closing would tear down the parent's connections)
        # and let this process build its own on next use.
        logger.info(
            "storage-verse | process fork detected (pid %s -> %s); "
            "dropping %d inherited %s client(s)",
            self._pid, pid, len(self._entries), self.category,
        )
        self._entries.clear()
        self._pid = pid

    # ── lifecycle ──────────────────────────────────────────────

    async def connect_all(self) -> None:
        """
        Open every client's connection now instead of on first use, so a
        wrong URL or password fails at startup. Uses the client's
        connect() if it has one, else ping(). Raises StorageConnectionError
        listing every client that failed.
        """
        entries = self.entries()
        results = await asyncio.gather(
            *(_warm_up(entry.instance) for entry in entries),
            return_exceptions=True,
        )
        failures = [
            f"{self.category}:{entry.label} ({type(result).__name__}: {result})"
            for entry, result in zip(entries, results)
            if isinstance(result, BaseException)
        ]
        if failures:
            raise StorageConnectionError("Could not connect: " + "; ".join(failures))

    async def health(self, timeout: float = DEFAULT_HEALTH_TIMEOUT_SECONDS) -> list[dict[str, Any]]:
        """Ping every client concurrently; never raises - failures are reported in the result."""
        entries = self.entries()
        return list(await asyncio.gather(*(self._check(entry, timeout) for entry in entries)))

    async def _check(self, entry: _Entry, timeout: float) -> dict[str, Any]:
        report: dict[str, Any] = {
            "category": self.category,
            "backend": entry.name,
            "alias": entry.alias,
            "ok": False,
            "latency_ms": None,
            "error": None,
        }
        ping = getattr(entry.instance, "ping", None)
        if ping is None:
            report["error"] = "backend has no ping()"
            return report

        started = time.perf_counter()
        try:
            result = await asyncio.wait_for(_maybe_await(ping()), timeout=timeout)
        except asyncio.TimeoutError:
            report["error"] = f"timed out after {timeout}s"
        except Exception as exc:  # report, never raise: health() must always answer
            report["error"] = f"{type(exc).__name__}: {exc}"
        else:
            report["ok"] = result is not False
        report["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
        return report

    async def close_all(self) -> None:
        """Close every client and forget it. Keeps closing the rest if one close fails."""
        entries = self.entries()
        self._entries.clear()
        for entry in entries:
            close = getattr(entry.instance, "close", None)
            if close is None:
                continue
            try:
                await _maybe_await(close())
            except Exception as exc:
                logger.warning(
                    "storage-verse | closing %s:%s failed: %s",
                    self.category, entry.label, exc,
                )


def _config_key(name: str, config: Mapping[str, Any]) -> tuple:
    # Config values must be hashable (str/int/float/bool/None, or tuples of
    # them) - true for every backend's settings. A clear error beats a
    # confusing "unhashable type" from deep inside dict lookup.
    key = (name, tuple(sorted(config.items())))
    try:
        hash(key)
    except TypeError as exc:
        raise StorageConfigError(
            f"config values for backend {name!r} must be hashable "
            f"(str, int, float, bool, None, tuple): {exc}"
        ) from exc
    return key


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


async def _warm_up(instance: Any) -> None:
    connect = getattr(instance, "connect", None) or getattr(instance, "ping", None)
    if connect is not None:
        await _maybe_await(connect())
