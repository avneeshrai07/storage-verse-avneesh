# src/storage_verse_avneesh/cache/_base.py

"""
Shared behaviour of the network cache backends (redis, upstash):

- the client is built lazily, and rebuilt if it is used from a different
  event loop (Celery tasks, asyncio.run() in scripts) - a client's
  connections belong to the loop they were opened on;
- every command goes through one place that applies the circuit breaker, an
  optional overall timeout, and error wrapping.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable, Optional

from storage_verse_avneesh._breaker import (
    DEFAULT_FAILURE_THRESHOLD,
    DEFAULT_RESET_TIMEOUT,
    CircuitBreaker,
)
from storage_verse_avneesh.cache._extras import CacheExtras
from storage_verse_avneesh.exceptions import StorageConnectionError, StorageError, StorageOperationError

logger = logging.getLogger(__name__)


class CacheClient(CacheExtras):
    LABEL = "cache"
    # Exceptions from the driver that get wrapped in a StorageError. Anything
    # else (a programming mistake, say) propagates unchanged.
    WRAPPED: tuple[type[BaseException], ...] = (Exception,)

    def __init__(
        self,
        *,
        breaker_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        breaker_reset: float = DEFAULT_RESET_TIMEOUT,
        operation_timeout: Optional[float] = None,
    ):
        self._breaker = CircuitBreaker(self.LABEL, breaker_threshold, breaker_reset)
        self._operation_timeout = operation_timeout
        self._raw: Any = None
        self._raw_loop: Optional[asyncio.AbstractEventLoop] = None

    # -- to be provided by the backend ------------------------------------

    def _make_client(self) -> Any:
        raise NotImplementedError

    def _is_connection_error(self, exc: BaseException) -> bool:
        """True if `exc` means the server couldn't be reached (counts toward the circuit breaker)."""
        raise NotImplementedError

    # -- client lifecycle ---------------------------------------------------

    @property
    def _client(self) -> Any:
        try:
            loop: Optional[asyncio.AbstractEventLoop] = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if self._raw is None:
            self._raw, self._raw_loop = self._make_client(), loop
        elif loop is not None:
            if self._raw_loop is None:
                self._raw_loop = loop               # built outside a loop: first loop to use it owns it
            elif self._raw_loop is not loop:
                logger.info("%s: event loop changed; replacing the client built on the old loop", self.LABEL)
                self._raw, self._raw_loop = self._make_client(), loop   # old one is dropped, not awaited
        return self._raw

    async def _close_raw(self, raw: Any) -> None:
        raise NotImplementedError

    async def close(self) -> None:
        raw, raw_loop = self._raw, self._raw_loop
        self._raw, self._raw_loop = None, None
        if raw is None:
            return
        if raw_loop is not None and raw_loop is not asyncio.get_running_loop():
            return      # its connections belong to another loop and can't be closed from here
        await self._close_raw(raw)

    # -- running a command ----------------------------------------------------

    async def _call(
        self,
        op: str,
        key: Optional[str],
        fn: Callable[[Any], Awaitable[Any]],
        *,
        error: type[StorageError] = StorageOperationError,
    ) -> Any:
        self._breaker.before_call()
        try:
            coro = fn(self._client)
            if self._operation_timeout:
                result = await asyncio.wait_for(coro, self._operation_timeout)
            else:
                result = await coro
        except self.WRAPPED as exc:
            timed_out = isinstance(exc, (asyncio.TimeoutError, TimeoutError))
            if timed_out or self._is_connection_error(exc):
                self._breaker.record_failure()
            else:
                self._breaker.record_success()      # the server answered, with an error
            what = f"{self.LABEL} {op}" + (f" {key!r}" if key is not None else "")
            detail = str(exc) or type(exc).__name__
            raise error(f"{what} failed: {detail}") from exc
        except BaseException:
            self._breaker.abandon()                 # cancelled, or a mistake of the caller's
            raise
        self._breaker.record_success()
        return result
