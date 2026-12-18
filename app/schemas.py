"""Pydantic request/response models for the API and the Groq LLM calls.

Every LLM-facing output schema gives every field a safe default, so `Schema()`
(no args) is itself a valid, safe fallback response — see app/llm.chat_json.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# --------------------------------------------------------------------------- #
# Shared
# --------------------------------------------------------------------------- #


class EvidenceItem(BaseModel):
    """One piece of memory recalled from Hindsight, shown in the UI as "why"."""

    text: str
    type: str


# --------------------------------------------------------------------------- #
# Firefighter mode
# --------------------------------------------------------------------------- #


class MatchedIncident(BaseModel):
    id: str
    similarity_reason: str
    past_fix: str
    time_to_resolve: str


class Diagnosis(BaseModel):
    """Firefighter-mode output: what's likely wrong, and what past incidents say to do."""

    likely_root_cause: str = "Unable to determine a root cause automatically; escalate to a human SRE."
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    matched_incidents: list[MatchedIncident] = Field(default_factory=list)
    recommended_steps: list[str] = Field(
        default_factory=lambda: ["Escalate to the on-call human SRE immediately."]
    )
    estimated_time_saved_minutes: int = 0
    memory_used: bool = False
    evidence: list[EvidenceItem] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Pre-mortem mode
# --------------------------------------------------------------------------- #


class SimilarPastChange(BaseModel):
    deploy_id: str
    incident_id: str
    what_happened: str


class RiskAssessment(BaseModel):
    """Pre-mortem-mode output: how risky a proposed deploy looks, given history."""

    risk_level: Literal["low", "medium", "high"] = "medium"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reasons: list[str] = Field(
        default_factory=lambda: ["Unable to assess risk automatically; defaulting to medium risk pending human review."]
    )
    similar_past_changes: list[SimilarPastChange] = Field(default_factory=list)
    recommendation: Literal["ship", "ship_with_guardrails", "delay"] = "delay"
    rollback_plan: str = "No rollback plan could be generated automatically; prepare a manual rollback before shipping."
    memory_used: bool = False
    evidence: list[EvidenceItem] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Learner mode
# --------------------------------------------------------------------------- #


class PostMortemDraft(BaseModel):
    """A short, LLM-written post-mortem for a newly resolved incident."""

    summary: str = "Post-mortem generation failed; please write this post-mortem manually."
    lessons_learned: list[str] = Field(default_factory=list)
    action_items: list[str] = Field(default_factory=list)


class TimelineStep(BaseModel):
    time: str
    actor: str
    action: str


class IncidentInput(BaseModel):
    """A newly resolved incident, as reported by the on-call responder."""

    service: str
    severity: Literal["SEV1", "SEV2", "SEV3"]
    alert_text: str
    start: str
    end: str
    logs: list[str] = Field(default_factory=list)
    timeline: list[TimelineStep] = Field(default_factory=list)
    linked_deploy_id: str | None = None


# --------------------------------------------------------------------------- #
# API request bodies
# --------------------------------------------------------------------------- #


class DiagnoseRequest(BaseModel):
    alert_text: str
    logs: list[str] = Field(default_factory=list)
    memory_on: bool = True


class PremortemRequest(BaseModel):
    pr_title: str
    pr_description: str
    service: str
    planned_time: str
    memory_on: bool = True


class ResolveRequest(BaseModel):
    incident: IncidentInput
    actual_root_cause: str
    actual_fix: str
