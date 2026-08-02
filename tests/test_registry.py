from __future__ import annotations

import pytest

import storage_verse_avneesh  # noqa: F401  -- triggers backend registration
from storage_verse_avneesh.registry import get_constructor, is_registered, list_backends
from storage_verse_avneesh.exceptions import BackendNotFoundError


EXPECTED_BACKENDS = {"redis", "upstash", "postgres"}


def test_all_expected_backends_registered():
    assert EXPECTED_BACKENDS.issubset(set(list_backends()))


def test_is_registered_true_for_known_backend():
    assert is_registered("redis")


def test_is_registered_false_for_unknown_backend():
    assert not is_registered("does-not-exist")


def test_get_constructor_raises_for_unknown_backend():
    with pytest.raises(BackendNotFoundError):
        get_constructor("does-not-exist")


def test_get_constructor_returns_callable_for_known_backend():
    assert callable(get_constructor("redis"))
