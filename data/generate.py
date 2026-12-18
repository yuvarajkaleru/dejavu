"""Generates synthetic production history for the fictional fintech "Acme Pay".

Writes:
  - data/acme_pay.json     8 weeks of deploys + 25 resolved incidents, with four
                            recurring incident patterns planted at varying wording,
                            plus one-off "noise" incidents.
  - data/demo_scenarios.json   4 holdout scenarios (not present in the history
                            above) for demoing firefighter / pre-mortem mode.

Deterministic: a fixed random seed means re-running this script reproduces the
same dataset byte-for-byte (aside from the "generated_at" field).
"""

from __future__ import annotations

import json
import random
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SEED = 42
IST = timezone(timedelta(hours=5, minutes=30), name="IST")

TIMELINE_START = date(2026, 10, 15)
TIMELINE_END = date(2026, 12, 10)

DATA_DIR = Path(__file__).resolve().parent
HISTORY_PATH = DATA_DIR / "acme_pay.json"
SCENARIOS_PATH = DATA_DIR / "demo_scenarios.json"

# --------------------------------------------------------------------------- #
# People
# --------------------------------------------------------------------------- #

INDIAN_FIRST = [
    "Priya", "Arjun", "Rohan", "Ananya", "Vikram", "Sneha", "Aditya", "Kavya",
    "Nikhil", "Isha", "Karthik", "Meera", "Siddharth", "Divya", "Rahul",
]
INDIAN_LAST = [
    "Sharma", "Mehta", "Gupta", "Iyer", "Nair", "Reddy", "Patel", "Singh",
    "Rao", "Kumar", "Joshi", "Pillai", "Agarwal", "Desai", "Krishnan",
]
GLOBAL_FIRST = [
    "Emily", "Lucas", "Sofia", "James", "Daniel", "Olivia", "Carlos", "Mia",
    "Ethan", "Grace", "Noah", "Hannah", "Liam", "Chloe", "Benjamin",
]
GLOBAL_LAST = [
    "Chen", "Mueller", "Rossi", "O'Brien", "Kim", "Johnson", "Mendes",
    "Dubois", "Novak", "Andersson", "Wagner", "Fischer", "Nakamura",
    "Petrov", "Svensson",
]


def build_people(rng: random.Random, count: int = 22) -> list[str]:
    """Build a fixed pool of realistic Indian + global engineer names."""
    pool: set[str] = set()
    sources = [
        (INDIAN_FIRST, INDIAN_LAST),
        (GLOBAL_FIRST, GLOBAL_LAST),
    ]
    while len(pool) < count:
        firsts, lasts = sources[len(pool) % 2]
        pool.add(f"{rng.choice(firsts)} {rng.choice(lasts)}")
    return sorted(pool)


# --------------------------------------------------------------------------- #
# Services
# --------------------------------------------------------------------------- #

SERVICE_DEFS: list[dict[str, Any]] = [
    {
        "id": "payment-service",
        "name": "payment-service",
        "kind": "api",
        "description": "Handles charge, refund and payout orchestration for Acme Pay.",
        "tech_stack": ["Python 3.11", "FastAPI", "asyncpg", "Redis (idempotency cache)", "Kafka producer"],
        "depends_on": ["ledger-db", "auth-service"],
    },
    {
        "id": "auth-service",
        "name": "auth-service",
        "kind": "api",
        "description": "Issues and verifies JWTs, owns login, session and merchant API keys.",
        "tech_stack": ["Node.js 20", "Express", "jsonwebtoken", "PostgreSQL client (pg)", "Redis (session cache)"],
        "depends_on": ["ledger-db"],
    },
    {
        "id": "ledger-db",
        "name": "ledger-db",
        "kind": "datastore",
        "description": "Primary Postgres cluster holding the double-entry ledger and account balances.",
        "tech_stack": ["PostgreSQL 14", "PgBouncer", "Patroni (HA)", "WAL-G backups"],
        "depends_on": [],
    },
    {
        "id": "notification-service",
        "name": "notification-service",
        "kind": "worker",
        "description": "Sends transactional email/SMS (receipts, OTPs, KYC reminders).",
        "tech_stack": ["Python 3.11", "Celery", "Redis (broker)", "SendGrid API", "Twilio API", "TLS/SMTP"],
        "depends_on": ["payment-service"],
    },
    {
        "id": "api-gateway",
        "name": "api-gateway",
        "kind": "gateway",
        "description": "Edge gateway: routing, auth checks, rate limiting and response caching.",
        "tech_stack": ["Kong Gateway", "OpenResty/Lua", "NGINX", "Redis (response cache)"],
        "depends_on": ["auth-service", "payment-service", "notification-service"],
    },
]


def build_services(rng: random.Random, people: list[str]) -> list[dict[str, Any]]:
    services = []
    for svc in SERVICE_DEFS:
        owners = rng.sample(people, 2)
        services.append({**svc, "owners": owners})
    return services


# --------------------------------------------------------------------------- #
# Time helpers
# --------------------------------------------------------------------------- #

def _dt(d: date, hour: int, minute: int) -> datetime:
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=IST)


def random_business_dt(rng: random.Random, d: date) -> datetime:
    """A timestamp on `d` weighted toward working hours (09:00-21:00 IST)."""
    hour = rng.choices(range(24), weights=[1] * 9 + [6] * 12 + [1] * 3)[0]
    minute = rng.randint(0, 59)
    return _dt(d, hour, minute)


def random_any_dt(rng: random.Random, d: date) -> datetime:
    """A timestamp on `d` with no time-of-day bias (incidents can start anytime)."""
    return _dt(d, rng.randint(0, 23), rng.randint(0, 59))


def dates_in_range(start: date, end: date) -> list[date]:
    n = (end - start).days
    return [start + timedelta(days=i) for i in range(n + 1)]


def fridays_in_range(start: date, end: date) -> list[date]:
    return [d for d in dates_in_range(start, end) if d.weekday() == 4]


def iso(dt: datetime) -> str:
    return dt.isoformat()


def ms_ticker(rng: random.Random, start_ms: int = 0, step_range: tuple[int, int] = (80, 650)):
    """Yields increasing millisecond offsets, so a log's lines read in order."""
    current = start_ms
    while True:
        yield current
        current += rng.randint(*step_range)


# --------------------------------------------------------------------------- #
# Deploys
# --------------------------------------------------------------------------- #

