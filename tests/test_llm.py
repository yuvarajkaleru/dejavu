"""Tests for app.llm.chat_json: valid JSON, invalid JSON -> repair, and
total failure -> safe fallback. Groq is mocked throughout; no network calls."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import groq
import pytest
from pydantic import BaseModel

from app import llm


class DummySchema(BaseModel):
    foo: str = "fallback_foo"
    bar: int = 0


def _fake_completion(content: str) -> SimpleNamespace:
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


@pytest.fixture
def mock_create(monkeypatch):
    mock = MagicMock()
    monkeypatch.setattr(llm._client.chat.completions, "create", mock)
    return mock


def test_valid_json_on_first_attempt(mock_create):
    mock_create.return_value = _fake_completion('{"foo": "ok", "bar": 1}')

    result = llm.chat_json("system prompt", "user prompt", DummySchema)

    assert result == DummySchema(foo="ok", bar=1)
    assert mock_create.call_count == 1


def test_invalid_json_then_repair_succeeds(mock_create):
    mock_create.side_effect = [
        _fake_completion("not valid json at all"),
        _fake_completion('{"foo": "fixed", "bar": 2}'),
    ]

    result = llm.chat_json("system prompt", "user prompt", DummySchema)

    assert result == DummySchema(foo="fixed", bar=2)
    assert mock_create.call_count == 2
    # the repair attempt's messages must include the broken reply and an error-repair instruction
    repair_call_messages = mock_create.call_args_list[1].kwargs["messages"]
    assert any("not valid json at all" in m["content"] for m in repair_call_messages)
    assert any("not valid JSON" in m["content"] for m in repair_call_messages if m["role"] == "user")


def test_total_failure_returns_safe_fallback(mock_create):
    mock_create.return_value = _fake_completion("still not valid json")

    result = llm.chat_json("system prompt", "user prompt", DummySchema)

    assert result == DummySchema()  # schema's own defaults, untouched
    assert mock_create.call_count == llm.MAX_RETRIES + 1


def test_groq_api_error_then_recovers(mock_create):
    mock_create.side_effect = [
        groq.APIConnectionError(request=MagicMock()),
        _fake_completion('{"foo": "recovered", "bar": 3}'),
    ]

    result = llm.chat_json("system prompt", "user prompt", DummySchema)

    assert result == DummySchema(foo="recovered", bar=3)
    assert mock_create.call_count == 2


def test_groq_api_error_every_attempt_returns_fallback(mock_create):
    mock_create.side_effect = groq.APIConnectionError(request=MagicMock())

    result = llm.chat_json("system prompt", "user prompt", DummySchema)

    assert result == DummySchema()
    assert mock_create.call_count == llm.MAX_RETRIES + 1
