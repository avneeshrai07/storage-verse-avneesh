"""Neon provider against a real Neon database (set TEST_NEON_URL; skipped otherwise)."""

from __future__ import annotations

import asyncio
import datetime
import os

import pytest

import storage_verse_avneesh as sv
from storage_verse_avneesh import get_database

pytestmark = pytest.mark.integration


@pytest.fixture
def neon_url():
    url = os.environ.get("TEST_NEON_URL")
    if not url:
        if os.environ.get("REQUIRE_NEON"):
            pytest.fail("TEST_NEON_URL is not set but REQUIRE_NEON is")
        pytest.skip("TEST_NEON_URL not set")
    return url


async def test_neon_roundtrip_with_defaults(neon_url):
    db = get_database("neon", dsn=neon_url, max_size=3)
    assert await db.fetchval("SELECT 1") == 1
    assert await db.fetchval("SELECT $1::time", datetime.time(1, 2, 3, 456789)) == datetime.time(1, 2, 3, 456789)


async def test_neon_reads_its_url_from_env(neon_url, monkeypatch):
    monkeypatch.setenv("NEON_DATABASE_URL", neon_url)
    assert await get_database("neon").fetchval("SELECT 1") == 1


async def test_neon_concurrent_queries_and_transaction(neon_url):
    db = get_database("neon", dsn=neon_url, max_size=3)
    results = await asyncio.gather(*(db.fetchval("SELECT $1::int * 2", i) for i in range(30)))
    assert results == [i * 2 for i in range(30)]
    async with db.transaction() as conn:
        assert await conn.fetchval("SELECT 7") == 7


async def test_neon_connect_all_and_health(neon_url):
    get_database("neon", dsn=neon_url)
    await sv.connect_all()
    report = await sv.health()
    assert report["ok"] is True
    assert any(c["backend"] == "neon" and c["ok"] for c in report["checks"])