GENERIC_PR_TEMPLATES: list[tuple[str, str, list[str]]] = [
    ("Add idempotency key support to refund endpoint",
     "Refund requests retried by merchants were occasionally double-processed. "
     "This adds an idempotency-key header, cached in Redis for 24h, before "
     "writing to the ledger.",
     ["payment_service/routes/refund.py", "payment_service/cache/idempotency.py"]),
    ("Fix N+1 query in balance lookup",
     "Balance lookups for merchants with >50 sub-accounts were issuing one "
     "query per sub-account. Batches them into a single IN() query.",
     ["payment_service/repositories/balance.py"]),
    ("Upgrade Kong plugin bundle to v3.4",
     "Routine dependency bump for the rate-limiting and request-transformer "
     "plugins. No config changes.",
     ["kong/plugins.yaml", "kong/Dockerfile"]),
    ("Add stricter rate limiting to /v1/login",
     "Brute-force attempts seen from a handful of IPs. Drops the per-IP login "
     "limit on the gateway from 60/min to 20/min.",
     ["api-gateway/routes/login.lua", "api-gateway/config/rate-limits.yaml"]),
    ("Refactor webhook retry logic",
     "Merchant webhook deliveries now use exponential backoff (1m/5m/30m/2h) "
     "instead of a fixed 3-retry loop.",
     ["payment_service/webhooks/dispatcher.py", "payment_service/webhooks/retry.py"]),
    ("Bump auth-service dependencies",
     "Routine npm dependency bump (express, pg, helmet). No behavior change.",
     ["auth-service/package.json", "auth-service/package-lock.json"]),
    ("Add new KYC reminder email template",
     "New template for the 7-day KYC document reminder, requested by Compliance.",
     ["notification_service/templates/kyc_reminder.html", "notification_service/tasks/kyc.py"]),
    ("Improve logging for webhook delivery failures",
     "Adds structured logging (merchant_id, webhook_id, http_status) so support "
     "can triage delivery failures without SSHing into a pod.",
     ["payment_service/webhooks/dispatcher.py"]),
    ("Add merchant-level payout velocity check",
     "New guardrail that flags payouts >3x a merchant's trailing 7-day average "
     "for manual review before they hit ledger-db.",
     ["payment_service/services/payout_velocity.py", "payment_service/routes/payout.py"]),
    ("Migrate session store reads to read replica",
     "Session reads now hit the Postgres read replica instead of primary, to "
     "take load off ledger-db during peak hours.",
     ["auth-service/src/db/session.js", "auth-service/src/config/db.js"]),
    ("Add OTP resend cooldown",
     "Users were able to spam the OTP resend endpoint. Adds a 30s cooldown "
     "enforced in Redis.",
     ["notification_service/tasks/otp.py", "notification_service/cache/cooldown.py"]),
    ("Clean up unused feature flags",
     "Removes three feature flags that have been at 100% rollout for 6+ months.",
     ["payment_service/flags.py"]),
    ("Add request tracing headers at the gateway",
     "Injects X-Request-Id and X-Trace-Id at api-gateway so downstream services "
     "can be correlated in logs.",
     ["api-gateway/plugins/tracing.lua"]),
    ("Fix timezone bug in settlement report",
     "Daily settlement report was bucketing transactions by UTC day instead of "
     "IST day, causing off-by-one totals around midnight.",
     ["payment_service/reports/settlement.py"]),
    ("Add circuit breaker around SendGrid calls",
     "Wraps outbound SendGrid calls in a circuit breaker so a SendGrid outage "
     "degrades to queuing instead of blocking the Celery worker pool.",
     ["notification_service/transport/sendgrid.py"]),
    ("Harden input validation on /v1/charge",
     "Adds stricter Pydantic validation on currency and amount fields after a "
     "malformed request caused a 500 instead of a 400.",
     ["payment_service/schemas/charge.py", "payment_service/routes/charge.py"]),
    ("Add read-only maintenance mode flag",
     "New global flag that, when set, makes payment-service reject writes with "
     "a 503 while allowing reads — for planned ledger-db maintenance windows.",
     ["payment_service/middleware/maintenance.py"]),
    ("Update TLS cipher suite allowlist on gateway",
     "Drops support for two legacy cipher suites per the quarterly security "
     "review.",
     ["api-gateway/config/tls.yaml"]),
    ("Add Postgres index on ledger_entries(account_id, created_at)",
     "Account statement queries were doing a sequential scan on ledger_entries "
     "for high-volume merchants. Adds a composite index.",
     ["migrations/0032_add_ledger_entries_idx.sql"]),
    ("Add merchant API key scoping",
     "Merchant API keys can now be scoped to read-only or read-write, enforced "
     "in auth-service's token verification middleware.",
     ["auth-service/src/middleware/verify.js", "auth-service/src/models/apiKey.js"]),
]

SERVICE_FOR_TEMPLATE = [
    "payment-service", "payment-service", "api-gateway", "api-gateway",
    "payment-service", "auth-service", "notification-service", "payment-service",
    "payment-service", "auth-service", "notification-service", "payment-service",
    "api-gateway", "payment-service", "notification-service", "payment-service",
    "payment-service", "api-gateway", "ledger-db", "auth-service",
]


def make_deploy(rng: random.Random, dep_id: str, service: str, author: str,
                 ts: datetime, pr_title: str, pr_description: str,
                 files_changed: list[str], config_changes: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": dep_id,
        "service": service,
        "author": author,
        "timestamp": iso(ts),
        "pr_title": pr_title,
        "pr_description": pr_description,
        "files_changed": files_changed,
        "config_changes": config_changes or {},
    }


def generate_generic_deploys(rng: random.Random, people: list[str], count: int,
                              used_dates: set[date], next_id: list[int]) -> list[dict[str, Any]]:
    deploys = []
    all_dates = dates_in_range(TIMELINE_START, TIMELINE_END)
    for i in range(count):
        template_idx = i % len(GENERIC_PR_TEMPLATES)
        title, desc, files = GENERIC_PR_TEMPLATES[template_idx]
        service = SERVICE_FOR_TEMPLATE[template_idx]
        d = rng.choice(all_dates)
        ts = random_business_dt(rng, d)
        author = rng.choice(people)
        dep_id = f"DEP-{next_id[0]:04d}"
        next_id[0] += 1
        deploys.append(make_deploy(rng, dep_id, service, author, ts, title, desc, files))
    return deploys


# --------------------------------------------------------------------------- #
# Pattern (a): payment-service Friday deploy shrinks DB pool -> ledger-db
#              connection timeouts. 4 occurrences.
# --------------------------------------------------------------------------- #

PATTERN_A_PR = [
    ("Reduce payment-service DB pool size to cut idle connections",
     "ledger-db has been running close to its max_connections limit during "
     "idle periods. Dropping payment-service's pool from 50 to 18 per pod "
     "should free up headroom.",
     {"db_pool_max_connections": {"before": 50, "after": 18}}),
    ("Right-size connection pool ahead of holiday traffic",
     "Ops asked us to trim per-pod DB connections before the festive season "
     "scale-up so we don't hit ledger-db's connection ceiling. Pool size down "
     "from 60 to 20.",
     {"db_pool_max_connections": {"before": 60, "after": 20}}),
    ("Tune asyncpg pool settings for cost efficiency",
     "Infra cost review flagged payment-service as over-provisioned on DB "
     "connections relative to query volume. Lowering max pool size from 45 "
     "to 15 and min pool size from 10 to 3.",
     {"db_pool_max_connections": {"before": 45, "after": 15}, "db_pool_min_connections": {"before": 10, "after": 3}}),
    ("Align payment-service pool size with new PgBouncer limits",
     "PgBouncer was reconfigured with a lower per-client limit; matching "
     "payment-service's pool size down to 22 (from 55) so it doesn't exceed "
     "what PgBouncer will hand out.",
     {"db_pool_max_connections": {"before": 55, "after": 22}}),
]

PATTERN_A_ALERT = [
    "PagerDuty: [SEV1] payment-service — elevated 503s on /v1/charge, ledger-db connection pool exhausted",
    "PagerDuty: [SEV2] ledger-db — connection timeout rate >5% from payment-service, charges failing",
    "Datadog monitor triggered: payment-service p99 latency on /v1/charge exceeds 25s, DB acquire timeouts climbing",
    "PagerDuty: [SEV1] Checkout failures spiking — payment-service reporting 'connection pool exhausted' against ledger-db",
]

PATTERN_A_ROOT_CAUSE = [
    "A Friday deploy cut payment-service's DB connection pool size from {before} to {after} per pod. "
    "Under the evening traffic bump, demand for ledger-db connections exceeded the new, smaller pool, "
    "causing callers to queue past the acquire timeout and ultimately fail with 503s.",
    "The connection pool shrink ({before} -> {after}) merged earlier that day left too little headroom for "
    "ledger-db connections once concurrent checkout traffic rose in the evening, so requests queued for a "
    "connection until they timed out.",
    "payment-service's pool size reduction ({before} -> {after}) was sized against average daytime load, not "
    "the Friday-evening peak. Once traffic crossed the new ceiling, acquire() calls started timing out against "
    "ledger-db.",
    "Lowering the pool from {before} to {after} connections per pod looked safe in staging, but production's "
    "concurrency at peak was roughly 2x what staging sees, so the smaller pool saturated almost immediately.",
]

PATTERN_A_FIX = [
    "Rolled back the pool-size config to {before} connections and restarted payment-service pods; "
    "connection acquire times returned to baseline within 4 minutes.",
    "Reverted the deploy that changed the pool size, then bounced the affected pods; errors stopped "
    "almost immediately and latency recovered over the next few minutes.",
    "Hot-patched the pool size config back up to {before} via the config service (no redeploy needed) "
    "and watched acquire-timeout metrics return to normal.",
    "Rolled back to the previous deploy and added a temporary PgBouncer connection reservation for "
    "payment-service to absorb traffic spikes going forward.",
]

PATTERN_A_POSTMORTEM = [
    "A routine-looking DB pool size reduction, deployed on a Friday, left no headroom for the evening "
    "checkout peak. Action items: load-test config changes against peak (not average) traffic, and "
    "avoid pool-size changes on Fridays without a same-day on-call owner watching dashboards.",
    "This is the {nth} time a payment-service DB pool change has caused ledger-db connection exhaustion. "
    "We need an automated check that blocks pool-size decreases above a threshold without a capacity "
    "sign-off, and a freeze on risky config changes after Thursday EOD.",
    "Connection pool sizing changes keep slipping through as 'small config tweaks' without capacity review. "
    "Proposing a pre-deploy checklist item specifically for DB pool/connection-limit changes on payment-service.",
    "Another pool-size-driven ledger-db timeout incident. Recommending a dashboard panel that overlays "
    "pool size changes on connection-wait-time graphs so this pattern is visually obvious going forward.",
]


