from __future__ import annotations

import pytest

from storage_verse_avneesh._breaker import CircuitBreaker
from storage_verse_avneesh.exceptions import StorageConnectionError, StorageUnavailableError


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _breaker(threshold=3, reset=30.0):
    clock = Clock()
    return CircuitBreaker("thing", threshold, reset, clock=clock), clock


def test_starts_closed_and_lets_calls_through():
    b, _ = _breaker()
    b.before_call()
    assert b.state == "closed"


def test_opens_after_the_threshold_of_failures_in_a_row():
    b, _ = _breaker(threshold=3)
    for _ in range(2):
        b.before_call()
        b.record_failure()
    assert b.state == "closed"
    b.before_call()
    b.record_failure()
    assert b.state == "open"
    with pytest.raises(StorageUnavailableError, match="thing is unavailable"):
        b.before_call()


def test_unavailable_error_is_a_connection_error():
    b, _ = _breaker(threshold=1)
    b.record_failure()
    with pytest.raises(StorageConnectionError):
        b.before_call()


def test_a_success_resets_the_failure_count():
    b, _ = _breaker(threshold=3)
    b.record_failure()
    b.record_failure()
    b.record_success()
    b.record_failure()
    b.record_failure()
    assert b.state == "closed"


def test_after_the_cool_down_exactly_one_trial_call_gets_through():
    b, clock = _breaker(threshold=1, reset=30)
    b.record_failure()
    clock.now += 31
    assert b.state == "half_open"
    b.before_call()                       # the trial
    with pytest.raises(StorageUnavailableError, match="checking"):
        b.before_call()                   # everyone else still fails fast


def test_a_successful_trial_closes_the_breaker():
    b, clock = _breaker(threshold=1, reset=30)
    b.record_failure()
    clock.now += 31
    b.before_call()
    b.record_success()
    assert b.state == "closed"
    b.before_call()


def test_a_failed_trial_starts_a_new_cool_down():
    b, clock = _breaker(threshold=1, reset=30)
    b.record_failure()
    clock.now += 31
    b.before_call()
    b.record_failure()
    assert b.state == "open"
    clock.now += 29
    with pytest.raises(StorageUnavailableError):
        b.before_call()
    clock.now += 2
    b.before_call()                       # next trial


def test_an_abandoned_trial_frees_the_slot():
    b, clock = _breaker(threshold=1, reset=30)
    b.record_failure()
    clock.now += 31
    b.before_call()
    b.abandon()                           # e.g. the trial call was cancelled
    b.before_call()


def test_threshold_zero_turns_it_off():
    b, _ = _breaker(threshold=0)
    for _ in range(50):
        b.before_call()
        b.record_failure()
    assert b.state == "closed"
