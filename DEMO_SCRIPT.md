# DéjàVu — 90-second demo script

Before judging: set `DEMO_MODE=true` in `.env`, restart the server, and seed
all 25 incidents once (Memory Timeline tab → **Seed all 25**). Keep the
Firefighter tab open and the alert fields empty so the dropdown selection is
visibly deliberate.

| Time | Click | Say |
|---|---|---|
| 0:00–0:10 | (Firefighter tab, nothing clicked yet) | "Every on-call engineer re-solves the same incident every few weeks, because the fix lives in someone's head, not in a system you can query at 3am. DéjàVu is that system — it remembers every past incident, and uses that memory to diagnose, warn, and learn." |
| 0:10–0:20 | **Firefighter tab** → "Load demo scenario" dropdown → select `ledger-db — new alert matching pattern a` | "This is a fresh alert — it was never seeded into memory, so nothing here is just the model parroting old text back." |
| 0:20–0:40 | Click **Compare ON vs OFF** | "Watch the two columns. Without memory, the model is guessing from the alert text alone — low confidence, no root cause it can point to. With memory, it recalled four past incidents with the exact same pattern — a DB pool shrink causing ledger-db timeouts — and it's confident." |
| 0:40–0:50 | Point at the **summary banner** above the two columns | "This banner is the whole pitch in one line: memory found 4 past incidents, confidence jumped from about 30% to 86%, and tens of minutes of investigation time saved. Glance at the OFF column's own suggested steps — without memory, it's reasoning from raw symptoms alone, and it will sometimes recommend *reducing the pool size further* to relieve pressure, since 'too many clients' sounds like too much demand. That's the exact mistake that caused this outage four times before. Memory doesn't just add confidence, it prevents a real wrong answer." |
| 0:50–1:00 | Click an incident chip (e.g. `INC-0401`) in the WITH MEMORY column | "Every claim is backed by evidence — click any matched incident and you see the actual retained memory snippet it's grounded in, not a hallucinated citation." |
| 1:00–1:15 | **Pre-mortem tab** → load `payment-service — risky pr friday payment service db pool change` → click **Assess risk** | "Now the other side: before you ship. This PR shrinks the same connection pool, on a Friday. DéjàVu flags it **red** — high risk — citing the same incident history, and gives a rollback plan before it ever reaches production." |
| 1:15–1:25 | Switch dropdown to `auth-service — safe pr auth service log wording` → click **Assess risk** | "And it's not just pessimistic — a trivial, cosmetic log-wording change on a service with no related incident history scores **green**, low risk. It's discriminating, not just cautious." |
| 1:25–1:35 | **Learned Patterns tab** → click **Refresh** if empty | "Hindsight found these patterns by itself — I never labeled them. It synthesized across dozens of differently-worded incidents and recovered the real recurring failure modes, each one showing exactly how many incidents support it." |
| 1:35–1:45 | Scroll the memory counter in the header | "Everything you just saw is backed by a real, growing memory — not a static lookup table. New incidents get retained the same way, and the agent gets smarter over time, incident by incident." |
| 1:45–1:50 | (closing) | "That's DéjàVu — an on-call engineer with long-term memory, built on Hindsight and Groq." |

## If something goes wrong live

- A result shows a small **⚡ cached** badge: that's `DEMO_MODE`'s safety net —
  the live Groq/Hindsight call failed or was slow, and the last known-good
  response for that exact scenario was served instead. Keep talking; it's
  working as intended.
- If a tab looks empty, the bank probably hasn't been seeded this session —
  go to Memory Timeline and click **Seed all 25**, or pre-seed before judging
  starts so this never has to happen on camera.
- The OFF column's exact wording (including whether it suggests shrinking the
  pool) varies run to run — it's a live LLM call with no memory to ground it.
  If it doesn't say that this time, just point at the confidence gap and the
  matched-incident count instead; don't wait for a specific sentence to appear.