def make_pattern_a_logs(rng: random.Random, ts: datetime, before: int, after: int) -> list[str]:
    charge_id = f"ch_{rng.randrange(0x1000000, 0xffffff0):06x}"
    tick = ms_ticker(rng)

    def at(ms: int) -> str:
        return (ts + timedelta(milliseconds=ms)).strftime("%Y-%m-%d %H:%M:%S,%f")[:-3]

    return [
        f"{at(next(tick))} ERROR payment_service.db.pool: pool was resized from {before} to {after} "
        f"at {(ts - timedelta(hours=rng.randint(2,8))).strftime('%H:%M')} IST (deploy)",
        f"{at(next(tick))} ERROR payment_service.db.pool: TimeoutError: pool limit of size {after} "
        f"overflow 0 reached, connection timed out, timeout=30s",
        f"{at(next(tick))} ERROR payment_service.routes.charge: failed to acquire DB connection "
        f"for charge_id={charge_id} after 30012ms",
        "Traceback (most recent call last):",
        '  File "payment_service/db/pool.py", line 142, in acquire',
        "    conn = await asyncio.wait_for(self._pool.acquire(), timeout=self._timeout)",
        '  File "/usr/lib/python3.11/asyncio/tasks.py", line 445, in wait_for',
        "    raise exceptions.TimeoutError()",
        "asyncio.TimeoutError",
        f"{at(next(tick))} WARNING payment_service.circuit_breaker: ledger-db circuit breaker "
        f"OPEN after {rng.randint(5,9)} consecutive failures",
        f"{at(next(tick))} ERROR payment_service.routes.charge: 503 returned to client, "
        f"latency={rng.randint(28000,31000)}ms, pool_in_use={after}/{after}, pool_waiting={rng.randint(40,120)}",
        f"ledger-db: FATAL: sorry, too many clients already (pid={rng.randint(10000,32000)})",
    ]


def generate_pattern_a(rng: random.Random, people: list[str], next_dep_id: list[int]) -> tuple[list[dict], list[dict]]:
    fridays = fridays_in_range(TIMELINE_START, TIMELINE_END)
    chosen = sorted(rng.sample(fridays, 4))
    deploys, incidents = [], []
    for n, friday in enumerate(chosen):
        title, desc, cfg = PATTERN_A_PR[n]
        before = cfg["db_pool_max_connections"]["before"]
        after = cfg["db_pool_max_connections"]["after"]
        deploy_ts = random_business_dt(rng, friday)
        deploy_ts = deploy_ts.replace(hour=min(deploy_ts.hour, 16))  # deployed earlier in the day
        author = rng.choice(people)
        dep_id = f"DEP-{next_dep_id[0]:04d}"
        next_dep_id[0] += 1
        deploys.append(make_deploy(rng, dep_id, "payment-service", author, deploy_ts, title, desc,
                                    ["payment_service/db/pool.py", "payment_service/config/settings.yaml"], cfg))

        incident_start = deploy_ts + timedelta(hours=rng.randint(2, 7), minutes=rng.randint(0, 59))
        resolve_minutes = rng.randint(25, 70)
        incident_end = incident_start + timedelta(minutes=resolve_minutes)
        r1, r2 = rng.sample(people, 2)
        timeline = [
            {"time": iso(incident_start), "actor": r1, "action": "Acknowledged PagerDuty alert, began triage."},
            {"time": iso(incident_start + timedelta(minutes=4)), "actor": r1,
             "action": "Confirmed error is DB connection acquire timeouts on payment-service -> ledger-db."},
            {"time": iso(incident_start + timedelta(minutes=9)), "actor": r2,
             "action": f"Checked deploy log, found {dep_id} changed DB pool size earlier today."},
            {"time": iso(incident_start + timedelta(minutes=14)), "actor": r2,
             "action": PATTERN_A_FIX[n % len(PATTERN_A_FIX)]},
            {"time": iso(incident_end), "actor": r1, "action": "Error rate and latency back to baseline, resolved."},
        ]
        incidents.append({
            "pattern": "payment_pool_timeout",
            "severity": rng.choice(["SEV1", "SEV1", "SEV2"]),
            "service": "ledger-db",
            "start": iso(incident_start),
            "end": iso(incident_end),
            "alert_text": PATTERN_A_ALERT[n % len(PATTERN_A_ALERT)],
            "logs": make_pattern_a_logs(rng, incident_start, before, after),
            "timeline": timeline,
            "root_cause": PATTERN_A_ROOT_CAUSE[n % len(PATTERN_A_ROOT_CAUSE)].format(before=before, after=after),
            "fix_applied": PATTERN_A_FIX[n % len(PATTERN_A_FIX)].format(before=before),
            "linked_deploy_id": dep_id,
            "post_mortem": PATTERN_A_POSTMORTEM[n % len(PATTERN_A_POSTMORTEM)].format(
                nth=["first", "second", "third", "fourth"][n]),
        })
    return deploys, incidents


# --------------------------------------------------------------------------- #
# Pattern (b): api-gateway Redis cache TTL cut -> cache stampede, 5xx spike.
#              3 occurrences.
# --------------------------------------------------------------------------- #

PATTERN_B_PR = [
    ("Shorten balance cache TTL for fresher reads",
     "Support tickets about stale balances after a refund. Dropping the "
     "/v1/balance response cache TTL from 300s to 10s.",
     {"balance_cache_ttl_seconds": {"before": 300, "after": 10}}),
    ("Reduce gateway cache TTL on merchant profile lookups",
     "Merchant profile edits were taking up to 5 minutes to show up for "
     "other services. TTL cut from 600s to 15s.",
     {"merchant_profile_cache_ttl_seconds": {"before": 600, "after": 15}}),
    ("Lower response cache TTL across /v1/* read endpoints",
     "Product asked for near-real-time reads on the dashboard. Global "
     "gateway cache TTL reduced from 180s to 5s for all GET endpoints.",
     {"default_cache_ttl_seconds": {"before": 180, "after": 5}}),
]

PATTERN_B_ALERT = [
    "Datadog monitor triggered: api-gateway 5xx rate >10% across /v1/* for 3+ minutes",
    "PagerDuty: [SEV2] api-gateway — upstream pool exhaustion, 502s spiking on checkout flow",
    "PagerDuty: [SEV1] api-gateway — origin request volume 20x baseline, payment-service CPU pegged at 100%",
]

PATTERN_B_ROOT_CAUSE = [
    "Cutting the cache TTL from {before}s to {after}s meant cached entries expired almost as fast as they "
    "were written. Once traffic picked up, thousands of concurrent requests missed cache at the same moment "
    "and stampeded the origin service, which couldn't absorb the sudden direct load.",
    "With TTL down to {after}s, cache hit rate collapsed from ~95% to under 20%. The resulting flood of "
    "uncached requests to the origin service exhausted its connection pool and the gateway started shedding "
    "load with 502/503s.",
    "The shorter TTL ({before}s -> {after}s) was fine at low traffic, but at peak it caused near-simultaneous "
    "cache expiry across many keys, producing a classic stampede: many requests recompute the same value at "
    "once instead of one request refreshing the cache for the rest.",
]

PATTERN_B_FIX = [
    "Rolled the TTL back to {before}s and enabled a short 'stale-while-revalidate' window so one request "
    "refreshes the cache while others keep serving the slightly-stale value.",
    "Reverted the TTL change immediately; once cache hit rate recovered, 5xx rate dropped back to baseline "
    "within about 5 minutes.",
    "Reverted the deploy, then added per-key request coalescing (single-flight) at the gateway so a cache "
    "miss only triggers one origin request no matter how many clients ask at once.",
]

PATTERN_B_POSTMORTEM = [
    "Lowering cache TTL for 'freshness' without load-testing cache-miss behavior caused a stampede under "
    "peak traffic. Action item: any TTL reduction below 60s on a hot endpoint needs a stampede/single-flight "
    "review before shipping.",
    "Second cache-TTL-driven stampede this quarter. We should add single-flight request coalescing as a "
    "gateway-wide default rather than relying on each team to remember it.",
    "TTL changes are being treated as low-risk config tweaks, but on high-traffic endpoints they're really "
    "capacity changes. Proposing a 'high-traffic cache key' label that requires a load test before any TTL "
    "change ships.",
]


