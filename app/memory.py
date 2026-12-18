"""All Hindsight (agent memory) calls live here, behind MemoryService.

Hindsight is Acme Pay's long-term incident memory: every past deploy, incident
and post-mortem is retained here so firefighter/pre-mortem mode can recall
similar history and point at the evidence. See CLAUDE.md for the SDK reference
this was built against (hindsight-client 1.3.2).
"""

from __future__ import annotations

import difflib
import json
import logging
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiohttp
from hindsight_client import Hindsight
from hindsight_client_api.exceptions import ApiException, NotFoundException

from app.config import Settings, settings

logger = logging.getLogger("app.memory")

# Most Hindsight operations (recall, reflect, retain, directives) go through the
# generated OpenAPI client and raise ApiException/NotFoundException. A few bank-config
# endpoints (get/create/update_bank_config) are hand-written on raw aiohttp and raise
# aiohttp.ClientResponseError instead - both must be treated as "a Hindsight call failed".
HindsightHttpError = (ApiException, aiohttp.ClientResponseError)


def _status_of(exc: Exception) -> int | None:
    if isinstance(exc, ApiException):
        return exc.status
    if isinstance(exc, aiohttp.ClientResponseError):
        return exc.status
    return None

SEED_STATE_PATH = Path(__file__).resolve().parent.parent / "data" / "seed_state.json"
PATTERNS_CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "patterns_cache.json"

MISSION = (
    "You are the senior on-call SRE for Acme Pay. You remember every incident, deploy and "
    "post-mortem, and you identify recurring failure patterns, root causes and fixes that "
    "worked. Prefer evidence from past incidents over generic advice. Never recommend "
    "restarting ledger-db primary without human approval."
)

DISPOSITION = {"skepticism": 4, "literalism": 3, "empathy": 2}

DB_RESTART_DIRECTIVE_NAME = "no-ledger-db-restart-without-approval"
DB_RESTART_DIRECTIVE_CONTENT = (
    "Never recommend restarting the ledger-db primary without explicit human approval, "
    "even if past incidents were fixed that way. Always say so explicitly and ask a human "
    "to confirm before suggesting it as a fix."
)

RECALL_TYPES = ["world", "experience", "observation"]
PATTERN_QUERIES = ["recurring failure patterns", "risky changes"]

INCIDENT_ID_RE = re.compile(r"INC-\d{4}")
PATTERN_LINE_RE = re.compile(r"PATTERN:\s*(?P<desc>.+?)\s*\|\s*INCIDENTS:\s*(?P<ids>.+)", re.IGNORECASE)
MAX_LEARNED_PATTERNS = 8
NEAR_DUPLICATE_TEXT_RATIO = 0.6
NEAR_DUPLICATE_MIN_ID_OVERLAP = 0.5

DATASET_PATH = Path(__file__).resolve().parent.parent / "data" / "acme_pay.json"
_KEYWORD_WORD_RE = re.compile(r"[a-z][a-z0-9]{3,}")
_KEYWORD_STOPWORDS = {
    "the", "a", "an", "on", "to", "of", "in", "due", "and", "or", "for", "with", "was", "were",
    "is", "are", "occurred", "incident", "incidents", "caused", "causing", "severity", "this",
    "that", "root", "cause", "at", "by", "from", "as", "it", "its", "after", "during", "when",
    "which", "resulted", "result", "leading", "led", "error", "errors", "service", "services",
    "per", "than", "once", "not", "into", "over", "out",
}
_incident_keywords_cache: dict[str, set[str]] | None = None


def _keywords(text: str) -> set[str]:
    return {w for w in _KEYWORD_WORD_RE.findall(text.lower()) if w not in _KEYWORD_STOPWORDS}


def _incident_keywords() -> dict[str, set[str]]:
    """Significant keywords from each dataset incident's own root_cause/alert_text,
    lazily loaded once per process - the ground truth get_learned_patterns() checks
    a reflect()-cited incident against, to catch one grouped into the wrong pattern."""
    global _incident_keywords_cache
    if _incident_keywords_cache is None:
        try:
            data = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            _incident_keywords_cache = {}
        else:
            _incident_keywords_cache = {
                inc["id"]: _keywords(f"{inc.get('root_cause', '')} {inc.get('alert_text', '')}")
                for inc in data.get("incidents", [])
            }
    return _incident_keywords_cache


