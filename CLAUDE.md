\# Project: DéjàVu — incident-response agent with long-term memory



\## What it is

An AI on-call engineer for a fictional fintech "Acme Pay". It remembers every past

production incident using Hindsight (Vectorize's agent memory) and:

1\. Firefighter mode: given an alert/error log, finds similar past incidents and

&#x20;  returns root cause, matching incident IDs, the fix that worked, and time-to-fix.

2\. Pre-mortem mode: given a PR/deploy description, warns if similar changes caused

&#x20;  outages before.

3\. Learns: every resolved incident's post-mortem is retained back into memory.

Built for a hackathon judged on: innovation 30%, use of Hindsight memory 25%,

technical quality 20%, UX 15%, real-world impact 10%.



\## Stack

\- Python 3.11+, FastAPI, Pydantic v2, uvicorn

\- Hindsight Python SDK: `pip install hindsight-client` → `from hindsight\_client import Hindsight`

\- LLM: Groq (`groq` Python SDK), model from env GROQ\_MODEL (default openai/gpt-oss-120b)

\- Frontend: single-page vanilla HTML/CSS/JS served by FastAPI (no React, no build step)

\- Config from .env via pydantic-settings. Never hard-code or print API keys.



\## Hindsight SDK reference (Cloud API base URL: https://api.hindsight.ai — verify calls against https://hindsight.ai/oss/sdks/python if one fails)

client = Hindsight(base\_url=..., api\_key=..., timeout=30.0)

client.create\_bank(bank\_id=..., name=..., mission="...",

&#x20;                  disposition={"skepticism": 4, "literalism": 3, "empathy": 2})

client.retain(bank\_id=..., content="...", context="...", timestamp=datetime(...),

&#x20;             document\_id="INC-0412", metadata={"service": "...", "kind": "incident"},

&#x20;             retain\_async=False)

res = client.recall(bank\_id=..., query="...", types=\["world","experience","observation"],

&#x20;                   max\_tokens=4096, budget="mid")   # res.results -> items with .text, .type

ans = client.reflect(bank\_id=..., query="...", budget="mid", context="...")  # ans.text

client.list\_mental\_models(bank\_id=...)

Observations are retrieved with recall(..., types=\["observation"]).

If any signature differs in the installed version, inspect the installed package

(help(), dir(), source) and adapt — do not guess.



\## Architecture

app/

&#x20; main.py            FastAPI app, routes, static files

&#x20; config.py          settings from .env

&#x20; memory.py          ALL Hindsight calls live here (wrapper class MemoryService)

&#x20; llm.py             ALL Groq calls live here (retries, JSON parsing, fallbacks)

&#x20; agents/firefighter.py

&#x20; agents/premortem.py

&#x20; agents/learner.py  turns a resolved incident into a post-mortem and retains it

&#x20; schemas.py         Pydantic request/response models

data/                synthetic dataset (JSON) + generator script

scripts/seed.py      replays history into Hindsight with original timestamps

static/index.html, app.js, styles.css

tests/



\## Rules

\- Memory ON/OFF must be a real switch: OFF = same LLM prompt with no recalled context.

\- Every response that used memory must return the evidence (incident IDs + snippets)

&#x20; so the UI can show WHY the agent said it.

\- LLM output must be strict JSON validated by Pydantic. On invalid JSON or a Groq

&#x20; tool/function-calling error: retry up to 2 times with a repair prompt, then

&#x20; return a safe fallback response — never a 500 during a demo.

\- Wrap Hindsight calls with timeouts and clear error messages.

\- Keep functions small, typed, with docstrings. Write pytest tests for parsing and

&#x20; fallback logic (mock Groq and Hindsight).

\- Ask me before adding any new external service or dependency not listed here.

