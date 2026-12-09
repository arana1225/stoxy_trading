#!/usr/bin/env python3

from core.config import load_stocks_config
from core.logging_utils import setup_logging
from pipelines.training_stocks_pipeline import pre_train_sanity_check
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def main():
    logger = setup_logging("stocks.pretrain_sanity_check")
    cfg = load_stocks_config()

    logger.info("Running pre-training sanity checks")
    report = pre_train_sanity_check(cfg, logger)

    logger.info("Pre-training sanity checks completed successfully")
    logger.info("Source readiness domains: %s",
                ", ".join(report["source_report"]["domains"].keys()))

    return 0


if __name__ == "__main__":
    sys.exit(main())
