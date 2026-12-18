from __future__ import annotations

import asyncio
import sys
import textwrap

import pytest

from storage_verse_avneesh import _registry
from storage_verse_avneesh._registry import Registry
from storage_verse_avneesh.exceptions import (
    BackendNotFoundError,
    BackendUnavailableError,
    StorageConfigError,
    StorageConnectionError,
)
from storage_verse_avneesh.lifecycle import CATEGORIES


class _Client:
    def __init__(self, **config):
        self.config = config
        self.closed = False
        self.connected = False

    async def ping(self):
        return True

    async def close(self):
        self.closed = True


@pytest.fixture
def reg():
    registry = Registry("test")

    @registry.register("thing")
    def build_thing(**config):
        """Builds a thing."""
        return _Client(**config)

    return registry


# ── built-in backends land in the right category ───────────────

@pytest.mark.parametrize("category,expected", [
    ("cache", {"redis", "upstash"}),
    ("databases", {"postgres", "neon"}),
    ("secrets", {"env"}),
])
def test_builtin_backends_are_registered_per_category(category, expected):
    assert expected.issubset(set(CATEGORIES[category].names()))


def test_categories_do_not_share_backends():
    assert not CATEGORIES["cache"].is_registered("postgres")
    assert not CATEGORIES["databases"].is_registered("redis")


# ── lookups ─────────────────────────────────────────────────────

def test_get_constructor_raises_for_unknown_backend(reg):
    with pytest.raises(BackendNotFoundError, match="No test backend registered as 'nope'"):
        reg.get_constructor("nope")


def test_is_registered_strips_whitespace(reg):
    assert reg.is_registered(" thing ")


def test_unregister_removes_backend(reg):
    reg.unregister("thing")
    assert not reg.is_registered("thing")


# ── handing out clients ─────────────────────────────────────────

def test_same_config_returns_same_instance(reg):
    assert reg.get("thing", url="a") is reg.get("thing", url="a")


def test_name_whitespace_does_not_create_a_second_instance(reg):
    assert reg.get("thing", url="a") is reg.get(" thing ", url="a")


def test_different_config_returns_different_instance(reg):
    assert reg.get("thing", url="a") is not reg.get("thing", url="b")


def test_alias_gives_separate_instance_with_identical_config(reg):
    plain = reg.get("thing", url="a")
    aliased = reg.get("thing", url="a", alias="sessions")
    assert aliased is not plain
    assert reg.get("thing", url="a", alias="sessions") is aliased


def test_alias_reused_with_different_config_raises(reg):
    reg.get("thing", url="a", alias="sessions")
    with pytest.raises(StorageConfigError, match="alias 'sessions'"):
        reg.get("thing", url="b", alias="sessions")


def test_unhashable_config_raises_clear_error(reg):
    with pytest.raises(StorageConfigError, match="must be hashable"):
        reg.get("thing", options={"a": 1})


def test_constructor_errors_propagate_and_nothing_is_cached(reg):
    @reg.register("broken")
    def build_broken(**config):
        raise ValueError("bad config")

    with pytest.raises(ValueError, match="bad config"):
        reg.get("broken")
    assert reg.entries() == []


def test_fork_drops_inherited_clients_without_closing_them(reg, monkeypatch):
    parent = reg.get("thing", url="a")
    monkeypatch.setattr(_registry.os, "getpid", lambda: reg._pid + 1)

    child = reg.get("thing", url="a")

    assert child is not parent
    assert parent.closed is False  # the parent process still owns it


# ── optional dependencies ───────────────────────────────────────

def test_missing_third_party_dependency_marks_backend_unavailable(tmp_path, monkeypatch):
    (tmp_path / "needs_missing_dep.py").write_text(textwrap.dedent("""
        import definitely_not_installed_xyz  # noqa: F401
    """))
    monkeypatch.syspath_prepend(str(tmp_path))
    registry = Registry("test")

    registry.load({"ghost": ("needs_missing_dep", "ghost-extra")}, package="storage_verse_avneesh.cache")

    assert registry.is_unavailable("ghost")
    assert registry.unavailable() == {"ghost": "ghost-extra"}
    with pytest.raises(BackendUnavailableError, match=r'pip install "storage-verse-avneesh\[ghost-extra\]"'):
        registry.get_constructor("ghost")
    sys.modules.pop("needs_missing_dep", None)


def test_missing_module_inside_the_library_is_not_hidden():
    registry = Registry("test")
    with pytest.raises(ModuleNotFoundError):
        registry.load({"typo": (".no_such_module", "x")}, package="storage_verse_avneesh.cache")


def test_unavailable_error_is_a_backend_not_found_error():
    assert issubclass(BackendUnavailableError, BackendNotFoundError)


# ── lifecycle ───────────────────────────────────────────────────

async def test_close_all_closes_and_forgets_every_client(reg):
    a = reg.get("thing", url="a")
    b = reg.get("thing", url="b")

    await reg.close_all()

    assert a.closed and b.closed
    assert reg.entries() == []
    assert reg.get("thing", url="a") is not a


async def test_close_all_keeps_going_when_one_close_fails(reg):
    class _BadClose(_Client):
        async def close(self):
            raise RuntimeError("boom")

    @reg.register("bad")
    def build_bad(**config):
        return _BadClose()

    reg.get("bad")
    good = reg.get("thing", url="a")

    await reg.close_all()

    assert good.closed
    assert reg.entries() == []


async def test_connect_all_prefers_connect_over_ping(reg):
    class _Connectable(_Client):
        async def connect(self):
            self.connected = True

    @reg.register("conn")
    def build_conn(**config):
        return _Connectable()

    client = reg.get("conn")
    await reg.connect_all()
    assert client.connected


async def test_connect_all_raises_listing_every_failure(reg):
    class _Down(_Client):
        async def ping(self):
            raise OSError("connection refused")

    @reg.register("down")
    def build_down(**config):
        return _Down()

    reg.get("down", alias="primary")
    reg.get("thing", url="ok")

    with pytest.raises(StorageConnectionError, match="test:primary .*connection refused"):
        await reg.connect_all()


async def test_health_reports_ok_failure_and_timeout_without_raising(reg):
    class _Down(_Client):
        async def ping(self):
            raise OSError("connection refused")

    class _Slow(_Client):
        async def ping(self):
            await asyncio.sleep(1)
            return True

    @reg.register("down")
    def build_down(**config):
        return _Down()

    @reg.register("slow")
    def build_slow(**config):
        return _Slow()

    reg.get("thing", url="a")
    reg.get("down")
    reg.get("slow")

    checks = {c["backend"]: c for c in await reg.health(timeout=0.05)}

    assert checks["thing"]["ok"] is True
    assert checks["thing"]["latency_ms"] is not None
    assert checks["down"]["ok"] is False
    assert "connection refused" in checks["down"]["error"]
    assert checks["slow"]["ok"] is False
    assert "timed out" in checks["slow"]["error"]