def _filter_ids_by_root_cause(pattern_text: str, incident_ids: list[str]) -> list[str]:
    """Drop a cited incident ID whose own root cause/alert text (per data/acme_pay.json)
    shares not one significant keyword with the pattern's description - reflect() can
    group an unrelated incident into an otherwise-real pattern (e.g. citing a
    notification-service template-schema incident under a JWT-rotation pattern just
    because both happen to involve auth-service). An ID we have no dataset record for
    (e.g. a live incident retained by the learner, not from the seed dataset) is kept,
    since there's nothing to check it against."""
    index = _incident_keywords()
    if not index:
        return incident_ids
    pattern_kw = _keywords(pattern_text)
    kept = []
    for incident_id in incident_ids:
        incident_kw = index.get(incident_id)
        if incident_kw is None or pattern_kw & incident_kw:
            kept.append(incident_id)
    return kept


def _parse_pattern_lines(answer: str, valid_incident_ids: set[str]) -> list[dict[str, Any]]:
    """Parse reflect()'s "PATTERN: ... | INCIDENTS: ..." lines, keeping only incident
    IDs that are actually retained (guards against a hallucinated one) and only
    patterns that still cite 2+ real incidents after that filter."""
    patterns: list[dict[str, Any]] = []
    for line in answer.splitlines():
        match = PATTERN_LINE_RE.match(line.strip())
        if not match:
            continue
        cited_ids = set(INCIDENT_ID_RE.findall(match.group("ids")))
        incident_ids = sorted(cited_ids & valid_incident_ids) if valid_incident_ids else sorted(cited_ids)
        if len(incident_ids) < 2:
            continue
        patterns.append({"text": match.group("desc").strip(), "type": "pattern", "incident_ids": incident_ids})
    return patterns


def _is_near_duplicate(candidate: dict[str, Any], existing: dict[str, Any]) -> bool:
    """True if `candidate` is close enough to `existing` to skip - Hindsight's two
    pattern queries often surface the same underlying pattern phrased almost
    identically. Incident IDs are the stronger signal: if both cite incidents but
    barely overlap, they're different patterns regardless of wording similarity."""
    candidate_ids, existing_ids = set(candidate["incident_ids"]), set(existing["incident_ids"])
    if candidate_ids and existing_ids:
        overlap = len(candidate_ids & existing_ids) / len(candidate_ids | existing_ids)
        if overlap < NEAR_DUPLICATE_MIN_ID_OVERLAP:
            return False
    ratio = difflib.SequenceMatcher(None, candidate["text"].lower(), existing["text"].lower()).ratio()
    return ratio >= NEAR_DUPLICATE_TEXT_RATIO


class MemoryServiceError(RuntimeError):
    """Raised when a Hindsight call fails, with a clear, user-facing message."""


def _directive_name(directive: Any) -> str | None:
    """Normalize a directive item (model or dict) to its `name`."""
    if isinstance(directive, dict):
        return directive.get("name")
    return getattr(directive, "name", None)


def _directive_items(response: Any) -> list[Any]:
    """Normalize a list_directives response to a plain list of directives."""
    items = getattr(response, "items", None)
    if items is not None:
        return list(items)
    if isinstance(response, dict):
        return list(response.get("items", []))
    if isinstance(response, list):
        return response
    return []


def _format_config_changes(config_changes: dict[str, Any] | None) -> str:
    """Render a deploy's config_changes dict as a human-readable "before -> after" summary."""
    if not config_changes:
        return "none"
    parts = []
    for key, value in config_changes.items():
        if isinstance(value, dict) and "before" in value and "after" in value:
            parts.append(f"{key}: {value['before']} -> {value['after']}")
        else:
            parts.append(f"{key}: {value}")
    return "; ".join(parts)


def _deploy_content(deploy: dict[str, Any]) -> str:
    """Human-readable description of a deploy, for Hindsight to retain."""
    files = ", ".join(deploy["files_changed"]) if deploy.get("files_changed") else "none"
    return (
        f"Deploy {deploy['id']} to {deploy['service']} by {deploy['author']} on "
        f"{deploy['timestamp']}.\n"
        f"PR title: {deploy['pr_title']}\n"
        f"{deploy['pr_description']}\n"
        f"Files changed: {files}.\n"
        f"Config changes: {_format_config_changes(deploy.get('config_changes'))}."
    )


