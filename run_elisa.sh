#!/usr/bin/env bash
# Elisa working server (dev only) — feat/elisa-tuesday worktree.
# Port 5059, its own DB, its own vault: cannot disturb the Tuesday demo on :5057.
set -euo pipefail
cd "$(dirname "$0")"

SCRATCH="$HOME/.hermes/profiles/smoothy_op_dir/cache/scratch"
export DATABASE_URL="sqlite:///$SCRATCH/elisa_demo.db"
export LEXFLOW_VAULT_DIR="$SCRATCH/elisa_vault"
export SECRET_KEY="local-elisa-secret-key-for-dev-only-32b"
export JWT_SECRET_KEY="local-elisa-jwt-secret-key-for-dev-only-32"
export AGENT_ENABLED=1
export LEXFLOW_AGENT_LLM_ROUTING="${LEXFLOW_AGENT_LLM_ROUTING:-0}"

PY="$HOME/projects/lexflow/lexflow-crm-wt-hmerge/local_venv/bin/python"
exec "$PY" "$SCRATCH/elisa_boot_5059.py"
