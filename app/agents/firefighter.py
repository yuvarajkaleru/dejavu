"""Firefighter mode: given an alert/error log, recall similar past incidents
and return root cause, matching incident IDs, the fix that worked, and
time-to-fix.
"""

from __future__ import annotations

import logging
from typing import Any

from app.llm import chat_json
from app.memory import MemoryServiceError, get_memory_service
from app.schemas import Diagnosis, EvidenceItem

logger = logging.getLogger("app.agents.firefighter")

MAX_CONFIDENCE_WITHOUT_MEMORY = 0.4

SYSTEM_PROMPT = (
    "You are a senior on-call SRE assistant for Acme Pay, a fintech payments company. "
    "Given a production alert and log lines, diagnose the likely root cause and give concrete, "
    "actionable next steps for the on-call responder. "
    "If relevant history recalled from memory is provided, ground your diagnosis in it: only cite an "
    "incident ID in matched_incidents if it literally appears in that history, and describe the past_fix "
    "and time_to_resolve it actually reports. "
    "List EVERY distinct past incident ID in the recalled history whose symptoms or root cause match this "
    "alert - not just the single closest one. If the history shows the same underlying pattern (e.g. the "
    "same kind of config change causing the same kind of failure) across 3 or 4 different incidents, "
    "matched_incidents must include all of them, each with its own similarity_reason, past_fix, and "
    "time_to_resolve; do not stop at the first or best match. "
    "If no history is provided, matched_incidents must be an empty list, your confidence must be at most "
    f"{MAX_CONFIDENCE_WITHOUT_MEMORY}, and your likely_root_cause must explicitly say this diagnosis relies "
    "on no historical evidence. "
    "Never recommend restarting the ledger-db primary without explicit human approval, even if a past "
    "incident was fixed that way."
)

REFLECT_QUERY = "Given this alert, which past incidents match, what was the root cause and fix?"


def _format_memory_context(evidence: list[dict[str, Any]], reflection: str) -> str:
    if not evidence and not reflection:
        return "(no relevant memories found)"
    lines = [
        f"- [{item.get('document_id') or item['type']}] ({item['type']}) {item['text']}" for item in evidence
    ]
    block = "\n".join(lines) if lines else "(no individual memories recalled)"
    if reflection:
        block += f"\n\nReflection (synthesized answer from memory): {reflection}"
    return block


def _build_user_prompt(alert_text: str, logs: list[str], memory_context: str | None) -> str:
    log_block = "\n".join(logs) if logs else "(no log lines provided)"
    parts = [
        f"Alert:\n{alert_text}",
        f"\nLog lines:\n{log_block}",
    ]
    if memory_context is not None:
        parts.append(f"\nRelevant history recalled from memory:\n{memory_context}")
    else:
        parts.append(
            "\nNo memory/history is available for this request; diagnose from the alert and logs alone. "
            f"Your confidence must be at most {MAX_CONFIDENCE_WITHOUT_MEMORY}, and likely_root_cause must "
            "explicitly state that there is no historical evidence available."
        )
    return "\n".join(parts)


def diagnose(alert_text: str, logs: list[str], memory_on: bool) -> Diagnosis:
    """Diagnose an alert. With memory_on, grounds the diagnosis in recalled past incidents;
    with memory_on=False, the LLM sees the exact same prompt minus that history."""
    evidence: list[dict[str, Any]] = []
    memory_context: str | None = None

    if memory_on:
        memory = get_memory_service()
        query = f"{alert_text}\n" + "\n".join(logs[:10])
        try:
            evidence = memory.recall_similar(query, k=10)
        except MemoryServiceError as exc:
            logger.warning("firefighter: recall_similar failed, continuing without it: %s", exc)
            evidence = []

        reflection = ""
        try:
            reflection = memory.reflect(REFLECT_QUERY, context=query)
        except MemoryServiceError as exc:
            logger.warning("firefighter: reflect failed, continuing without it: %s", exc)

        memory_context = _format_memory_context(evidence, reflection)

    user_prompt = _build_user_prompt(alert_text, logs, memory_context)
    result = chat_json(SYSTEM_PROMPT, user_prompt, Diagnosis)

    # memory_used/evidence are facts we control, not the LLM's to guess.
    result.memory_used = memory_on
    result.evidence = [EvidenceItem(text=e["text"], type=e["type"]) for e in evidence]
    if not memory_on:
        result.matched_incidents = []
        result.estimated_time_saved_minutes = 0
        result.confidence = min(result.confidence, MAX_CONFIDENCE_WITHOUT_MEMORY)

    return result
