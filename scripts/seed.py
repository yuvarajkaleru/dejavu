"""Replays data/acme_pay.json into Hindsight, in chronological order, with the
original deploy/incident timestamps preserved.

CLI usage:
    python scripts/seed.py                 # seed everything
    python scripts/seed.py --limit 3       # seed only up through the 3rd incident
    python scripts/seed.py --reset         # wipe the bank first, then seed everything
    python scripts/seed.py --reset --limit 10

Also importable: `run_seed()` is used by the /api/memory/seed and /api/memory/reset
FastAPI routes in app/main.py.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.memory import close_memory_service, get_memory_service  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
HISTORY_PATH = DATA_DIR / "acme_pay.json"

Event = tuple[datetime, str, dict[str, Any]]


def _build_event_stream(data: dict[str, Any]) -> list[Event]:
    """Merge deploys and incidents into one chronological stream, keyed on their
    original timestamps (deploy.timestamp, incident.start)."""
    events: list[Event] = []
    for deploy in data["deploys"]:
        events.append((datetime.fromisoformat(deploy["timestamp"]), "deploy", deploy))
    for incident in data["incidents"]:
        events.append((datetime.fromisoformat(incident["start"]), "incident", incident))
    events.sort(key=lambda e: e[0])
    return events


def _truncate_to_incident_limit(events: list[Event], limit: int | None) -> list[Event]:
    """Keep every event up through the `limit`-th incident (for the learning-curve demo)."""
    if limit is None:
        return events
    truncated: list[Event] = []
    incident_count = 0
    for event in events:
        truncated.append(event)
        if event[1] == "incident":
            incident_count += 1
            if incident_count >= limit:
                break
    return truncated


def _print_progress(current: int, total: int, prefix: str = "Seeding") -> None:
    """A simple text progress bar, no extra dependency."""
    width = 30
    filled = int(width * current / total) if total else width
    bar = "#" * filled + "-" * (width - filled)
    pct = (current / total * 100) if total else 100.0
    end = "\n" if current == total else ""
    print(f"\r{prefix} [{bar}] {current}/{total} ({pct:5.1f}%)", end=end, flush=True)


def run_seed(limit: int | None = None, reset: bool = False, show_progress: bool = True) -> dict[str, Any]:
    """Seed (or reseed) Acme Pay's incident history into Hindsight.

    Returns a summary dict: events processed, per-kind counts for this run, and
    the memory bank's resulting stats.
    """
    data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    memory = get_memory_service()

    if reset:
        memory.reset_bank()
    else:
        memory.ensure_bank()

    events = _truncate_to_incident_limit(_build_event_stream(data), limit)
    total = len(events)
    counts = {"deploy": 0, "incident": 0, "postmortem": 0}

    for i, (_, kind, payload) in enumerate(events, start=1):
        if kind == "deploy":
            memory.retain_deploy(payload)
            counts["deploy"] += 1
        else:
            memory.retain_incident(payload)
            counts["incident"] += 1
            memory.retain_postmortem(payload)
            counts["postmortem"] += 1
        if show_progress:
            _print_progress(i, total)

    memory.mark_seed_run_complete()
    return {"events_processed": total, "counts": counts, "stats": memory.get_stats()}


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Acme Pay's incident history into Hindsight.")
    parser.add_argument("--limit", type=int, default=None,
                         help="Seed only up through the Nth incident (plus deploys before it).")
    parser.add_argument("--reset", action="store_true",
                         help="Delete and recreate the bank before seeding.")
    args = parser.parse_args()

    try:
        result = run_seed(limit=args.limit, reset=args.reset, show_progress=True)
        print(json.dumps(result, indent=2))
    finally:
        # This CLI process is short-lived; close the shared client before exiting.
        close_memory_service()


if __name__ == "__main__":
    main()
