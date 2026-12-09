#!/bin/bash
# ==========================================
# Stoxy MVP Daily Job (PRODUCTION)
# ==========================================
set -e

PROJECT_ROOT="/path/to/stoxy-model-training"
LOG_DIR="$PROJECT_ROOT/output/logs"
mkdir -p "$LOG_DIR"

TS=$(date +"%Y%m%dT%H%M%S")
LOG="$LOG_DIR/mvp_daily_$TS.log"

cd "$PROJECT_ROOT"

echo "🚀 [MVP] Daily pipeline started at $TS" | tee -a "$LOG"

# 1. Fetch OHLCV (Zerodha)
python3 stocks/data_ingestion/fetch_stocks_ohlcv.py >> "$LOG" 2>&1

# 2. Build technical features
python3 stocks/features/build_stock_features.py >> "$LOG" 2>&1

# 3. Train XGBoost (specialized)
python3 stocks/models/train_xgboost_model.py >> "$LOG" 2>&1

# 4. Backtest last window (sanity)
python3 stocks/backtesting/backtest_stocks.py >> "$LOG" 2>&1

# 5. Precompute Top Picks (cache warm)
python3 scripts/precompute_top_picks.py >> "$LOG" 2>&1

echo "✅ [MVP] Daily pipeline completed" | tee -a "$LOG"
