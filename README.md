# DéjàVu

**The on-call engineer that never forgets.** An AI incident-response agent for a
fictional fintech, Acme Pay, that remembers every past production incident and
uses that memory to diagnose new alerts, flag risky deploys before they ship,
and keep learning after every resolved incident.

> Built for a hackathon judged on innovation (30%), use of Hindsight memory
> (25%), technical quality (20%), UX (15%), and real-world impact (10%).

## The problem

On-call engineers re-solve the same incidents over and over, because
institutional memory lives in people's heads and scattered post-mortem docs,
not in a system that can be *queried* at 3am. The same DB-pool shrink, the
same cache-TTL cut, the same signing-key rotation causes the same outage every
few weeks — and every time, the responder starts from zero. DéjàVu gives the
on-call engineer (and the engineer about to ship a risky change) a memory that
actually recalls the right incident, the fix that worked, and how long it
took — with the evidence to back it up.

## Screenshots

> _Add screenshots here before submitting:_
> - `docs/screenshot-firefighter.png` — Firefighter tab, a diagnosis with matched incident chips
> - `docs/screenshot-compare.png` — Compare ON vs OFF view with the summary banner
> - `docs/screenshot-premortem.png` — Pre-mortem tab, a red risk badge with rollback plan
> - `docs/screenshot-patterns.png` — Learned Patterns tab

## Architecture

```mermaid
flowchart LR
    subgraph Browser
        UI["static/index.html + app.js<br/>(vanilla JS, no frameworks)"]
    end

    subgraph Server["FastAPI — app/main.py"]
        API["/api/diagnose<br/>/api/premortem<br/>/api/resolve<br/>/api/compare<br/>/api/memory/*"]
        DC["app/democache.py<br/>(DEMO_MODE fallback)"]
    end

    subgraph Agents["app/agents/"]
        FF[firefighter.py]
        PM[premortem.py]
        LR[learner.py]
    end

    MEM["app/memory.py<br/>MemoryService"]
    LLM["app/llm.py<br/>chat_json()"]

    HS[("Hindsight<br/>agent memory")]
    GROQ[("Groq<br/>LLM API")]

    UI -- "fetch" --> API
    API --> DC
    API --> FF
    API --> PM
    API --> LR
    FF --> MEM
    PM --> MEM
    LR --> MEM
    FF --> LLM
    PM --> LLM
    LR --> LLM
    MEM -- "retain / recall / reflect" --> HS
    LLM -- "chat.completions.create" --> GROQ
```

- **UI** (`static/`) — a single-page vanilla HTML/CSS/JS "incident command
  center": Firefighter, Pre-mortem, Learned Patterns and Memory Timeline tabs,
  a global Memory ON/OFF toggle, and no build step.
- **FastAPI app** (`app/main.py`) — routes, static file serving, and the
  `DEMO_MODE` fallback wrapper (`app/democache.py`) around the live-judging
  critical path.
- **Agents** (`app/agents/`) — `firefighter.py` (diagnose an alert),
  `premortem.py` (assess a proposed deploy), `learner.py` (turn a resolved
  incident into a post-mortem and retain it).
- **`app/memory.py`** — every Hindsight call lives here, behind `MemoryService`.
- **`app/llm.py`** — every Groq call lives here, with strict-JSON parsing,
  retry-with-repair, and a safe fallback so a bad LLM response never becomes
  a 500 during a demo.

## How we use Hindsight

DéjàVu's entire premise is long-term agent memory, so Hindsight isn't a
side feature — it's the thing being demonstrated.

