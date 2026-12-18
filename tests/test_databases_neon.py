"""The Neon provider: Postgres engine plus Neon defaults (no server needed)."""

import pytest

import storage_verse_avneesh as sv
from storage_verse_avneesh import StorageConfigError, get_database

NEON_URL = "postgresql://owner:s3cret@ep-cool-123-pooler.c-2.us-east-1.aws.neon.tech/neondb?sslmode=require"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for var in ("NEON_DATABASE_URL", "DATABASE_URL"):
        monkeypatch.delenv(var, raising=False)


def test_neon_is_listed_as_a_database_backend():
    info = sv.backend_info("neon", category="databases")
    assert info["supports_transactions"] is True
    assert "Neon" in info["display_name"]


def test_dsn_argument_gets_neon_defaults():
    db = get_database("neon", dsn=NEON_URL)
    assert db._dsn == NEON_URL
    assert db._ssl == "require"
    assert db._connect_timeout == 30.0


def test_defaults_can_be_overridden():
    db = get_database("neon", dsn=NEON_URL, ssl=False, connect_timeout=5, max_size=7)
    assert (db._ssl, db._connect_timeout, db._max_size) == (False, 5, 7)


def test_reads_neon_database_url_from_env(monkeypatch):
    monkeypatch.setenv("NEON_DATABASE_URL", NEON_URL)
    assert get_database("neon")._dsn == NEON_URL


def test_neon_database_url_wins_over_database_url(monkeypatch):
    monkeypatch.setenv("NEON_DATABASE_URL", NEON_URL)
    monkeypatch.setenv("DATABASE_URL", "postgresql://other/db")
    assert get_database("neon")._dsn == NEON_URL


def test_falls_back_to_database_url(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", NEON_URL)
    assert get_database("neon")._dsn == NEON_URL


def test_no_connection_info_is_a_clear_error():
    with pytest.raises(StorageConfigError, match="NEON_DATABASE_URL"):
        get_database("neon")


def test_explicit_fields_do_not_read_the_env_url(monkeypatch):
    monkeypatch.setenv("NEON_DATABASE_URL", NEON_URL)
    db = get_database("neon", host="ep-x.neon.tech", user="u", password="p", database="d")
    assert db._dsn is None and db._host == "ep-x.neon.tech"


def test_admin_and_app_clients_are_separate():
    admin = get_database("neon", dsn=NEON_URL, alias="admin")
    app = get_database("neon", dsn=NEON_URL.replace("owner", "app"), alias="app")
    assert admin is not app
    assert admin is get_database("neon", dsn=NEON_URL, alias="admin")


def test_unknown_setting_is_rejected():
    with pytest.raises(ValueError, match="unknown config"):
        get_database("neon", dsn=NEON_URL, bogus=1)


def test_repr_does_not_leak_the_password():
    assert "s3cret" not in repr(get_database("neon", dsn=NEON_URL))


async def test_creating_the_client_does_not_connect():
    # nothing is reachable here, so this would raise if it connected
    get_database("neon", dsn="postgresql://u:p@127.0.0.1:1/db")
