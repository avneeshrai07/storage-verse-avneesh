# src/storage_verse_avneesh/_breaker.py

"""
Circuit breaker - stop hammering a backend that is down.

After `failure_threshold` connection failures in a row the breaker opens and
calls fail at once with StorageUnavailableError instead of each waiting
through timeouts and retries. After `reset_timeout` seconds one trial call is
let through: if it succeeds the breaker closes, if it fails the cool-down
starts again. Only "couldn't reach it" failures count; an error the server
itself returned (bad SQL, wrong key type) proves it is up.
"""

from __future__ import annotations

import logging
import time
from typing import Callable

from .exceptions import StorageUnavailableError

logger = logging.getLogger(__name__)

DEFAULT_FAILURE_THRESHOLD = 5
DEFAULT_RESET_TIMEOUT = 30.0


class CircuitBreaker:
    def __init__(
        self,
        label: str,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        reset_timeout: float = DEFAULT_RESET_TIMEOUT,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.label = label
        self.failure_threshold = failure_threshold      # 0 turns the breaker off
        self.reset_timeout = reset_timeout
        self._clock = clock
        self._failures = 0
        self._opened_at: float | None = None
        self._trial_in_flight = False

    @property
    def state(self) -> str:
        """"closed" (normal), "open" (failing fast) or "half_open" (cool-down over, next call is a trial)."""
        if self._opened_at is None:
            return "closed"
        if self._clock() - self._opened_at < self.reset_timeout:
            return "open"
        return "half_open"

    def before_call(self) -> None:
        """Call before using the backend. Raises StorageUnavailableError while the breaker is open."""
        if self.failure_threshold <= 0 or self._opened_at is None:
            return
        remaining = self.reset_timeout - (self._clock() - self._opened_at)
        if remaining > 0:
            raise StorageUnavailableError(
                f"{self.label} is unavailable: {self._failures} failures in a row, "
                f"not trying again for another {remaining:.0f}s"
            )
        if self._trial_in_flight:
            raise StorageUnavailableError(f"{self.label} is unavailable: checking whether it is back")
        self._trial_in_flight = True

    def record_success(self) -> None:
        if self._opened_at is not None:
            logger.info("%s is reachable again; circuit closed", self.label)
        self._failures = 0
        self._opened_at = None
        self._trial_in_flight = False

    def record_failure(self) -> None:
        if self.failure_threshold <= 0:
            return
        self._failures += 1
        if self._trial_in_flight or (self._opened_at is None and self._failures >= self.failure_threshold):
            logger.warning(
                "%s: %d failures in a row; failing fast for %.0fs",
                self.label, self._failures, self.reset_timeout,
            )
            self._opened_at = self._clock()
        self._trial_in_flight = False

    def abandon(self) -> None:
        """The call ended without telling us anything (cancelled): free the trial slot."""
        self._trial_in_flight = False
