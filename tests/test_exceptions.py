from __future__ import annotations

import pytest

from storage_verse_avneesh.exceptions import (
    BackendNotFoundError,
    BackendUnavailableError,
    SecretNotFoundError,
    StorageConfigError,
    StorageConnectionError,
    StorageError,
    StorageOperationError,
)


@pytest.mark.parametrize("exc", [
    BackendNotFoundError,
    BackendUnavailableError,
    SecretNotFoundError,
    StorageConfigError,
    StorageConnectionError,
    StorageOperationError,
])
def test_all_exceptions_inherit_from_storage_error(exc):
    assert issubclass(exc, StorageError)


def test_config_error_is_also_a_value_error():
    assert issubclass(StorageConfigError, ValueError)


def test_secret_not_found_message_is_not_quoted():
    assert str(SecretNotFoundError("DB_PASSWORD is not set")) == "DB_PASSWORD is not set"
