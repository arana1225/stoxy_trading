#!/usr/bin/env python3
"""
Nightly Scheduler for Stoxy MVP
--------------------------------
Runs the daily training and evaluation pipeline end-to-end:
    1. Build features
    2. Train models (specialized)
    3. Evaluate outcomes (realized correctness)
    4. Run adaptive retraining (if drift)
    5. Summarize status

Can be safely triggered from a cron job every evening after market close.
Example cron (runs 9PM daily):
0 21 * * 1-5 cd /path/to/stoxy-model-training && /usr/bin/python3 scripts/scheduler.py >> output/logs/scheduler.log 2>&1
"""

import os
import sys
import datetime as dt
import subprocess
import traceback

# Core learning services
from services.learning.outcome_evaluator import evaluate_due_predictions
from services.learning.adaptive_retrain import retrain_if_drift

# Logging setup
from core.logging_utils import setup_logging
logger = setup_logging("stoxy.scheduler")

# === CONFIGURATION ===
# You can change these in your .env
MODE = os.getenv("MODE", "specialized")
SYMBOLS_FILE = os.getenv("SYMBOLS_FILE", "stocks/config/stocks_config.yaml")
PYTHON = sys.executable or "python3"

STEPS = {
    "BUILD_FEATURES": True,
    "TRAIN_MODELS": True,
    "EVALUATE_OUTCOMES": True,
    "ADAPTIVE_RETRAIN": True,
}

# Helper


def run_step(cmd: list, label: str):
    """Run a subprocess step and capture logs."""
    try:
        logger.info(f"🚀 [{label}] Starting → {' '.join(cmd)}")
        subprocess.run(cmd, check=True)
        logger.info(f"✅ [{label}] Completed successfully.")
    except subprocess.CalledProcessError as e:
        logger.error(f"❌ [{label}] Failed with error: {e}")
        traceback.print_exc()
        return False
    return True


def main():
    logger.info("==============================================")
    logger.info("🕘 Stoxy Nightly Scheduler started at %s", dt.datetime.now())
    logger.info("==============================================")

    # 1️⃣ Build Features
    if STEPS["BUILD_FEATURES"]:
        run_step([PYTHON, "scripts/build_features_all.py"], "Build Features")

    # 2️⃣ Train Models (Specialized only)
    if STEPS["TRAIN_MODELS"]:
        env = os.environ.copy()
        env["MODE"] = MODE
        run_step([PYTHON, "scripts/train_all.py"], "Train Specialized Models")

    # 3️⃣ Evaluate Outcomes (fill correctness for matured predictions)
    evaluated_summary = {}
    if STEPS["EVALUATE_OUTCOMES"]:
        try:
            logger.info("📊 Evaluating matured predictions...")
            evaluated_summary = evaluate_due_predictions()
            logger.info(f"✅ Evaluation summary: {evaluated_summary}")
        except Exception as e:
            logger.error(f"❌ Outcome evaluation failed: {e}")
            traceback.print_exc()

    # 4️⃣ Adaptive Retraining (only if needed)
    if STEPS["ADAPTIVE_RETRAIN"]:
        try:
            logger.info("🔄 Checking model drift & retraining if necessary...")
            retrain_result = retrain_if_drift(window_days=30)
            logger.info(f"✅ Adaptive retrain result: {retrain_result}")
        except Exception as e:
            logger.error(f"❌ Adaptive retrain failed: {e}")
            traceback.print_exc()

    # ✅ Final Summary
    logger.info("==============================================")
    logger.info("🏁 Stoxy Scheduler Run Summary:")
    logger.info(" - Features built: %s",
                "YES" if STEPS["BUILD_FEATURES"] else "NO")
    logger.info(" - Models trained: %s",
                "YES" if STEPS["TRAIN_MODELS"] else "NO")
    logger.info(" - Outcomes evaluated: %s", evaluated_summary)
    logger.info(" - Retrain check: %s",
                "DONE" if STEPS["ADAPTIVE_RETRAIN"] else "SKIPPED")
    logger.info("==============================================")

    logger.info("✨ Scheduler complete. Next run at next market close.")


if __name__ == "__main__":
    main()