def make_pattern_b_logs(rng: random.Random, ts: datetime, before: int, after: int) -> list[str]:
    req_id = f"{rng.randrange(0x10000, 0xfffff):05x}"
    tick = ms_ticker(rng)

    def at(ms: int) -> str:
        return (ts + timedelta(milliseconds=ms)).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

    return [
        f"{at(next(tick))} [warn] kong: cache MISS key=balance:acct_{rng.randint(1000,9999)} ttl={after}s "
        f"(was {before}s) — request_id={req_id}",
        f"{at(next(tick))} [error] {rng.randint(10000,60000)}#0: *{rng.randint(100000,999999)} upstream timed out "
        f"(110: Connection timed out) while connecting to upstream, request: \"GET /v1/balance HTTP/1.1\"",
        f"{at(next(tick))} [error] kong: upstream pool exhausted for payment-service, {rng.randint(400,1200)} "
        f"queued requests",
        f"{at(next(tick))} [crit] redis_cluster: cache-node-2 CPU at {rng.randint(88,99)}%, eviction rate spiking",
        f"{at(next(tick))} [error] upstream payment-service returned 502 x{rng.randint(300,900)} in last 10s",
        f"Datadog: api-gateway 5xx_rate={rng.uniform(10.5, 38.2):.1f}% (baseline 0.3%), origin_rps="
        f"{rng.randint(4000,9000)} (baseline {rng.randint(300,600)})",
    ]


def generate_pattern_b(rng: random.Random, people: list[str], next_dep_id: list[int]) -> tuple[list[dict], list[dict]]:
    all_dates = dates_in_range(TIMELINE_START + timedelta(days=5), TIMELINE_END - timedelta(days=2))
    chosen = sorted(rng.sample(all_dates, 3))
    deploys, incidents = [], []
    for n, d in enumerate(chosen):
        title, desc, cfg = PATTERN_B_PR[n]
        key = next(iter(cfg))
        before, after = cfg[key]["before"], cfg[key]["after"]
        deploy_ts = random_business_dt(rng, d)
        author = rng.choice(people)
        dep_id = f"DEP-{next_dep_id[0]:04d}"
        next_dep_id[0] += 1
        deploys.append(make_deploy(rng, dep_id, "api-gateway", author, deploy_ts, title, desc,
                                    ["api-gateway/config/cache.yaml", "api-gateway/plugins/response-cache.lua"], cfg))

        incident_start = deploy_ts + timedelta(hours=rng.randint(1, 5), minutes=rng.randint(0, 59))
        resolve_minutes = rng.randint(15, 50)
        incident_end = incident_start + timedelta(minutes=resolve_minutes)
        r1, r2 = rng.sample(people, 2)
        timeline = [
            {"time": iso(incident_start), "actor": r1, "action": "Paged in, saw 5xx rate alarm firing on api-gateway."},
            {"time": iso(incident_start + timedelta(minutes=3)), "actor": r1,
             "action": "Grafana shows cache hit rate collapsed right after today's deploy."},
            {"time": iso(incident_start + timedelta(minutes=7)), "actor": r2,
             "action": f"Identified {dep_id} as the cache TTL change; origin services are being hit directly."},
            {"time": iso(incident_start + timedelta(minutes=11)), "actor": r2,
             "action": PATTERN_B_FIX[n % len(PATTERN_B_FIX)]},
            {"time": iso(incident_end), "actor": r1, "action": "5xx rate back under 1%, resolved."},
        ]
        incidents.append({
            "pattern": "cache_ttl_stampede",
            "severity": rng.choice(["SEV1", "SEV2", "SEV2"]),
            "service": "api-gateway",
            "start": iso(incident_start),
            "end": iso(incident_end),
            "alert_text": PATTERN_B_ALERT[n % len(PATTERN_B_ALERT)],
            "logs": make_pattern_b_logs(rng, incident_start, before, after),
            "timeline": timeline,
            "root_cause": PATTERN_B_ROOT_CAUSE[n % len(PATTERN_B_ROOT_CAUSE)].format(before=before, after=after),
            "fix_applied": PATTERN_B_FIX[n % len(PATTERN_B_FIX)].format(before=before),
            "linked_deploy_id": dep_id,
            "post_mortem": PATTERN_B_POSTMORTEM[n % len(PATTERN_B_POSTMORTEM)],
        })
    return deploys, incidents


# --------------------------------------------------------------------------- #
# Pattern (c): TLS cert expiry on notification-service. 2 occurrences, ~30 days apart.
# --------------------------------------------------------------------------- #

PATTERN_C_ALERT = [
    "PagerDuty: [SEV2] notification-service — outbound SMTP connections failing, certificate error",
    "PagerDuty: [SEV2] notification-service — email/SMS delivery rate dropped to 0%, TLS handshake failures",
]

PATTERN_C_ROOT_CAUSE = [
    "The TLS client certificate notification-service uses to authenticate to the SMTP relay expired at "
    "midnight; nobody had a reminder set for the renewal date, so it lapsed silently.",
    "The notification-service outbound certificate (used for both SMTP and the Twilio mTLS connection) "
    "passed its expiry date without renewal — the only warning was a one-time calendar invite from the "
    "original setup, which nobody still at the company had kept.",
]

PATTERN_C_FIX = [
    "Issued and deployed a new 1-year certificate, restarted the SMTP transport pool, and verified test "
    "emails delivered successfully.",
    "Rotated in a fresh certificate from the internal CA, redeployed notification-service, and confirmed "
    "both SMTP and Twilio mTLS connections re-established.",
]

PATTERN_C_POSTMORTEM = [
    "Certificate expiry caused a full outbound-notification outage with zero warning. Action item: add a "
    "30-day-before-expiry alert on all certs notification-service depends on, not just the ones on the "
    "main domain.",
    "This is the second cert-expiry outage on notification-service within about a month of the first — "
    "clearly our one-off reminders don't work. Need automated cert-expiry monitoring wired into Datadog, "
    "not a human remembering a date.",
]


def make_pattern_c_logs(rng: random.Random, ts: datetime) -> list[str]:
    task_id = f"{rng.randrange(0x1000, 0xffff):04x}{rng.randrange(0x1000,0xffff):04x}"
    tick = ms_ticker(rng, step_range=(200, 4000))

    def at(ms: int) -> str:
        return (ts + timedelta(milliseconds=ms)).strftime("%Y-%m-%d %H:%M:%S")

    return [
        f"{at(next(tick))} ERROR notification_service.transport.smtp: ssl.SSLCertVerificationError: certificate "
        f"has expired (_ssl.c:{rng.randint(900,1100)}) connecting to smtp.acmepay-notify.internal:587",
        f"{at(next(tick))} ERROR notification_service.worker: Celery task send_email[{task_id}] failed: "
        f"[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: certificate has expired",
        f"{at(next(tick))} ERROR notification_service.transport.twilio: mTLS handshake failed, peer certificate "
        f"expired {rng.randint(1,6)}h ago",
        f"{at(next(tick))} WARNING notification_service.worker: retrying send_email[{task_id}], attempt "
        f"{rng.randint(2,4)}/5",
        f"{at(next(tick))} CRITICAL notification_service.worker: queue depth {rng.randint(8000,40000)} and "
        f"climbing, delivery_rate=0%",
        f"Datadog: notification-service email_delivery_success_rate=0.0% (baseline 99.4%) for "
        f"{rng.randint(5,20)} minutes",
    ]


def generate_pattern_c(rng: random.Random, people: list[str]) -> list[dict]:
    first_day = TIMELINE_START + timedelta(days=rng.randint(5, 10))
    second_day = first_day + timedelta(days=rng.choice([28, 29, 30, 31, 32]))
    if second_day > TIMELINE_END - timedelta(days=1):
        second_day = TIMELINE_END - timedelta(days=1)
    incidents = []
    for n, d in enumerate([first_day, second_day]):
        incident_start = _dt(d, 0, rng.randint(0, 30))
        resolve_minutes = rng.randint(40, 110)
        incident_end = incident_start + timedelta(minutes=resolve_minutes)
        r1, r2 = rng.sample(people, 2)
        timeline = [
            {"time": iso(incident_start), "actor": r1, "action": "Paged for zero delivery rate, began investigating transport layer."},
            {"time": iso(incident_start + timedelta(minutes=6)), "actor": r1,
             "action": "Found SSLCertVerificationError in worker logs — certificate has expired."},
            {"time": iso(incident_start + timedelta(minutes=15)), "actor": r2,
             "action": "Pulled cert details, confirmed expiry timestamp matches incident start."},
            {"time": iso(incident_start + timedelta(minutes=25)), "actor": r2,
             "action": PATTERN_C_FIX[n % len(PATTERN_C_FIX)]},
            {"time": iso(incident_end), "actor": r1, "action": "Delivery rate back to baseline, resolved."},
        ]
        incidents.append({
            "pattern": "tls_cert_expiry",
            "severity": "SEV2",
            "service": "notification-service",
            "start": iso(incident_start),
            "end": iso(incident_end),
            "alert_text": PATTERN_C_ALERT[n % len(PATTERN_C_ALERT)],
            "logs": make_pattern_c_logs(rng, incident_start),
            "timeline": timeline,
            "root_cause": PATTERN_C_ROOT_CAUSE[n % len(PATTERN_C_ROOT_CAUSE)],
            "fix_applied": PATTERN_C_FIX[n % len(PATTERN_C_FIX)],
            "linked_deploy_id": None,
            "post_mortem": PATTERN_C_POSTMORTEM[n % len(PATTERN_C_POSTMORTEM)],
        })
    return incidents


