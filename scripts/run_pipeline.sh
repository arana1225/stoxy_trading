#!/usr/bin/env bash
#
# Stoxy pipeline cron wrapper.
# cd to the repo, load .env, run a pipeline module with the project venv.
#
# Usage:
#   scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase fetch --chunk 2/5
#   scripts/run_pipeline.sh -m pipelines.daily_eod_pipeline --phase build
#   scripts/run_pipeline.sh -m pipelines.signal_ingestion_pipeline
#   scripts/run_pipeline.sh -m pipelines.daily_ingestion_pipeline --chunk 1/5
#
# Exits non-zero if the pipeline fails (so cron/alerting can detect it).
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

# Load .env (KEY=VALUE lines) so cron's bare environment has API keys / secrets.
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

PY="venv311/bin/python"
if [ ! -x "$PY" ]; then
  echo "[run_pipeline] venv python not found at $PY" >&2
  exit 1
fi

exec "$PY" "$@"