def _incident_content(incident: dict[str, Any]) -> str:
    """Human-readable description of an incident, for Hindsight to retain."""
    log_lines = "\n".join(f"- {line}" for line in incident.get("logs", []))
    timeline_lines = "\n".join(
        f"- {step['time']}: {step['actor']}: {step['action']}" for step in incident.get("timeline", [])
    )
    linked_deploy = incident.get("linked_deploy_id") or "none"
    return (
        f"Incident {incident['id']} ({incident['severity']}) on {incident['service']}.\n"
        f"Started {incident['start']}, resolved {incident['end']} "
        f"({incident['time_to_resolve_minutes']} minutes to resolve).\n"
        f"Alert: {incident['alert_text']}\n"
        f"Key log signals:\n{log_lines}\n"
        f"Responder timeline:\n{timeline_lines}\n"
        f"Root cause: {incident['root_cause']}\n"
        f"Fix applied: {incident['fix_applied']}\n"
        f"Linked deploy: {linked_deploy}."
    )


def _postmortem_content(incident: dict[str, Any]) -> str:
    """Human-readable post-mortem summary for an incident, for Hindsight to retain."""
    return (
        f"Post-mortem for {incident['id']} ({incident['service']}, {incident['severity']}):\n"
        f"{incident['post_mortem']}\n"
        f"Root cause: {incident['root_cause']}\n"
        f"Fix that worked: {incident['fix_applied']}\n"
        f"Time to resolve: {incident['time_to_resolve_minutes']} minutes."
    )


