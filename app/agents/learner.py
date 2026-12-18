"""Turns a resolved incident into a post-mortem and retains it into memory."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.llm import chat_json
from app.memory import get_memory_service
from app.schemas import IncidentInput, PostMortemDraft

logger = logging.getLogger("app.agents.learner")

SYSTEM_PROMPT = (
    "You are a senior SRE writing a short, blameless post-mortem for a just-resolved production "
    "incident at Acme Pay, a fintech payments company. Write a 2-4 sentence summary, 1-3 lessons "
    "learned, and 1-3 concrete action items that would prevent a recurrence."
)


def _resolve_minutes(start: str, end: str) -> int:
    try:
        return round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 60)
    except ValueError:
        return 0


def _build_user_prompt(incident: IncidentInput, actual_root_cause: str, actual_fix: str) -> str:
    return (
        f"Incident on {incident.service} ({incident.severity}).\n"
        f"Alert: {incident.alert_text}\n"
        f"Started: {incident.start}, resolved: {incident.end}.\n"
        f"Actual root cause: {actual_root_cause}\n"
        f"Actual fix applied: {actual_fix}"
    )


def resolve(incident_input: IncidentInput, actual_root_cause: str, actual_fix: str) -> dict[str, Any]:
    """Draft a post-mortem for a newly resolved incident with the LLM, then retain both the
    incident and its post-mortem into Hindsight (post-mortem timestamped `now`, per CLAUDE.md)."""
    incident_id = f"INC-{datetime.now(tz=timezone.utc).strftime('%Y%m%d%H%M%S')}"

    draft = chat_json(
        SYSTEM_PROMPT,
        _build_user_prompt(incident_input, actual_root_cause, actual_fix),
        PostMortemDraft,
    )
    post_mortem_text = draft.summary
    if draft.lessons_learned:
        post_mortem_text += " Lessons learned: " + "; ".join(draft.lessons_learned) + "."
    if draft.action_items:
        post_mortem_text += " Action items: " + "; ".join(draft.action_items) + "."

    incident_record = {
        "id": incident_id,
        "service": incident_input.service,
        "severity": incident_input.severity,
        "start": incident_input.start,
        "end": incident_input.end,
        "alert_text": incident_input.alert_text,
        "logs": incident_input.logs,
        "timeline": [step.model_dump() for step in incident_input.timeline],
        "root_cause": actual_root_cause,
        "fix_applied": actual_fix,
        "linked_deploy_id": incident_input.linked_deploy_id,
        "time_to_resolve_minutes": _resolve_minutes(incident_input.start, incident_input.end),
        "post_mortem": post_mortem_text,
    }

    memory = get_memory_service()
    memory.retain_incident(incident_record)

    now_iso = datetime.now(tz=timezone.utc).isoformat()
    postmortem_record = {**incident_record, "end": now_iso}
    memory.retain_postmortem(postmortem_record)

    logger.info("learner: retained incident %s and its post-mortem", incident_id)
    return {"id": incident_id, "post_mortem": draft}
