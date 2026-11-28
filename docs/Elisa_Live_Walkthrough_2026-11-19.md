# Elisa — live walkthrough findings (19 Nov 2026, `:5059`)

Run against `feat/elisa-tuesday` @ `9caec57` with its own DB
(`…/scratch/elisa_demo.db`) and vault (`…/scratch/elisa_vault`), after the package-2
review. Screenshots: `docs/demo-shots-elisa/01..04-*.png`.

## What worked, in the order a lawyer would meet it

| Step | Result |
|---|---|
| Login → `/agent` | loads, JWT from `localStorage`, no service account |
| Elisa bubble → "Show my open tasks" | **correct answer** after data existed: `1 task(s): Collect client documents — pending — due 2026-11-22` |
| Write intent ("Create task Send filing receipt …") | **stopped at approval**: "I can do this for you — please confirm: Create task \"Send filing receipt\" on matter #1, due 2026-11-21" with Confirm / Cancel |
| Confirm | `Done — it is in your workspace.` — verified in `/api/tasks/`: **exactly one** row, `pending`, due `2026-11-21` |

## Three findings that matter for Tuesday

**F1 — a fresh Elisa DB answers "No matching tasks."** The first run of the walkthrough
on an empty database returned `No matching tasks.`, which is correct behaviour and a
terrible demo. `seed_agent_demo.py` creates the `Rasing separazione` matter and its first
task; until it ran, Elisa had nothing to talk about.

→ **Tuesday rule:** before any Elisa demo, run `python seed_agent_demo.py` against
whichever DB the server is using, then ask one read question to confirm she sees data.

**F2 — MODE reads "Offline rule brain by default".** With `LEXFLOW_AGENT_LLM_ROUTING=0`
her answers come from the deterministic rule brain, not a model. It is honest, cheap and
predictable — and it will look mechanical to a lawyer who expects conversation. The page
states it plainly, so it cannot embarrass us; but the demo script should choose one story
(see F3) instead of mixing.

**F3 — two surfaces, two audiences.** `/agent` is labelled *IN-APP AGENT SPIKE* and shows
run history, audit trail and pending approvals — that is the **operator** view. The bubble
is the **lawyer** view. The floating panel overlays the run-history card on `/agent`
(text clipped behind it), so do not demo `/agent` and the bubble at the same time.

## Recommendation for the Tuesday Elisa demo (no schema change)

1. Lawyer path only: a normal page → bubble → read question → write intent → Confirm.
2. Keep `LEXFLOW_AGENT_LLM_ROUTING=0` for the demo (deterministic, no API spend, no
   network dependency), and say so out loud once: "she answers from your records; she
   does not invent."
3. Never open `/agent` during the client demo; keep it as the operator proof if asked
   "how do you control her?" — audit trail + approvals + kill switch are all there.

## Kill switch, after the fix (verified live)

```
engage  → {"kill_switch": true}
chat    → 403 {"error": "The agent is paused for this workspace (kill switch engaged)"}
release → {"kill_switch": false}
chat    → 200  2 task(s): Send filing receipt — pending — due 2026-11-21 …
```

Before the fix the switch only stopped *draft creation*; chat and approvals kept working.
Fixed in `5f39882` (guard + four routes + JSON 403 handler), covered by
`tests/test_agent_kill_switch_enforcement.py`. **Not merged into the demo branch yet.**

## Verification commands used

```bash
curl -s http://127.0.0.1:5059/health
curl -s -X POST http://127.0.0.1:5059/api/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"olesya00007@yahoo.com","password":"***"}'
curl -s http://127.0.0.1:5059/api/tasks/ -H "Authorization: Bearer $TOKEN"
```
