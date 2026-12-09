#!/usr/bin/env python3
"""
cron_retrain.py
----------------
Daily scheduled job:
  ✓ Detects drift
  ✓ Retrains only drifted models
  ✓ Runs backtests + threshold verification
  ✓ Updates model_registry.json
  ✓ Saves daily retraining report

This script is PRODUCTION SAFE.
"""

import json
import datetime as dt
import os

from services.learning.adaptive_retrain import retrain_if_drift
from core.logging_utils import setup_logging

logger = setup_logging("cron.retrain")

REPORT_DIR = "output/retrain_reports"
os.makedirs(REPORT_DIR, exist_ok=True)


def save_report(report):
    """Save a timestamped JSON report for inspection."""
    ts = dt.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    path = os.path.join(REPORT_DIR, f"retrain_{ts}.json")
    with open(path, "w") as f:
        json.dump(report, f, indent=2)
    return path


def main():
    logger.info("===== 🚀 Stoxy Retrain Cron Started =====")

    # Run drift detector & retraining cycle
    report = retrain_if_drift(window_days=30, dry_run=False)

    # Save report
    report_path = save_report(report)
    logger.info(f"📄 Saved retrain report → {report_path}")

    logger.info("===== ✅ Stoxy Retrain Cron Completed =====")


if __name__ == "__main__":
    main()
