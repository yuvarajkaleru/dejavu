"""All Groq LLM calls live here: prompting, retries, JSON parsing, fallbacks.

chat_json() is the only way the rest of the app talks to Groq. It always
returns a valid instance of the requested schema: on a parse/validation
error it retries with a repair prompt, and if that's exhausted it returns
the schema's own safe default (every field here has one) instead of raising,
so a bad LLM response never turns into a 500 during a demo.
"""

from __future__ import annotations

import json
import logging
import time
from typing import TypeVar

import groq
from pydantic import BaseModel, ValidationError

from app.config import settings

logger = logging.getLogger("app.llm")

ModelT = TypeVar("ModelT", bound=BaseModel)

TEMPERATURE = 0.2
MAX_RETRIES = 2

_client = groq.Groq(api_key=settings.groq_api_key)


def _schema_hint(schema: type[BaseModel]) -> str:
    """The schema's full JSON Schema (incl. nested $defs), so the model is told the
    exact field names at every level, not just the outer ones."""
    return json.dumps(schema.model_json_schema())


def chat_json(system: str, user: str, schema: type[ModelT]) -> ModelT:
    """Call Groq, parse its reply as JSON, and validate it against `schema`.

    On invalid JSON or a schema mismatch, retries up to MAX_RETRIES times with a
    repair prompt describing the error. On a Groq API error, retries the same
    request up to MAX_RETRIES times. If every attempt fails, returns `schema()`
    (every field here has a safe default) rather than raising.
    """
    messages: list[dict[str, str]] = [
        {
            "role": "system",
            "content": (
                f"{system}\n\nRespond with a single JSON object only, that strictly matches this JSON Schema "
                f"— use these exact field names, including inside nested objects and array items; do not "
                f"invent different names: {_schema_hint(schema)}"
            ),
        },
        {"role": "user", "content": user},
    ]

    start = time.monotonic()
    last_error: Exception | None = None
    raw_content = ""

    for attempt in range(MAX_RETRIES + 1):
        try:
            response = _client.chat.completions.create(
                model=settings.groq_model,
                messages=messages,
                temperature=TEMPERATURE,
                response_format={"type": "json_object"},
            )
            raw_content = response.choices[0].message.content or ""
            data = json.loads(raw_content)
            result = schema.model_validate(data)
            latency = time.monotonic() - start
            logger.info(
                "chat_json ok: schema=%s attempt=%d/%d latency=%.2fs",
                schema.__name__, attempt + 1, MAX_RETRIES + 1, latency,
            )
            return result
        except (json.JSONDecodeError, ValidationError) as exc:
            last_error = exc
            logger.warning(
                "chat_json parse/validation error: schema=%s attempt=%d/%d error=%s",
                schema.__name__, attempt + 1, MAX_RETRIES + 1, exc,
            )
            messages.append({"role": "assistant", "content": raw_content})
            messages.append({
                "role": "user",
                "content": (
                    f"That response was not valid JSON matching the required schema. "
                    f"Error: {exc}. Reply again with ONLY the corrected JSON object, nothing else."
                ),
            })
        except groq.GroqError as exc:
            last_error = exc
            logger.warning(
                "chat_json Groq API error: schema=%s attempt=%d/%d error=%s",
                schema.__name__, attempt + 1, MAX_RETRIES + 1, exc,
            )

    latency = time.monotonic() - start
    logger.error(
        "chat_json exhausted retries, returning fallback: schema=%s retries=%d latency=%.2fs last_error=%s",
        schema.__name__, MAX_RETRIES, latency, last_error,
    )
    return schema()