- **Bank mission, disposition and a standing directive.** The bank is created
  with a `reflect_mission` ("You are the senior on-call SRE for Acme Pay...
  identify recurring failure patterns, root causes and fixes that worked")
  and a disposition tuned for an SRE (`skepticism: 4, literalism: 3, empathy: 2`
  — skeptical of noisy correlations, literal about matching incident IDs, not
  overly empathetic to a confident-sounding but ungrounded guess). A standing
  **directive** — "never recommend restarting the ledger-db primary without
  explicit human approval, even if past incidents were fixed that way" — is
  created once and enforced both in the system prompt and the bank config, so
  a dangerous-sounding-but-historically-true suggestion never ships unchecked.
  (`app/memory.py::MemoryService.ensure_bank`, `_ensure_db_restart_directive`)
- **`retain()` with original timestamps.** `scripts/seed.py` replays Acme Pay's
  8 weeks of deploys and incidents into Hindsight in chronological order,
  using each event's *actual* timestamp (`deploy.timestamp`, `incident.start`)
  rather than "now" — so Hindsight's own sense of recency and its mental
  models reflect the real incident history, not the order the demo happened
  to seed them in. Each resolved incident retains three linked documents:
  the incident itself, its post-mortem, and the deploy that caused it.
- **`recall()` for diagnosis.** Firefighter mode queries Hindsight for the
  `k=10` most relevant past memories (`world`, `experience`, `observation`
  types) given the new alert + log lines, and hands the LLM every one of them
  as evidence — not just a similarity score, so the UI can show *why*.
- **`reflect()` for diagnosis.** Alongside raw recall, firefighter and
  pre-mortem both ask Hindsight to `reflect()` — a memory-grounded synthesized
  answer — on "which past incidents match, what was the root cause and fix?"
  This catches patterns across *multiple* recalled memories that a single
  `recall()` snippet wouldn't surface on its own.
- **`reflect()` for cross-incident pattern synthesis (Learned Patterns tab).**
  Raw `recall(types=["observation"])` facts in this bank are consistently
  single-incident (the dataset deliberately varies the wording each time a
  pattern recurs, so naive text-similarity clustering can't reliably recover
  the real multi-incident patterns — we measured this directly: 0/263 raw
  observations cited 2+ incident IDs). Instead, `get_learned_patterns()` asks
  Hindsight to `reflect()` on "list every recurring failure pattern you've
  seen, 2+ incidents each" in a structured `PATTERN: ... | INCIDENTS: ...`
  format, which recovers the real planted patterns directly. Every cited
  incident ID is then checked against (a) the bank's actual retained
  documents, to guard against a hallucinated ID, and (b) that incident's own
  root cause text, to catch one grouped into the *wrong* pattern (reflect()
  once cited a notification-service incident under a JWT-rotation pattern
  just because both happened to involve `auth-service` — this check drops it).
  The result is cached to `data/patterns_cache.json` since `reflect()` is slow
  and LLM-backed; the UI's Refresh button forces a recompute.
- **The memory ON/OFF proof.** Memory OFF sends the LLM the *exact same*
  prompt with the history section removed — no Hindsight call is made at all
  — and the prompt instructs the model to cap its own confidence (≤ 0.4) and
  say explicitly that it has no historical evidence. In one measured run
  against the `new_alert_matching_pattern_a` holdout scenario (a fresh
  payment-service DB-pool-exhaustion alert), memory OFF diagnosed it with
  confidence **0.30** and zero matched incidents; memory ON recalled and
  matched **4** past incidents (`INC-0401`, `INC-0408`, `INC-0414`,
  `INC-0418`) at confidence **0.86**, with an estimated 45 minutes of
  investigation time saved. The Compare view runs both side by side and shows
  this as a one-line summary banner.

## Setup

```bash
git clone <this repo>
cd dejavu
python -m venv .venv
.venv/Scripts/activate        # Windows; use `source .venv/bin/activate` on macOS/Linux
pip install -r requirements.txt
cp .env.example .env          # then fill in HINDSIGHT_API_KEY and GROQ_API_KEY
python -m uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. On first load, go to the **Memory Timeline** tab
and click **Seed all 25** to replay Acme Pay's incident history into
Hindsight, then try the **Firefighter** and **Pre-mortem** tabs using the
"Load demo scenario" dropdowns (these load holdout scenarios that were never
seeded, so a match is never just the LLM echoing seeded text verbatim).

**Docker, one command:**

```bash
cp .env.example .env          # then fill in your keys
docker compose up --build
```

## Demo safety: `DEMO_MODE`

Live judging has one shot and no patience for a flaky network. Set
`DEMO_MODE=true` in `.env` (or `docker compose`'s env file) before a demo, and
`app/democache.py` wraps `/api/diagnose`, `/api/premortem` and `/api/compare`:
every successful response is cached to `data/demo_cache.json`, keyed on the
exact request. If the live call then fails or takes longer than 20 seconds,
the last good cached response for that same input is served instead instead
of an error or a stall — and the UI shows a small **⚡ cached** badge so it's
never mistaken for a fresh live answer. Outside `DEMO_MODE` this is a no-op;
every call is live. This sits on top of (not instead of) `app/llm.py`'s own
retry-then-safe-fallback behavior, which always returns *a* valid response
even with `DEMO_MODE` off.

## The dataset

`data/generate.py` deterministically generates `data/acme_pay.json` (8 weeks
of Acme Pay history: 40 deploys, 25 resolved incidents across
`payment-service`, `ledger-db`, `auth-service`, `api-gateway` and
`notification-service`) and `data/demo_scenarios.json` (4 holdout scenarios,
deliberately *not* included in the seeded history, for demoing firefighter
and pre-mortem mode against memory built from it).

Of the 25 incidents, **14 are one-off "noise"** (unrelated, non-recurring
failures) and **4 recurring patterns are planted** across the rest, each
occurring 2-4 times with deliberately varied wording so a system that just
does keyword/text-similarity matching can't trivially recover them:

| Pattern | Incidents | What recurs |
|---|---|---|
| `payment_pool_timeout` | 4 | A Friday deploy shrinks `payment-service`'s DB connection pool; evening traffic exceeds it, `ledger-db` connections exhaust, 503s. |
| `cache_ttl_stampede` | 3 | A cache TTL cut on a hot `api-gateway` endpoint causes a cache stampede and an upstream 5xx spike. |
| `tls_cert_expiry` | 2 | A TLS/cert rotation is missed or misconfigured. |
| `jwt_rotation_401` | 2 | A signing-key rotation skips the verify-everywhere-first order, causing mass 401s. |

This is exactly the shape of problem Hindsight's `reflect()` is good at and
naive clustering isn't — see "How we use Hindsight" above.

## Team

> _Credits placeholder — add team members here before submitting._

---

Built during development with Band AI desktop alongside Claude Code.
#   d e j a v u  
 #   d e j a v u  
 