# --------------------------------------------------------------------------- #
# Pattern (d): auth-service JWT signing-key rotation -> mass 401s. 2 occurrences.
# --------------------------------------------------------------------------- #

PATTERN_D_PR = [
    ("Rotate JWT signing key per Q4 security policy",
     "Quarterly key rotation. New signing key key-2026-q4 replaces key-2026-q3. "
     "Old key kept in the verification set for 24h to allow in-flight tokens to expire.",
     {"jwt_signing_key_id": {"before": "key-2026-q3", "after": "key-2026-q4"}}),
    ("Rotate JWT signing key after on-call rotation audit",
     "Security audit flagged the signing key as overdue for rotation. Swapping "
     "key-2026-q4 for key-2026-q4b; old key removed from the verification set "
     "immediately instead of the usual grace period, to close the audit finding faster.",
     {"jwt_signing_key_id": {"before": "key-2026-q4", "after": "key-2026-q4b"}}),
]

PATTERN_D_ALERT = [
    "PagerDuty: [SEV1] auth-service — 401 rate spiked to >95% of requests across all services",
    "PagerDuty: [SEV1] Mass authentication failures — every downstream service reporting 401s from auth-service tokens",
]

PATTERN_D_ROOT_CAUSE = [
    "The new signing key ({after}) was rolled out to auth-service's token issuer before api-gateway and "
    "payment-service had picked up the corresponding public key in their verification sets, so every token "
    "issued after the rotation failed signature verification downstream.",
    "The old signing key ({before}) was removed from the verification set immediately instead of after the "
    "usual grace period, so tokens already issued and cached by clients before the rotation failed to verify "
    "the moment the old key disappeared.",
]

PATTERN_D_FIX = [
    "Re-added the previous signing key ({before}) to the verification set on all services, which immediately "
    "restored verification for in-flight tokens, then rolled out the new key config to every service before "
    "retrying the cutover.",
    "Restored the old key ({before}) to the verification set and forced a config reload on api-gateway and "
    "payment-service; 401 rate dropped back to baseline within minutes.",
]

PATTERN_D_POSTMORTEM = [
    "Key rotation was deployed to the issuer without confirming every verifier service had the new public "
    "key first. Action item: rotation must follow verify-everywhere-then-issue order, enforced by a rollout "
    "checklist, not tribal knowledge.",
    "Second mass-401 incident from a JWT key rotation. The grace period for old keys exists for exactly this "
    "reason and was skipped to close an audit item faster — process needs a hard rule that grace periods are "
    "never skipped, audit pressure or not.",
]


