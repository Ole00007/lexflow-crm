# Elisa — in-app assistant (reference)

Source of truth for how Elisa works. Update this file in the same commit as any change to `crm/agent/`.
Code: `crm/agent/` · Tests: `tests/test_agent*.py` · Flag: `AGENT_ENABLED=1` (off by default; routes return 404 when off).

## Safety model
- Reads happen with the caller's own login (tenant isolation by the API itself).
- Writes (tasks, calendar events) are only **proposed**; the user confirms. The approval is bound to the exact content (hash) and expires. There is no delete tool.
- Text inside documents is untrusted data; the model is told never to follow instructions found in it.
- Documents leave the server for the model ONLY if `LEXFLOW_AGENT_LLM_DOCS=1`.

## Drafts (tool `draft_document`)
Kinds: `client_update`, `document_request`, `deadline_reminder` (client-facing), `strategy` (internal note for the lawyer).
- **Strategy** reads the matter's documents (up to `LEXFLOW_AGENT_LLM_MAX_CHARS`), uses its own prompt (facts with source, inferences, gaps, risks, next steps) and ignores client profiles.
- **Client profiles** (`crm/agent/profiles.py`): standard, executive, anxious, analytical, low_literacy, hostile. Chosen in chat ("anxious client", "profile: executive") or by the `profile` argument. An optional assistant ("assistant: Maria Rossi") addresses the draft to the client's PA, cc the client. A profile changes tone and structure only, never facts or rights.
- Add or override profiles without code: JSON file at `LEXFLOW_AGENT_PROFILES_FILE` (`{id: {label, formality, length, style, avoid}}`). Remove the file to revert.
- Every draft reply reports `profile`, `model` and `model_failures`. With no model (or when it fails) the offline template is returned.

## Notes to Obsidian (tool `save_note`)
- Say "save this as a note in Obsidian" (saves Elisa's previous answer), "save note in Obsidian: <text>", optionally "titled: <title>".
- **No confirmation step** (owner decision, 2026-11-09) — so the guards are hard: superadmin only; off unless `LEXFLOW_AGENT_NOTES=1`; needs `LEXFLOW_VAULT_DIR`; writes ONLY into `_Inbox/Elisa/` (`LEXFLOW_AGENT_NOTES_REL` to change the folder, never outside the vault, no dot-folders); creates a new file each time and never overwrites; strips any frontmatter/`## Links` in the text and adds its own (`tags, project, home, source: elisa, created`, `## Links` with [[LexFlow]]); body max 20000 chars (longer text is refused, never silently cut). `memory-curator` later moves the note from the inbox to its `home:` folder (vault rule).
- Obsidian only. Nothing is sent to Hindsight by Elisa (the vault→Hindsight sync is a separate, existing process).
- Revoke: unset `LEXFLOW_AGENT_NOTES`.

## Where drafts and templates live
- **Templates**: code, not database. `crm/agent/drafts.py` (EN/IT texts per kind), `crm/agent/profiles.py` (profile data), prompts in `crm/agent/llm.py`. Matter checklists are separate: `crm/services/checklist_templates.py`.
- **Drafts**: NOT stored as documents. A draft is generated on request and returned in the chat reply; its text is kept in the chat run record (`agent_runs.final_text`, audit rows in `agent_audit`, model `crm/models/agent_audit.py`). To keep one, the lawyer saves it as an attachment on the matter (`/api/attachments/`, `.txt/.doc/.docx/.pdf`) — attachments are the only durable store for drafts. The only thing Elisa writes to the Obsidian vault is a note the user explicitly asks for (see Notes to Obsidian).

## Model settings (environment only — change or revoke without code)
| Variable | Purpose |
|---|---|
| `LEXFLOW_AGENT_LLM_URL` / `_KEY` / `_MODEL` / `_FALLBACKS` | OpenAI-compatible endpoint, key, primary and fallback model ids |
| `LEXFLOW_AGENT_LLM_DOCS=1` | master opt-in; unset = offline rules only |
| `LEXFLOW_AGENT_LLM_TIMEOUT` (25 s), `_MAX_CHARS` (12000), `_MIN_TOKENS` (1500) | limits |
| `LEXFLOW_AGENT_LLM_STRATEGY_TOKENS` (8000) | output budget for strategy notes; reasoning models can return an empty answer if too low |
| `LEXFLOW_AGENT_READ_MAX_CHARS` (3000, max 30000) | how much of a document `read_document` returns |
| `LEXFLOW_AGENT_PROFILES_FILE` | optional JSON with extra client profiles |
| `LEXFLOW_AGENT_NOTES` (=1) / `_NOTES_REL` (`_Inbox/Elisa`) | allow `save_note` / target folder inside the vault |

Demo boot (local, port 5057): `~/.hermes/profiles/backend-dev/cache/scratch/elisa_boot_5057.py` — Nous inference API, key read from the Hermes `auth.json` (never stored), refreshed every 5 minutes. Restart only under the `port-5057` lock.

## Known issues
- `tests/test_insights.py` fails on duplicate blueprint "insights" (pre-existing, unrelated).
- The persona comparison across profiles is still being tuned (see the vault note `Elisa-Strategy-Draft-Model-Wiring-*`).

## Links
- Parent: [[LexFlow]]
- Related: [[Elisa-Legal-Assistant-Upgrade-2026-11-07]]
