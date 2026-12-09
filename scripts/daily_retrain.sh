#!/usr/bin/env bash
set -euo pipefail

PYTHON_BIN="${PYTHON_BIN:-python3}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="$REPO_ROOT:$PYTHONPATH"

LOG_DIR="${REPO_ROOT}/stocks/outputs/logs"
TS="$(date '+%Y%m%d_%H%M%S')"
mkdir -p "$LOG_DIR"

echo "[stoxy] Daily retrain start @ $(date)"

# OPTIONAL: Enable when your fetchers are wired:
# ${PYTHON_BIN} -m stocks.data.fetch_ohlcv         | tee -a "${LOG_DIR}/daily_${TS}.log"
# ${PYTHON_BIN} -m stocks.features.build_features  | tee -a "${LOG_DIR}/daily_${TS}.log"

echo "[stoxy] Training XGBoost…"
${PYTHON_BIN} -m stocks.models.train_xgb_model     | tee -a "${LOG_DIR}/daily_${TS}.log"

echo "[stoxy] Training LSTM…"
${PYTHON_BIN} -m stocks.models.train_lstm_model    | tee -a "${LOG_DIR}/daily_${TS}.log"

echo "[stoxy] Training Transformer…"
${PYTHON_BIN} -m stocks.models.train_transformer   | tee -a "${LOG_DIR}/daily_${TS}.log"

echo "[stoxy] Backtesting…"
${PYTHON_BIN} -m stocks.backtesting.backtest_stocks | tee -a "${LOG_DIR}/daily_${TS}.log"

echo "[stoxy] Daily retrain done @ $(date)"
