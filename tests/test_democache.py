"""Tests for app.democache: the DEMO_MODE safety net that serves the last good
cached response for a request when the live call fails or times out."""

from __future__ import annotations

import asyncio

import pytest

from app import democache


@pytest.fixture(autouse=True)
def isolated_cache_file(tmp_path, monkeypatch):
    """Point the module at a throwaway cache file so tests don't touch the real one."""
    monkeypatch.setattr(democache, "DEMO_CACHE_PATH", tmp_path / "demo_cache.json")


def test_disabled_runs_live_and_tags_not_cached():
    result = democache.with_fallback("diagnose", {"a": 1}, lambda: {"x": 1}, _DummyExecutor(), enabled=False)
    assert result == {"x": 1, "cached": False}


def test_enabled_success_is_cached_for_next_failure():
    payload = {"alert_text": "db down"}
    democache.with_fallback("diagnose", payload, lambda: {"root_cause": "pool"}, _DummyExecutor(), enabled=True)

    def boom():
        raise RuntimeError("groq unreachable")

    result = democache.with_fallback("diagnose", payload, boom, _DummyExecutor(), enabled=True)
    assert result == {"root_cause": "pool", "cached": True}


def test_enabled_failure_with_no_cache_entry_raises():
    def boom():
        raise RuntimeError("groq unreachable")

    with pytest.raises(RuntimeError):
        democache.with_fallback("diagnose", {"never": "seen"}, boom, _DummyExecutor(), enabled=True)


def test_different_payloads_get_different_cache_entries():
    democache.with_fallback("diagnose", {"alert_text": "a"}, lambda: {"x": "A"}, _DummyExecutor(), enabled=True)
    democache.with_fallback("diagnose", {"alert_text": "b"}, lambda: {"x": "B"}, _DummyExecutor(), enabled=True)

    def boom():
        raise RuntimeError("down")

    result_a = democache.with_fallback("diagnose", {"alert_text": "a"}, boom, _DummyExecutor(), enabled=True)
    result_b = democache.with_fallback("diagnose", {"alert_text": "b"}, boom, _DummyExecutor(), enabled=True)
    assert result_a["x"] == "A"
    assert result_b["x"] == "B"


def test_async_fallback_serves_cache_on_failure():
    payload = {"alert_text": "db down"}

    async def ok():
        return {"root_cause": "pool"}

    asyncio.run(democache.with_fallback_async("compare", payload, ok, enabled=True))

    async def boom():
        raise RuntimeError("groq unreachable")

    result = asyncio.run(democache.with_fallback_async("compare", payload, boom, enabled=True))
    assert result == {"root_cause": "pool", "cached": True}


class _DummyExecutor:
    """A minimal stand-in for concurrent.futures.Executor that runs synchronously."""

    def submit(self, fn, *args, **kwargs):
        future: "_DummyFuture" = _DummyFuture()
        try:
            future.set_result(fn(*args, **kwargs))
        except Exception as exc:  # noqa: BLE001 - deliberately re-raised via the future
            future.set_exception(exc)
        return future


class _DummyFuture:
    def __init__(self) -> None:
        self._result = None
        self._exception: Exception | None = None

    def set_result(self, result) -> None:
        self._result = result

    def set_exception(self, exc: Exception) -> None:
        self._exception = exc

    def result(self, timeout=None):
        if self._exception is not None:
            raise self._exception
        return self._result