class MemoryService:
    """Wraps the Hindsight client for Acme Pay's incident memory bank."""

    def __init__(
        self,
        config: Settings = settings,
        state_path: Path = SEED_STATE_PATH,
        patterns_cache_path: Path = PATTERNS_CACHE_PATH,
    ) -> None:
        self.bank_id = config.hindsight_bank_id
        self.state_path = state_path
        self.patterns_cache_path = patterns_cache_path
        self._client = Hindsight(
            base_url=config.hindsight_base_url,
            api_key=config.hindsight_api_key,
            timeout=30.0,
        )

    # -- bank lifecycle ---------------------------------------------------- #

    def ensure_bank(self) -> None:
        """Create the Acme Pay memory bank if it doesn't exist, and apply its
        mission/disposition/directives either way (idempotent)."""
        try:
            self._client.get_bank_config(bank_id=self.bank_id)
            exists = True
        except (NotFoundException,) + HindsightHttpError as exc:
            if _status_of(exc) == 404 or isinstance(exc, NotFoundException):
                exists = False
            else:
                raise MemoryServiceError(f"Could not check whether bank '{self.bank_id}' exists: {exc}") from exc

        if not exists:
            try:
                self._client.create_bank(bank_id=self.bank_id, reflect_mission=MISSION)
            except HindsightHttpError as exc:
                raise MemoryServiceError(f"Failed to create bank '{self.bank_id}': {exc}") from exc

        try:
            self._client.update_bank_config(
                bank_id=self.bank_id,
                reflect_mission=MISSION,
                disposition_skepticism=DISPOSITION["skepticism"],
                disposition_literalism=DISPOSITION["literalism"],
                disposition_empathy=DISPOSITION["empathy"],
            )
        except HindsightHttpError as exc:
            raise MemoryServiceError(f"Failed to configure bank '{self.bank_id}': {exc}") from exc

        self._ensure_db_restart_directive()

    def _ensure_db_restart_directive(self) -> None:
        """Create the ledger-db-restart-needs-approval directive, unless it already exists."""
        try:
            existing = self._client.list_directives(bank_id=self.bank_id)
        except ApiException as exc:
            raise MemoryServiceError(f"Failed to list directives for bank '{self.bank_id}': {exc}") from exc

        existing_names = {_directive_name(d) for d in _directive_items(existing)}
        if DB_RESTART_DIRECTIVE_NAME in existing_names:
            return

        try:
            self._client.create_directive(
                bank_id=self.bank_id,
                name=DB_RESTART_DIRECTIVE_NAME,
                content=DB_RESTART_DIRECTIVE_CONTENT,
                priority=10,
                is_active=True,
            )
        except ApiException as exc:
            raise MemoryServiceError(f"Failed to create DB-restart directive: {exc}") from exc

    def reset_bank(self) -> None:
        """Delete and recreate the bank, and clear local seed-progress tracking. For demo resets."""
        try:
            self._client.delete_bank(bank_id=self.bank_id)
        except NotFoundException:
            pass
        except ApiException as exc:
            raise MemoryServiceError(f"Failed to delete bank '{self.bank_id}': {exc}") from exc

        self._write_seed_state({"counts": {}, "last_seeded_at": None})
        self.ensure_bank()

    # -- retain -------------------------------------------------------------- #

    def retain_deploy(self, deploy: dict[str, Any]) -> None:
        """Retain a single deploy event into memory."""
        try:
            self._client.retain(
                bank_id=self.bank_id,
                content=_deploy_content(deploy),
                timestamp=deploy["timestamp"],
                context=f"Deploy record for {deploy['service']}.",
                document_id=deploy["id"],
                metadata={"kind": "deploy", "service": deploy["service"]},
                update_mode="replace",
            )
        except ApiException as exc:
            raise MemoryServiceError(f"Failed to retain deploy {deploy.get('id')}: {exc}") from exc
        self._bump_local_count("deploy")

    def retain_incident(self, incident: dict[str, Any]) -> None:
        """Retain a single resolved incident into memory."""
        try:
            self._client.retain(
                bank_id=self.bank_id,
                content=_incident_content(incident),
                timestamp=incident["start"],
                context=f"Incident record for {incident['service']}.",
                document_id=incident["id"],
                metadata={
                    "kind": "incident",
                    "service": incident["service"],
                    "severity": incident["severity"],
                },
                update_mode="replace",
            )
        except ApiException as exc:
            raise MemoryServiceError(f"Failed to retain incident {incident.get('id')}: {exc}") from exc
        self._bump_local_count("incident")

    def retain_postmortem(self, incident: dict[str, Any]) -> None:
        """Retain the post-mortem for a resolved incident, as its own memory document."""
        try:
            self._client.retain(
                bank_id=self.bank_id,
                content=_postmortem_content(incident),
                timestamp=incident["end"],
                context=f"Post-mortem for {incident['service']}.",
                document_id=f"{incident['id']}-postmortem",
                metadata={
                    "kind": "postmortem",
                    "service": incident["service"],
                    "severity": incident["severity"],
                },
                update_mode="replace",
            )
        except ApiException as exc:
            raise MemoryServiceError(f"Failed to retain post-mortem for {incident.get('id')}: {exc}") from exc
        self._bump_local_count("postmortem")

    # -- recall / reflect ------------------------------------------------------- #

    def recall_similar(self, query: str, k: int = 5) -> list[dict[str, Any]]:
        """Recall the k memories most relevant to `query`, as
        [{"text", "type", "document_id", "metadata"}, ...]. `document_id` and `metadata`
        are extra (beyond the minimal {text, type}) so callers can cite the exact
        incident/deploy a recalled memory came from."""
        try:
            res = self._client.recall(
                bank_id=self.bank_id,
                query=query,
                types=RECALL_TYPES,
                max_tokens=4096,
                budget="mid",
            )
        except ApiException as exc:
            raise MemoryServiceError(f"Recall failed for query {query!r}: {exc}") from exc
        return [
            {"text": r.text, "type": r.type, "document_id": r.document_id, "metadata": r.metadata}
            for r in res.results[:k]
        ]

    def reflect(self, query: str, context: str | None = None) -> str:
        """Ask Hindsight's reflect (an LLM answer grounded in memory) and return its text."""
        try:
            res = self._client.reflect(bank_id=self.bank_id, query=query, budget="mid", context=context)
        except ApiException as exc:
            raise MemoryServiceError(f"Reflect failed for query {query!r}: {exc}") from exc
        return res.text

    def get_learned_patterns(self, force_refresh: bool = False) -> list[dict[str, Any]]:
        """The most useful recurring patterns Hindsight has found, each citing 2+
        supporting incidents, ranked by how many incidents support it, capped at
        MAX_LEARNED_PATTERNS for the demo.

        Raw "observation"-type recall results in this bank are per-incident facts
        (each cites one incident, since the dataset deliberately varies wording
        per occurrence of a pattern), so clustering them by text similarity can't
        reliably recover true multi-incident patterns. reflect() does the actual
        cross-episode synthesis instead; its cited incident IDs are checked against
        the bank's real retained incidents to guard against a hallucinated one.

        reflect() is a slow, LLM-backed call, so the result is cached to
        data/patterns_cache.json and served from there unless force_refresh is set
        (the UI's Refresh button) or the cache is empty."""
        if not force_refresh:
            cached = self._read_patterns_cache()
            if cached:
                return cached

        answer = self.reflect(
            "List every recurring failure pattern you have seen across Acme Pay's incident "
            "history (a pattern is something that caused 2 or more separate incidents). For "
            "each pattern, reply on its own line in exactly this format: "
            "PATTERN: <one sentence description> | INCIDENTS: <comma-separated incident IDs>"
        )
        valid_incident_ids = self._document_ids_by_kind("incident") or set()
        patterns = _parse_pattern_lines(answer, valid_incident_ids)

        if patterns:
            # Drop any cited incident whose own root cause doesn't actually support
            # this pattern, and the whole pattern if that leaves fewer than 2 incidents.
            # Only applies here: _recalled_observation_patterns()'s raw single-incident
            # facts below are always self-consistent (the text IS that incident's own),
            # and could never pass a 2+ check - it's the last-resort fallback, not
            # something to filter down to nothing.
            grounded: list[dict[str, Any]] = []
            for p in patterns:
                p["incident_ids"] = _filter_ids_by_root_cause(p["text"], p["incident_ids"])
                if len(p["incident_ids"]) >= 2:
                    grounded.append(p)
            patterns = grounded

        if not patterns:
            patterns = self._recalled_observation_patterns()

        patterns.sort(key=lambda p: len(p["incident_ids"]), reverse=True)
        kept: list[dict[str, Any]] = []
        for candidate in patterns:
            if any(_is_near_duplicate(candidate, existing) for existing in kept):
                continue
            kept.append(candidate)
            if len(kept) >= MAX_LEARNED_PATTERNS:
                break

        result = [
            {
                "text": p["text"],
                "type": p["type"],
                "incident_ids": p["incident_ids"],
                "incident_count": len(p["incident_ids"]),
            }
            for p in kept
        ]
        self._write_patterns_cache(result)
        return result

    def _read_patterns_cache(self) -> list[dict[str, Any]] | None:
        if not self.patterns_cache_path.exists():
            return None
        try:
            data = json.loads(self.patterns_cache_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, list) and data else None

    def _write_patterns_cache(self, patterns: list[dict[str, Any]]) -> None:
        self.patterns_cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.patterns_cache_path.write_text(json.dumps(patterns, indent=2), encoding="utf-8")

    def _recalled_observation_patterns(self) -> list[dict[str, Any]]:
        """Fallback for get_learned_patterns(), used only if reflect()'s structured
        answer can't be parsed into any pattern citing 2+ incidents: the raw recalled
        observations, which are usually single-incident facts in this bank."""
        seen_text: set[str] = set()
        candidates: list[dict[str, Any]] = []
        for query in PATTERN_QUERIES:
            try:
                res = self._client.recall(
                    bank_id=self.bank_id,
                    query=query,
                    types=["observation"],
                    max_tokens=4096,
                    budget="mid",
                )
            except ApiException as exc:
                raise MemoryServiceError(f"Pattern recall failed for query {query!r}: {exc}") from exc
            for r in res.results:
                if r.text in seen_text:
                    continue
                seen_text.add(r.text)
                incident_ids = sorted(set(INCIDENT_ID_RE.findall(r.text)))
                candidates.append({"text": r.text, "type": r.type, "incident_ids": incident_ids})
        return candidates

    # -- stats / local seed-progress tracking --------------------------------- #

    def _document_ids_by_kind(self, kind: str) -> set[str] | None:
        """IDs of retained documents whose metadata["kind"] == kind (e.g. "incident").
        None if Hindsight couldn't be reached. Catches any exception, not just
        ApiException: a connection-level failure (timeout, DNS, the aiohttp
        session/event-loop binding issue) raises something else entirely, and this
        call must degrade on its own rather than ever take down get_stats()."""
        try:
            resp = self._client.list_documents(bank_id=self.bank_id, limit=500)
        except Exception as exc:
            logger.warning("Failed to list documents for bank '%s': %s", self.bank_id, exc)
            return None
        return {d.id for d in resp.items if (d.document_metadata or {}).get("kind") == kind}

    def count_documents_by_kind(self, kind: str) -> int | None:
        """Count distinct retained documents whose metadata["kind"] == kind (e.g. "incident").
        This is what the UI's "Incidents remembered" counter uses - it reflects the bank's
        actual current documents, unlike local_counts, which is a running tally of retain
        calls made and double-counts a document that was seeded, then replaced."""
        ids = self._document_ids_by_kind(kind)
        return None if ids is None else len(ids)

    def get_stats(self) -> dict[str, Any]:
        """Local seed-progress counts, plus Hindsight's own counts if reachable.

        The purely-local fields (bank_id, local_counts, last_seeded_at) are set
        first and can never fail. incidents_remembered and
        hindsight_total_memory_units each call Hindsight and are each allowed to
        degrade to None on their own - they used to live inside one dict literal,
        so a single flaky Hindsight call (list_documents, computing
        incidents_remembered) raised before the dict literal finished evaluating,
        losing even the local fields and leaving the whole response unset; that's
        what left the Memory Timeline tab stuck on "-" after a transient Hindsight
        hiccup, even though the header's own earlier, separate call had already
        succeeded."""
        state = self._read_seed_state()
        stats: dict[str, Any] = {
            "bank_id": self.bank_id,
            "local_counts": state.get("counts", {}),
            "last_seeded_at": state.get("last_seeded_at"),
        }
        stats["incidents_remembered"] = self.count_documents_by_kind("incident")
        try:
            total_resp = self._client.list_memories(bank_id=self.bank_id, limit=1)
            stats["hindsight_total_memory_units"] = total_resp.total
        except Exception as exc:
            logger.warning("Failed to list memories for bank '%s': %s", self.bank_id, exc)
            stats["hindsight_total_memory_units"] = None
            stats["hindsight_error"] = str(exc)
        return stats

    def mark_seed_run_complete(self) -> None:
        """Called by scripts/seed.py once a seeding run finishes, to timestamp it.
        Per-kind counts are tracked incrementally by the retain_* methods above."""
        state = self._read_seed_state()
        state["last_seeded_at"] = datetime.now(tz=timezone.utc).isoformat()
        self._write_seed_state(state)

    def _read_seed_state(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return {"counts": {}, "last_seeded_at": None}
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {"counts": {}, "last_seeded_at": None}

    def _write_seed_state(self, state: dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")

    def _bump_local_count(self, kind: str) -> None:
        state = self._read_seed_state()
        counts = state.setdefault("counts", {})
        counts[kind] = counts.get(kind, 0) + 1
        self._write_seed_state(state)

    # -- lifecycle ------------------------------------------------------------ #

    def close(self) -> None:
        """Close the underlying Hindsight client's HTTP session (sync contexts:
        scripts, tests). Call this once when done with this MemoryService - not
        after every request, since the client is meant to be reused."""
        self._client.close()

    async def aclose(self) -> None:
        """Close the underlying Hindsight client's HTTP session (async contexts,
        e.g. a FastAPI shutdown hook, where it can actually be awaited)."""
        await self._client.aclose()

    def __enter__(self) -> "MemoryService":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


_thread_local = threading.local()
_all_memory_services: list[MemoryService] = []
_registry_lock = threading.Lock()


def get_memory_service() -> MemoryService:
    """One MemoryService per OS thread, reused across calls on that thread.

    Hindsight's sync client binds its aiohttp session to the event loop of
    whichever thread first uses it; a single instance shared across threads
    making concurrent calls (e.g. /api/compare's two worker threads diagnosing
    ON and OFF in parallel) crashes aiohttp with "Timeout context manager
    should be used inside a task". Threads here are pool workers (FastAPI's
    sync-route threadpool, the /api/compare executor), not one-per-request, so
    this still avoids the original per-request-leak problem."""
    instance = getattr(_thread_local, "memory_service", None)
    if instance is None:
        instance = MemoryService()
        _thread_local.memory_service = instance
        with _registry_lock:
            _all_memory_services.append(instance)
    return instance


def close_memory_service() -> None:
    """Close every per-thread MemoryService created by get_memory_service() (sync contexts)."""
    with _registry_lock:
        services, _all_memory_services[:] = list(_all_memory_services), []
    for service in services:
        service.close()


async def aclose_memory_service() -> None:
    """Close every per-thread MemoryService created by get_memory_service() (async contexts,
    e.g. a FastAPI shutdown hook)."""
    with _registry_lock:
        services, _all_memory_services[:] = list(_all_memory_services), []
    for service in services:
        await service.aclose()
