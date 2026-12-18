"""Pre-mortem mode: given a PR/deploy description, warn if similar changes
caused outages before.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from app.llm import chat_json
from app.memory import MemoryServiceError, get_memory_service
from app.schemas import EvidenceItem, RiskAssessment

logger = logging.getLogger("app.agents.premortem")

MAX_CONFIDENCE_WITHOUT_MEMORY = 0.4

SYSTEM_PROMPT = (
    "You are a pre-mortem risk assessor for Acme Pay's deploy pipeline. Given a proposed PR/deploy, "
    "assess the risk that it causes a production incident, using any provided history of similar past "
    "changes. If relevant history is provided, only cite a deploy_id or incident_id in "
    "similar_past_changes if it literally appears in that history. "
    "If no history is provided, similar_past_changes must be an empty list, your confidence must be at "
    f"most {MAX_CONFIDENCE_WITHOUT_MEMORY}, and your reasons must explicitly say this assessment relies on "
    "no historical evidence. "
    "Acme Pay has repeatedly been burned by: Friday deploys that shrink a database connection pool "
    "(ledger-db connection timeouts), cache TTL reductions on hot endpoints (cache stampedes), and "
    "signing-key rotations that skip the verification-everywhere-first order (mass 401s) — weigh changes "
    "that resemble these as higher risk even without an exact historical match. "
    "Never recommend restarting the ledger-db primary without explicit human approval."
)

REFLECT_QUERY = "Have similar deploys or config changes caused incidents before? What happened, and how risky is this change?"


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


def _day_label(planned_time: str) -> str:
    try:
        dt = datetime.fromisoformat(planned_time)
    except ValueError:
        return planned_time
    return f"{dt.strftime('%A, %Y-%m-%d %H:%M')} ({dt.tzinfo or 'no tz'})"


def _build_user_prompt(pr_title: str, pr_description: str, service: str, planned_time: str,
                        memory_context: str | None) -> str:
    parts = [
        f"Service: {service}",
        f"Planned deploy time: {_day_label(planned_time)}",
        f"PR title: {pr_title}",
        f"PR description:\n{pr_description}",
    ]
    if memory_context is not None:
        parts.append(f"\nRelevant history recalled from memory:\n{memory_context}")
    else:
        parts.append(
            "\nNo memory/history is available for this request; assess from the PR alone. Your confidence "
            f"must be at most {MAX_CONFIDENCE_WITHOUT_MEMORY}, and your reasons must explicitly state that "
            "there is no historical evidence available."
        )
    return "\n".join(parts)


def assess(pr_title: str, pr_description: str, service: str, planned_time: str, memory_on: bool) -> RiskAssessment:
    """Assess the risk of a proposed deploy. With memory_on, grounds the assessment in recalled
    past deploys/incidents; with memory_on=False, the LLM sees the same prompt minus that history."""
    evidence: list[dict[str, Any]] = []
    memory_context: str | None = None

    if memory_on:
        memory = get_memory_service()
        query = f"{service} deploy: {pr_title}\n{pr_description}"
        try:
            evidence = memory.recall_similar(query, k=6)
        except MemoryServiceError as exc:
            logger.warning("premortem: recall_similar failed, continuing without it: %s", exc)
            evidence = []

        reflection = ""
        try:
            reflection = memory.reflect(REFLECT_QUERY, context=query)
        except MemoryServiceError as exc:
            logger.warning("premortem: reflect failed, continuing without it: %s", exc)

        memory_context = _format_memory_context(evidence, reflection)

    user_prompt = _build_user_prompt(pr_title, pr_description, service, planned_time, memory_context)
    result = chat_json(SYSTEM_PROMPT, user_prompt, RiskAssessment)

    result.memory_used = memory_on
    result.evidence = [EvidenceItem(text=e["text"], type=e["type"]) for e in evidence]
    if not memory_on:
        result.similar_past_changes = []
        result.confidence = min(result.confidence, MAX_CONFIDENCE_WITHOUT_MEMORY)

    return result
