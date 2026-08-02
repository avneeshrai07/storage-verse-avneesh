from __future__ import annotations

from storage_verse_avneesh.exceptions import (
    StorageError,
    BackendNotFoundError,
    StorageConnectionError,
    StorageOperationError,
)


def test_all_exceptions_inherit_from_storage_error():
    assert issubclass(BackendNotFoundError, StorageError)
    assert issubclass(StorageConnectionError, StorageError)
    assert issubclass(StorageOperationError, StorageError)