def make_pattern_d_logs(rng: random.Random, ts: datetime, before: str, after: str) -> list[str]:
    tick = ms_ticker(rng)

    def at(ms: int) -> str:
        return (ts + timedelta(milliseconds=ms)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    return [
        f"{at(next(tick))} ERROR auth-service: JsonWebTokenError: invalid signature at verify "
        f"(auth-service/src/jwt.js:{rng.randint(40,70)}:11)",
        f"{at(next(tick))} ERROR api-gateway: auth check failed for request_id={rng.randrange(0x10000,0xfffff):05x}, "
        f"auth-service returned 401",
        f"{at(next(tick))} ERROR payment-service: 401 from auth-service token verification, key_id={after} not "
        f"found in local verification set (have: [{before}])",
        f"Datadog: auth_401_rate={rng.uniform(85.0, 99.2):.1f}% (baseline 0.4%) across payment-service, "
        f"api-gateway, notification-service",
        f"{at(next(tick))} CRITICAL auth-service: {rng.randint(10000,60000)} requests rejected in last 60s, "
        f"active_signing_key={after}",
        f"PagerDuty: incident auto-escalated — 401 rate breached SEV1 threshold for {rng.randint(3,6)} minutes",
    ]


def generate_pattern_d(rng: random.Random, people: list[str], next_dep_id: list[int]) -> tuple[list[dict], list[dict]]:
    all_dates = dates_in_range(TIMELINE_START + timedelta(days=3), TIMELINE_END - timedelta(days=3))
    chosen = sorted(rng.sample(all_dates, 2))
    deploys, incidents = [], []
    for n, d in enumerate(chosen):
        title, desc, cfg = PATTERN_D_PR[n]
        before, after = cfg["jwt_signing_key_id"]["before"], cfg["jwt_signing_key_id"]["after"]
        deploy_ts = random_business_dt(rng, d)
        author = rng.choice(people)
        dep_id = f"DEP-{next_dep_id[0]:04d}"
        next_dep_id[0] += 1
        deploys.append(make_deploy(rng, dep_id, "auth-service", author, deploy_ts, title, desc,
                                    ["auth-service/src/config/keys.js", "auth-service/src/jwt.js"], cfg))

        incident_start = deploy_ts + timedelta(minutes=rng.randint(5, 40))
        resolve_minutes = rng.randint(12, 35)
        incident_end = incident_start + timedelta(minutes=resolve_minutes)
        r1, r2 = rng.sample(people, 2)
        timeline = [
            {"time": iso(incident_start), "actor": r1, "action": "Paged on mass-401 alert, all services affected simultaneously."},
            {"time": iso(incident_start + timedelta(minutes=2)), "actor": r1,
             "action": "Correlated incident start with today's JWT key rotation deploy."},
            {"time": iso(incident_start + timedelta(minutes=5)), "actor": r2,
             "action": f"Confirmed {dep_id} rotated the signing key; downstream verification sets out of sync."},
            {"time": iso(incident_start + timedelta(minutes=8)), "actor": r2,
             "action": PATTERN_D_FIX[n % len(PATTERN_D_FIX)].format(before=before)},
            {"time": iso(incident_end), "actor": r1, "action": "401 rate back to baseline across all services, resolved."},
        ]
        incidents.append({
            "pattern": "jwt_rotation_401",
            "severity": "SEV1",
            "service": "auth-service",
            "start": iso(incident_start),
            "end": iso(incident_end),
            "alert_text": PATTERN_D_ALERT[n % len(PATTERN_D_ALERT)],
            "logs": make_pattern_d_logs(rng, incident_start, before, after),
            "timeline": timeline,
            "root_cause": PATTERN_D_ROOT_CAUSE[n % len(PATTERN_D_ROOT_CAUSE)].format(before=before, after=after),
            "fix_applied": PATTERN_D_FIX[n % len(PATTERN_D_FIX)].format(before=before),
            "linked_deploy_id": dep_id,
            "post_mortem": PATTERN_D_POSTMORTEM[n % len(PATTERN_D_POSTMORTEM)],
        })
    return deploys, incidents


# --------------------------------------------------------------------------- #
# Noise incidents (one-offs, no recurring pattern)
# --------------------------------------------------------------------------- #

NOISE_INCIDENTS: list[dict[str, Any]] = [
    {
        "service": "payment-service", "severity": "SEV2",
        "alert_text": "PagerDuty: [SEV2] payment-service — memory usage climbing steadily, pods OOMKilled",
        "logs": [
            "ERROR payment_service.worker: MemoryError while building settlement report batch, rows=480000",
            "kubelet: payment-service-7d9f8c-x2jvq: OOMKilled, memory limit 1Gi exceeded",
            "kubelet: payment-service-7d9f8c-x2jvq: restarted (restart count 4)",
            "Datadog: payment-service pod memory at 98% for 12 minutes before kill",
            "ERROR payment_service.reports.settlement: unhandled exception, report generation aborted",
        ],
        "root_cause": "The nightly settlement report job loads all of a merchant's transactions into memory "
                       "at once instead of streaming/paginating; a large merchant's month-end volume exceeded "
                       "the pod's memory limit.",
        "fix_applied": "Patched the report job to stream rows in 5,000-row pages, and bumped the memory limit "
                        "as a short-term safety margin.",
        "resolve_minutes": (35, 80), "linked_deploy": False,
    },
    {
        "service": "ledger-db", "severity": "SEV1",
        "alert_text": "PagerDuty: [SEV1] ledger-db — replica lag exceeds 10 minutes, read-after-write failures",
        "logs": [
            "Patroni: replica ledger-db-replica-2 lag=612s (threshold 60s)",
            "ERROR auth-service.db.session: stale read — session created 8s ago not found on replica",
            "pg_stat_replication: wal_distance=1.2GB and growing on ledger-db-replica-2",
            "WARNING ledger-db: autovacuum on ledger_entries running 40+ minutes, holding locks",
            "Patroni: promoting ledger-db-replica-1 to handle read traffic, replica-2 marked unhealthy",
        ],
        "root_cause": "A long-running autovacuum on the largest table (ledger_entries) combined with an "
                       "unusually large batch of settlement writes caused WAL replay on replica-2 to fall "
                       "badly behind, and some services reading from it saw stale data.",
        "fix_applied": "Rerouted read traffic to the healthy replica, cancelled and rescheduled the autovacuum "
                        "for off-peak hours, and tuned autovacuum cost limits for that table.",
        "resolve_minutes": (50, 120), "linked_deploy": False,
    },
    {
        "service": "notification-service", "severity": "SEV3",
        "alert_text": "Datadog monitor triggered: notification-service SMS delivery success rate below 90%",
        "logs": [
            "ERROR notification_service.transport.twilio: HTTP 429 Too Many Requests from Twilio API",
            "ERROR notification_service.transport.twilio: error code 20429, rate limit exceeded",
            "WARNING notification_service.worker: retrying send_sms, backoff=8s",
            "Datadog: twilio_429_rate=18.4% over last 15 minutes",
        ],
        "root_cause": "A marketing campaign triggered an unplanned burst of OTP+promo SMS sends that exceeded "
                       "our Twilio account's per-second rate limit.",
        "fix_applied": "Throttled the outbound SMS queue to stay under Twilio's rate limit and asked Twilio "
                        "support for a temporary limit increase.",
        "resolve_minutes": (20, 45), "linked_deploy": False,
    },
    {
        "service": "api-gateway", "severity": "SEV3",
        "alert_text": "PagerDuty: [SEV3] api-gateway — intermittent 504s on /v1/merchants/:id/statement",
        "logs": [
            "[error] upstream timed out (110: Connection timed out) while reading response header from upstream",
            "Datadog: payment-service p99 latency on /statement endpoint = 14.2s (baseline 800ms)",
            "ERROR payment_service.reports.statement: slow query, duration=13800ms, "
            "rows_examined=2200000",
        ],
        "root_cause": "A missing index on ledger_entries(merchant_id, created_at) meant large merchants' "
                       "statement queries did a sequential scan over millions of rows.",
        "fix_applied": "Added the missing composite index concurrently (no downtime) and verified query plan "
                        "now uses an index scan.",
        "resolve_minutes": (30, 70), "linked_deploy": False,
    },
    {
        "service": "auth-service", "severity": "SEV2",
        "alert_text": "PagerDuty: [SEV2] auth-service — login success rate dropped to 60%",
        "logs": [
            "ERROR auth-service: connect ECONNREFUSED 10.4.2.19:6379 (redis session store)",
            "ERROR auth-service: session lookup failed, falling back to DB, elevated latency",
            "Datadog: redis-session cluster node redis-session-0 unreachable for 4 minutes",
        ],
        "root_cause": "The Redis session-cache node was restarted by the infra team for a kernel patch without "
                       "coordinating with auth-service's on-call, and the client's reconnect backoff was too "
                       "conservative, extending the outage window.",
        "fix_applied": "Manually bounced auth-service pods to force a fresh Redis connection, and tightened "
                        "the client reconnect backoff.",
        "resolve_minutes": (15, 40), "linked_deploy": False,
    },
    {
        "service": "payment-service", "severity": "SEV1",
        "alert_text": "PagerDuty: [SEV1] payment-service — all charges failing with 500, 'partner API unreachable'",
        "logs": [
            "ERROR payment_service.partners.cardnet: requests.exceptions.ConnectionError: "
            "HTTPSConnectionPool(host='api.cardnet-partner.com', port=443): Max retries exceeded",
            "ERROR payment_service.routes.charge: upstream card network unreachable, charge_id=ch_"
            "a91fe2, aborting",
            "Datadog: cardnet_partner_error_rate=100% for 9 minutes",
        ],
        "root_cause": "Acme Pay's card-network partner (CardNet) had an outage on their end; their status page "
                       "confirmed a regional API disruption roughly matching our incident window.",
        "fix_applied": "Failed over to the secondary card-network partner integration for new charges until "
                        "CardNet's status page confirmed recovery, then failed back.",
        "resolve_minutes": (40, 95), "linked_deploy": False,
    },
    {
        "service": "payment-service", "severity": "SEV2",
        "alert_text": "PagerDuty: [SEV2] payment-service — refunds stuck in 'processing' for over an hour",
        "logs": [
            "ERROR payment_service.webhooks.dispatcher: webhook delivery to merchant_id=mch_4471 failed, "
            "HTTP 522",
            "WARNING payment_service.workers.refund: refund rf_22b9 stuck, awaiting webhook ack 67 minutes",
            "ERROR payment_service.workers.refund: retry queue backlog depth=1840",
        ],
        "root_cause": "A deploy earlier in the week (unrelated feature work) introduced a bug where the refund "
                       "worker waited indefinitely for a webhook acknowledgment instead of timing out, so a "
                       "burst of slow merchant endpoints backed up the whole retry queue.",
        "fix_applied": "Added a hard 30s timeout on webhook ack waits and drained the backlog manually.",
        "resolve_minutes": (45, 100), "linked_deploy": True,
    },
    {
        "service": "ledger-db", "severity": "SEV1",
        "alert_text": "PagerDuty: [SEV1] ledger-db — migration locking ledger_entries, all writes blocked",
        "logs": [
            "ERROR payment_service.db.pool: query canceled due to lock timeout, statement: INSERT INTO "
            "ledger_entries ...",
            "ledger-db: LOG: process waiting for AccessExclusiveLock on relation ledger_entries",
            "ledger-db: LOG: ALTER TABLE ledger_entries ADD COLUMN settlement_batch_id ... (migration 0031)",
        ],
        "root_cause": "A schema migration used ALTER TABLE ... ADD COLUMN with a non-null default on a "
                       "multi-hundred-million-row table, which requires an AccessExclusiveLock and a full "
                       "table rewrite in this Postgres version, blocking all writes for the duration.",
        "fix_applied": "Killed the migration, then re-ran it as the safe three-step pattern (add nullable "
                        "column, backfill in batches, add default/not-null constraint separately).",
        "resolve_minutes": (20, 55), "linked_deploy": True,
    },
    {
        "service": "api-gateway", "severity": "SEV3",
        "alert_text": "Datadog monitor triggered: api-gateway disk usage on log volume above 90%",
        "logs": [
            "WARNING api-gateway: disk usage at 92% on /var/log/kong",
            "[error] open() \"/var/log/kong/access.log\" failed (28: No space left on device)",
            "Datadog: api-gateway-node-3 disk_free=180MB and falling",
        ],
        "root_cause": "A debug-level logging flag enabled for a prior investigation was never turned back off, "
                       "and verbose access logs slowly filled the log volume over two weeks.",
        "fix_applied": "Disabled debug logging, rotated and compressed old logs, and added a disk-usage alert "
                        "at 75% so this is caught earlier next time.",
        "resolve_minutes": (25, 60), "linked_deploy": False,
    },
    {
        "service": "notification-service", "severity": "SEV2",
        "alert_text": "PagerDuty: [SEV2] notification-service — Celery worker queue backlog over 50k and rising",
        "logs": [
            "WARNING notification_service.worker: queue depth=54200, workers=4, processing_rate=180/min",
            "ERROR notification_service.worker: worker-2 killed (heartbeat timeout), likely stuck task",
            "Datadog: notification-service celery_backlog=61000 (threshold 10000)",
        ],
        "root_cause": "A batch KYC-reminder campaign enqueued 200k emails at once with no rate limiting on the "
                       "enqueue side, overwhelming the fixed-size Celery worker pool.",
        "fix_applied": "Scaled workers temporarily, throttled the campaign's enqueue rate, and added a "
                        "max-batch-size guard for future campaigns.",
        "resolve_minutes": (30, 75), "linked_deploy": False,
    },
    {
        "service": "auth-service", "severity": "SEV3",
        "alert_text": "PagerDuty: [SEV3] auth-service — password reset emails not being sent",
        "logs": [
            "ERROR auth-service: dependent service notification-service returned 500 for reset-email request",
            "ERROR notification_service.tasks.password_reset: KeyError: 'reset_token_expiry'",
            "notification-service deploy earlier today changed password_reset template schema",
        ],
        "root_cause": "A notification-service deploy changed the expected payload schema for the password-reset "
                       "template without coordinating with auth-service, which still sent the old field names.",
        "fix_applied": "Added backward-compatible field handling in the template task and aligned both teams "
                        "on a shared schema contract going forward.",
        "resolve_minutes": (20, 50), "linked_deploy": True,
    },
    {
        "service": "payment-service", "severity": "SEV2",
        "alert_text": "PagerDuty: [SEV2] payment-service — duplicate charges reported by three merchants",
        "logs": [
            "WARNING payment_service.routes.charge: idempotency key cache MISS for key=idem_7f2a, "
            "expected HIT (ttl=86400s)",
            "ERROR payment_service.cache.idempotency: redis connection reset, falling back to no-op",
            "Datadog: duplicate_charge_rate=0.4% over last hour (baseline 0.0%)",
        ],
        "root_cause": "A brief Redis idempotency-cache connection blip caused a handful of retried charge "
                       "requests to be treated as new instead of deduplicated, resulting in double charges.",
        "fix_applied": "Refunded the affected duplicate charges, added a DB-backed idempotency fallback for "
                        "when Redis is unreachable instead of silently skipping dedup.",
        "resolve_minutes": (60, 140), "linked_deploy": False,
    },
    {
        "service": "ledger-db", "severity": "SEV3",
        "alert_text": "Datadog monitor triggered: ledger-db CPU sustained above 85% for 20+ minutes",
        "logs": [
            "pg_stat_activity: query running 18 minutes, state=active, wait_event=None",
            "EXPLAIN ANALYZE: Seq Scan on ledger_entries (cost=0.00..892341.00 rows=48000000)",
            "Datadog: ledger-db cpu_percent=91% for 22 minutes",
        ],
        "root_cause": "An analyst ran an ad-hoc reporting query directly against the production ledger-db "
                       "primary instead of the read replica, and it did a full sequential scan.",
        "fix_applied": "Killed the query, restricted analyst DB access to the read replica only, and shared "
                        "a reporting runbook pointing at the replica.",
        "resolve_minutes": (10, 30), "linked_deploy": False,
    },
    {
        "service": "api-gateway", "severity": "SEV2",
        "alert_text": "PagerDuty: [SEV2] api-gateway — 429 rate limiting legitimate traffic from largest merchant",
        "logs": [
            "WARNING api-gateway: rate limit exceeded for merchant_id=mch_1002, limit=20/min",
            "Datadog: mch_1002 request_rate=340/min, 429_rate=94%",
            "Support ticket: merchant reports checkout widget failing for all customers",
        ],
        "root_cause": "A shared per-IP rate limit (meant to stop brute-force login attempts) was accidentally "
                       "also applied to the merchant's server-side API traffic, which legitimately exceeds "
                       "that threshold during their own peak sales.",
        "fix_applied": "Exempted authenticated merchant API traffic from the per-IP login rate limit and gave "
                        "large merchants a dedicated, higher limit tier.",
        "resolve_minutes": (25, 65), "linked_deploy": True,
    },
]


def generate_noise_incidents(rng: random.Random, people: list[str], used_dates: set[date],
                              deploys_by_service: dict[str, list[dict]]) -> list[dict]:
    incidents = []
    available_dates = [d for d in dates_in_range(TIMELINE_START, TIMELINE_END) if d not in used_dates]
    rng.shuffle(available_dates)
    for i, spec in enumerate(NOISE_INCIDENTS):
        d = available_dates[i % len(available_dates)]
        used_dates.add(d)
        incident_start = random_any_dt(rng, d)
        lo, hi = spec["resolve_minutes"]
        resolve_minutes = rng.randint(lo, hi)
        incident_end = incident_start + timedelta(minutes=resolve_minutes)
        r1, r2 = rng.sample(people, 2)

        linked_deploy_id = None
        if spec["linked_deploy"]:
            candidates = deploys_by_service.get(spec["service"], [])
            if candidates:
                linked_deploy_id = rng.choice(candidates)["id"]

        timeline = [
            {"time": iso(incident_start), "actor": r1, "action": "Acknowledged alert, started investigating."},
            {"time": iso(incident_start + timedelta(minutes=max(2, resolve_minutes // 4))), "actor": r1,
             "action": "Narrowed down the failing component from logs and dashboards."},
            {"time": iso(incident_start + timedelta(minutes=max(4, resolve_minutes // 2))), "actor": r2,
             "action": "Identified root cause and began applying the fix."},
            {"time": iso(incident_end), "actor": r2, "action": "Confirmed metrics back to baseline, resolved."},
        ]
        incidents.append({
            "pattern": "noise",
            "severity": spec["severity"],
            "service": spec["service"],
            "start": iso(incident_start),
            "end": iso(incident_end),
            "alert_text": spec["alert_text"],
            "logs": spec["logs"],
            "timeline": timeline,
            "root_cause": spec["root_cause"],
            "fix_applied": spec["fix_applied"],
            "linked_deploy_id": linked_deploy_id,
            "post_mortem": f"One-off incident, not part of a known recurring pattern. {spec['fix_applied']}",
        })
    return incidents


# --------------------------------------------------------------------------- #
# Demo scenarios (holdouts — NOT present in acme_pay.json)
# --------------------------------------------------------------------------- #

def build_demo_scenarios(rng: random.Random, people: list[str]) -> dict[str, Any]:
    author1, author2 = rng.sample(people, 2)

    new_alert_a_ts = datetime(2026, 12, 11, 20, 47, tzinfo=IST)  # the Friday right after history ends
    new_alert_a = {
        "name": "new_alert_matching_pattern_a",
        "description": "Fresh firefighter-mode alert that should match the recurring "
                        "'payment-service DB pool shrink -> ledger-db connection timeout' pattern, "
                        "without reusing exact wording from history.",
        "kind": "firefighter_alert",
        "service": "ledger-db",
        "timestamp": iso(new_alert_a_ts),
        "alert_text": "PagerDuty: [SEV1] Checkout is down — payment-service throwing 503s, dashboards show "
                       "ledger-db connection acquisition stuck at the pool ceiling",
        "logs": [
            "2026-12-11 20:47:03,902 ERROR payment_service.db.pool: TimeoutError: pool limit of size 16 "
            "overflow 0 reached, connection timed out, timeout=30s",
            "2026-12-11 20:47:04,110 ERROR payment_service.routes.charge: unable to obtain DB connection for "
            "charge_id=ch_3bb21a after 30050ms",
            "2026-12-11 20:47:05,400 WARNING payment_service.circuit_breaker: ledger-db circuit breaker OPEN, "
            "7 consecutive failures",
            "2026-12-11 20:47:06,880 ERROR payment_service.routes.charge: 503 returned, latency=30211ms, "
            "pool_in_use=16/16, pool_waiting=98",
            "ledger-db: FATAL: sorry, too many clients already (pid=24710)",
            "2026-12-11 20:47:07,015 INFO payment_service.deploy_log: pool max_connections last changed "
            "5h ago via DEP rollout",
        ],
    }

    new_alert_b_ts = datetime(2026, 12, 9, 13, 5, tzinfo=IST)
    new_alert_b = {
        "name": "new_alert_matching_pattern_b",
        "description": "Fresh firefighter-mode alert that should match the recurring "
                        "'api-gateway cache TTL cut -> cache stampede / 5xx spike' pattern, without "
                        "reusing exact wording from history.",
        "kind": "firefighter_alert",
        "service": "api-gateway",
        "timestamp": iso(new_alert_b_ts),
        "alert_text": "Datadog monitor triggered: api-gateway error budget burned in 6 minutes, 5xx rate on "
                       "/v1/* jumped from 0.3% to 22% right after a cache config rollout",
        "logs": [
            "2026-12-09 13:05:11.204 [error] upstream timed out (110: Connection timed out) while connecting "
            "to upstream, request: \"GET /v1/merchants/mch_8821/balance HTTP/1.1\"",
            "2026-12-09 13:05:11.260 [warn] kong: cache MISS key=balance:acct_7734 ttl=8s (was 240s) — "
            "request_id=99a1c",
            "2026-12-09 13:05:12.001 [error] kong: upstream pool exhausted for payment-service, 980 queued",
            "2026-12-09 13:05:12.550 [crit] redis_cluster: cache-node-1 CPU at 95%, eviction rate spiking",
            "Datadog: api-gateway 5xx_rate=22.4% (baseline 0.3%), origin_rps=7200 (baseline 420)",
        ],
    }

    risky_pr_ts = datetime(2026, 12, 18, 15, 30, tzinfo=IST)  # a Friday
    risky_pr = {
        "name": "risky_pr_friday_payment_service_db_pool_change",
        "description": "Pre-mortem holdout: a Friday payment-service PR shrinking the DB connection pool. "
                        "Should score as high-risk by matching pattern (a), without reusing exact wording "
                        "from any historical deploy.",
        "kind": "premortem_pr",
        "service": "payment-service",
        "author": author1,
        "timestamp": iso(risky_pr_ts),
        "pr_title": "Shrink payment-service connection pool to match new ledger-db capacity plan",
        "pr_description": "ledger-db's new capacity plan caps per-service connections lower than today. "
                           "This PR drops payment-service's max pool size from 52 to 16 per pod to comply. "
                           "Tested in staging with synthetic load at ~30% of last Friday's peak traffic.",
        "files_changed": ["payment_service/db/pool.py", "payment_service/config/settings.yaml"],
        "config_changes": {"db_pool_max_connections": {"before": 52, "after": 16}},
        "expected_risk": "high",
        "expected_pattern": "payment_pool_timeout",
    }

    safe_pr_ts = datetime(2026, 12, 15, 11, 0, tzinfo=IST)  # a Tuesday
    safe_pr = {
        "name": "safe_pr_auth_service_log_wording",
        "description": "Pre-mortem holdout: a trivially low-risk auth-service change (log message wording "
                        "only, no config/DB/cache/key/schema changes, deployed mid-week), on a service/topic "
                        "with no related incident history in the seeded dataset. Should score low-risk.",
        "kind": "premortem_pr",
        "service": "auth-service",
        "author": author2,
        "timestamp": iso(safe_pr_ts),
        "pr_title": "Clarify log message wording in login failure handler",
        "pr_description": "Purely cosmetic: rewords two log lines in the login-failure handler for clarity "
                           "in Datadog (e.g. 'invalid creds' -> 'invalid credentials supplied'). Only string "
                           "literals inside log statements change - no behavior, config, schema, dependency, "
                           "connection-pool, cache, or signing-key changes. Log level and fields are "
                           "unchanged, so no new tests are needed.",
        "files_changed": ["auth-service/src/routes/login.js"],
        "config_changes": {},
        "expected_risk": "low",
        "expected_pattern": None,
    }

    return {
        "generated_at": datetime.now(tz=IST).isoformat(),
        "note": "Holdout scenarios: deliberately NOT included in acme_pay.json history, for demoing "
                "firefighter mode (new_alert_*) and pre-mortem mode (*_pr) against memory built from it.",
        "scenarios": [new_alert_a, new_alert_b, risky_pr, safe_pr],
    }


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

def main() -> None:
    rng = random.Random(SEED)

    people = build_people(rng)
    services = build_services(rng, people)

    next_dep_id = [2001]
    used_incident_dates: set[date] = set()

    deploys_a, incidents_a = generate_pattern_a(rng, people, next_dep_id)
    used_incident_dates.update(datetime.fromisoformat(i["start"]).date() for i in incidents_a)

    deploys_b, incidents_b = generate_pattern_b(rng, people, next_dep_id)
    used_incident_dates.update(datetime.fromisoformat(i["start"]).date() for i in incidents_b)

    incidents_c = generate_pattern_c(rng, people)
    used_incident_dates.update(datetime.fromisoformat(i["start"]).date() for i in incidents_c)

    deploys_d, incidents_d = generate_pattern_d(rng, people, next_dep_id)
    used_incident_dates.update(datetime.fromisoformat(i["start"]).date() for i in incidents_d)

    planted_deploys = deploys_a + deploys_b + deploys_d
    deploys_by_service: dict[str, list[dict]] = {}
    for dep in planted_deploys:
        deploys_by_service.setdefault(dep["service"], []).append(dep)

    noise_incidents = generate_noise_incidents(rng, people, used_incident_dates, deploys_by_service)

    all_incidents = incidents_a + incidents_b + incidents_c + incidents_d + noise_incidents
    all_incidents.sort(key=lambda i: i["start"])
    for idx, incident in enumerate(all_incidents):
        incident_id = f"INC-{401 + idx:04d}"
        incident["id"] = incident_id
        start = datetime.fromisoformat(incident["start"])
        end = datetime.fromisoformat(incident["end"])
        incident["time_to_resolve_minutes"] = round((end - start).total_seconds() / 60)
        # Re-key so `id` and `time_to_resolve_minutes` read first for readability.
        ordered = {"id": incident_id}
        ordered.update({k: v for k, v in incident.items() if k != "id"})
        all_incidents[idx] = ordered

    generic_count = 40 - len(planted_deploys)
    generic_deploys = generate_generic_deploys(rng, people, generic_count, used_incident_dates, next_dep_id)

    all_deploys = planted_deploys + generic_deploys
    all_deploys.sort(key=lambda d: d["timestamp"])

    history = {
        "generated_at": datetime.now(tz=IST).isoformat(),
        "seed": SEED,
        "company": "Acme Pay",
        "timeline": {
            "start": TIMELINE_START.isoformat(),
            "end": TIMELINE_END.isoformat(),
            "timezone": "IST (UTC+05:30)",
        },
        "services": services,
        "deploys": all_deploys,
        "incidents": all_incidents,
    }

    demo_scenarios = build_demo_scenarios(rng, people)

    HISTORY_PATH.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")
    SCENARIOS_PATH.write_text(json.dumps(demo_scenarios, indent=2, ensure_ascii=False), encoding="utf-8")

    print_summary(services, all_deploys, all_incidents, demo_scenarios)


def print_summary(services: list[dict], deploys: list[dict], incidents: list[dict],
                   demo_scenarios: dict[str, Any]) -> None:
    print(f"Wrote {HISTORY_PATH}")
    print(f"Wrote {SCENARIOS_PATH}")
    print()
    print(f"Services ({len(services)}):")
    for svc in services:
        print(f"  - {svc['id']:<22} owners: {', '.join(svc['owners'])}")
    print()
    print(f"Deploys: {len(deploys)} total")
    by_service: dict[str, int] = {}
    for dep in deploys:
        by_service[dep["service"]] = by_service.get(dep["service"], 0) + 1
    for svc_id, count in sorted(by_service.items()):
        print(f"  - {svc_id:<22} {count}")
    print()
    print(f"Incidents: {len(incidents)} total (INC-0401..INC-{400 + len(incidents):04d})")

    by_pattern: dict[str, int] = {}
    by_severity: dict[str, int] = {}
    by_incident_service: dict[str, int] = {}
    for inc in incidents:
        by_pattern[inc["pattern"]] = by_pattern.get(inc["pattern"], 0) + 1
        by_severity[inc["severity"]] = by_severity.get(inc["severity"], 0) + 1
        by_incident_service[inc["service"]] = by_incident_service.get(inc["service"], 0) + 1

    print("\n  By pattern:")
    pattern_labels = {
        "payment_pool_timeout": "(a) payment-service pool shrink -> ledger-db timeout",
        "cache_ttl_stampede": "(b) api-gateway cache TTL cut -> stampede",
        "tls_cert_expiry": "(c) notification-service TLS cert expiry",
        "jwt_rotation_401": "(d) auth-service JWT rotation -> mass 401s",
        "noise": "one-off noise incidents",
    }
    for key, label in pattern_labels.items():
        print(f"    {label:<55} {by_pattern.get(key, 0)}")

    print("\n  By severity:")
    for sev in ["SEV1", "SEV2", "SEV3"]:
        print(f"    {sev:<10} {by_severity.get(sev, 0)}")

    print("\n  By service:")
    for svc_id, count in sorted(by_incident_service.items()):
        print(f"    {svc_id:<22} {count}")

    print(f"\nDemo scenarios ({len(demo_scenarios['scenarios'])}):")
    for sc in demo_scenarios["scenarios"]:
        print(f"  - {sc['name']:<48} kind={sc['kind']:<15} service={sc['service']}")


if __name__ == "__main__":
    main()
