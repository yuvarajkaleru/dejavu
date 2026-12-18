"""Demo-safety cache: a fallback for live judging.

When settings.demo_mode is on, each successful agent response is cached to
data/demo_cache.json, keyed on the exact request it answered. If Groq or
Hindsight then fails, or a request runs past DEMO_TIMEOUT_SECONDS, the last
good cached response for that exact request is served instead (marked
"cached": true) - a live demo never has to show an error or hang on a flaky
network.

This is a second, outer safety net on top of app.llm.chat_json's own
retry-then-fallback: chat_json always returns *a* valid response, but during
a demo a generic fallback ("escalate to a human SRE") looks like a bug. This
module instead replays the last real, good-looking response for that same
input.

Outside DEMO_MODE this module does nothing: callers get the live response,
unwrapped, same as always.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import threading
from concurrent.futures import Executor
from pathlib import Path
from typing import Any, Awaitable, Callable

logger = logging.getLogger("app.democache")

DEMO_CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "demo_cache.json"
DEMO_TIMEOUT_SECONDS = 20.0

_lock = threading.Lock()


def _cache_key(kind: str, payload: dict[str, Any]) -> str:
    """A stable key for one (endpoint kind, request payload) pair, independent of
    dict key order - the same demo alert/PR always hits the same cache entry."""
    blob = json.dumps({"kind": kind, "payload": payload}, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _read_all() -> dict[str, Any]:
    """The whole on-disk cache, keyed by _cache_key. An empty or missing/malformed
    file reads as no entries, never an error."""
    if not DEMO_CACHE_PATH.exists():
        return {}
    try:
        return json.loads(DEMO_CACHE_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _write_all(data: dict[str, Any]) -> None:
    """Overwrite the whole on-disk cache."""
    DEMO_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    DEMO_CACHE_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _load(kind: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    """The last good cached response for this exact (kind, payload), if any."""
    with _lock:
        return _read_all().get(_cache_key(kind, payload))


def _save(kind: str, payload: dict[str, Any], response: dict[str, Any]) -> None:
    """Remember a good live response for this exact (kind, payload), to fall back to."""
    with _lock:
        data = _read_all()
        data[_cache_key(kind, payload)] = response
        _write_all(data)


def with_fallback(
    kind: str,
    payload: dict[str, Any],
    run: Callable[[], dict[str, Any]],
    executor: Executor,
    enabled: bool,
) -> dict[str, Any]:
    """Run `run()`, for a sync FastAPI route. If `enabled` (DEMO_MODE) and it raises
    or exceeds DEMO_TIMEOUT_SECONDS, serve the last cached good response for this
    exact (kind, payload) instead, marked "cached": true. On success, cache the
    result. Disabled, or with no usable cache entry on failure, the caller's own
    error handling applies (the exception propagates unchanged)."""
    if not enabled:
        return {**run(), "cached": False}

    future = executor.submit(run)
    try:
        result = future.result(timeout=DEMO_TIMEOUT_SECONDS)
    except Exception as exc:
        cached = _load(kind, payload)
        if cached is not None:
            logger.warning("DEMO_MODE: %s failed/timed out (%s); serving cached response", kind, exc)
            return {**cached, "cached": True}
        raise
    result = {**result, "cached": False}
    _save(kind, payload, result)
    return result


async def with_fallback_async(
    kind: str,
    payload: dict[str, Any],
    run: Callable[[], Awaitable[dict[str, Any]]],
    enabled: bool,
) -> dict[str, Any]:
    """Async equivalent of with_fallback, for a FastAPI route that already awaits
    its own concurrent work (e.g. /api/compare's parallel ON/OFF diagnose calls)."""
    if not enabled:
        return {**(await run()), "cached": False}

    try:
        result = await asyncio.wait_for(run(), timeout=DEMO_TIMEOUT_SECONDS)
    except Exception as exc:
        cached = _load(kind, payload)
        if cached is not None:
            logger.warning("DEMO_MODE: %s failed/timed out (%s); serving cached response", kind, exc)
            return {**cached, "cached": True}
        raise
    result = {**result, "cached": False}
    _save(kind, payload, result)
    return result
