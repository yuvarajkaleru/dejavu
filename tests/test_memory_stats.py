"""Regression tests for MemoryService.get_stats(): a failure in one Hindsight-backed
field must degrade to None on its own, never take the whole response down - including
the purely-local fields (bank_id, local_counts, last_seeded_at), which need no network
call at all. Hindsight itself is mocked throughout; no real network calls."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from app.memory import MemoryService


@pytest.fixture
def memory_service(tmp_path):
    service = MemoryService(
        state_path=tmp_path / "seed_state.json",
        patterns_cache_path=tmp_path / "patterns_cache.json",
    )
    service._client = MagicMock()
    return service


def test_incidents_remembered_degrades_on_a_non_api_exception(memory_service):
    """list_documents raising something other than ApiException (a connection-level
    failure, a timeout, the historical aiohttp event-loop crash) must not prevent the
    rest of get_stats() from returning."""
    memory_service._client.list_documents.side_effect = RuntimeError("connection reset")
    memory_service._client.list_memories.return_value = MagicMock(total=42)

    stats = memory_service.get_stats()

    assert stats["bank_id"] == memory_service.bank_id
    assert stats["incidents_remembered"] is None
    assert stats["hindsight_total_memory_units"] == 42


def test_memory_units_degrades_without_losing_local_fields(memory_service):
    memory_service._client.list_documents.return_value = MagicMock(items=[])
    memory_service._client.list_memories.side_effect = RuntimeError("timeout")

    stats = memory_service.get_stats()

    assert stats["bank_id"] == memory_service.bank_id
    assert stats["incidents_remembered"] == 0
    assert stats["hindsight_total_memory_units"] is None
    assert "hindsight_error" in stats


def test_get_stats_always_returns_local_fields_even_during_a_total_outage(memory_service):
    """The bug this guards against: incidents_remembered used to be computed inside
    the same dict literal as bank_id/local_counts/last_seeded_at, so one flaky
    Hindsight call raised before the literal finished evaluating and get_stats()
    never returned anything at all - leaving the Memory Timeline tab's header counter
    (populated by an earlier, separate, successful call) looking fine while every
    other stat stayed stuck on its placeholder forever."""
    memory_service._client.list_documents.side_effect = RuntimeError("DNS failure")
    memory_service._client.list_memories.side_effect = RuntimeError("DNS failure")

    stats = memory_service.get_stats()

    assert stats["bank_id"] == memory_service.bank_id
    assert stats["local_counts"] == {}
    assert stats["incidents_remembered"] is None
    assert stats["hindsight_total_memory_units"] is None
