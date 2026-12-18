"""Scripted stand-ins for asyncpg's pool and connection - no database involved."""

from __future__ import annotations

from typing import Any


class ScriptedConn:
    """A connection whose every command pops the next scripted outcome (value or exception)."""

    def __init__(self, outcomes: list[Any]):
        self.outcomes = list(outcomes)
        self.calls: list[tuple] = []

    def _next(self, name: str, query: str, args: tuple) -> Any:
        self.calls.append((name, query, args))
        outcome = self.outcomes.pop(0) if self.outcomes else "OK"
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    async def execute(self, query, *args, timeout=None):
        return self._next("execute", query, args)

    async def fetch(self, query, *args, timeout=None):
        return self._next("fetch", query, args)

    async def fetchrow(self, query, *args, timeout=None):
        return self._next("fetchrow", query, args)

    async def fetchval(self, query, *args, column=0, timeout=None):
        return self._next("fetchval", query, args)

    def transaction(self):
        return _NoopTransaction()


class _NoopTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False


class _Acquire:
    def __init__(self, pool: "ScriptedPool"):
        self._pool = pool

    async def __aenter__(self):
        self._pool.acquire_count += 1
        if self._pool.acquire_errors:
            raise self._pool.acquire_errors.pop(0)
        return self._pool.conn

    async def __aexit__(self, *exc_info):
        return False


class ScriptedPool:
    def __init__(self, outcomes: list[Any] | None = None, acquire_errors: list[BaseException] | None = None):
        self.conn = ScriptedConn(outcomes or [])
        self.acquire_errors = list(acquire_errors or [])
        self.acquire_count = 0
        self.expired = 0
        self.terminated = False
        self.closed = False

    def acquire(self):
        return _Acquire(self)

    async def expire_connections(self):
        self.expired += 1

    def terminate(self):
        self.terminated = True

    async def close(self):
        self.closed = True


class PoolFactory:
    """Stands in for asyncpg.create_pool: hands out the given pools in order and records the kwargs."""

    def __init__(self, *pools: ScriptedPool):
        self.pools = list(pools)
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if not self.pools:
            return ScriptedPool()
        return self.pools.pop(0)
