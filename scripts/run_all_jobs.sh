#!/bin/bash
# ===============================================
# run_all_jobs.sh
# -----------------------------------------------
# Stoxy Daily Pipeline (MVP-Ready)
## ⚠️ NOT FOR PRODUCTION CRON
# Research-only pipeline

# 1. Build features for all 50 stocks
# 2. Train specialized models for all stocks
# 3. Run monthly walkforward evaluation
# 4. Aggregate metrics + winner summary
# 5. Trigger drift-aware retraining
# 6. Cleanup + logs
#
# Safe to run daily via cron: 0 6 * * * 
# ===============================================

set -e  # stop on any error

LOG_DIR="output/logs"
mkdir -p $LOG_DIR

TIMESTAMP=$(date +"%Y%m%dT%H%M%S")
LOG_FILE="$LOG_DIR/run_all_jobs_$TIMESTAMP.log"

echo "===== 🚀 Starting Stoxy Full Pipeline ($TIMESTAMP) =====" | tee -a $LOG_FILE

# Activate venv if needed
# source venv/bin/activate

# ---------------------------
# 1️⃣ Build all features
# ---------------------------
echo "🔧 Building features for all stocks..." | tee -a $LOG_FILE
python3 scripts/build_features_all.py   >> $LOG_FILE 2>&1

# 2) Train all XGBoost models
if [ -f "scripts/train_all.py" ]; then
  echo "[run_all_jobs] Step 2: Training all XGBoost models..."
  python3 scripts/train_all.py
else
  echo "[run_all_jobs] WARNING: scripts/train_all.py not found, skipping."
fi
# ---------------------------
# 3️⃣ Run monthly walkforward evaluation
# ---------------------------
echo "📊 Running monthly walkforward evaluation..." | tee -a $LOG_FILE
MODE=specialized python3 -m scripts.monthly_walkforward_eval >> $LOG_FILE 2>&1

# ---------------------------
# 4️⃣ Aggregate all results
# ---------------------------
echo "📈 Aggregating evaluation results..." | tee -a $LOG_FILE
python3 scripts/aggregate_eval_results.py >> $LOG_FILE 2>&1

# ---------------------------
# 5️⃣ Drift detection & selective retraining
# ---------------------------
echo "🔁 Running drift-aware retraining..." | tee -a $LOG_FILE
python3 scripts/cron_retrain.py >> $LOG_FILE 2>&1

# ---------------------------
# 6️⃣ Cleanup small temp files (safe)
# ---------------------------
echo "🧹 Cleanup..." | tee -a $LOG_FILE
find output/monthly_walkforward/unknown -type f -name "*.csv" -delete 2>/dev/null

echo "===== ✅ Stoxy Full Pipeline Completed ($TIMESTAMP) =====" | tee -a $LOG_FILE
