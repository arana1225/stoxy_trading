#!/usr/bin/env python3
"""
Build features for all configured stocks.
-----------------------------------------
This is a modular slice of the full pipeline, focusing only on feature generation.

Usage:
    python3 scripts/build_features_all.py
"""

import os
import sys
import traceback
from core.config import load_stocks_config
from core.logging_utils import setup_logging
from stocks.features.build_stock_features import build_stock_features
from stocks.features.build_macro_features import build_macro_features
from stocks.features.build_fundamental_features import build_fundamental_features
from stocks.features.build_corp_actions_features import build_corp_actions_features
from stocks.features.build_insider_features import build_insider_features
from stocks.features.build_news_sentiment_features import build_news_sentiment_features

logger = setup_logging("stoxy.build_features")


def main():
    logger.info("===== [Step 1] Starting Feature Build Pipeline =====")
    cfg = load_stocks_config()
    base_dir = cfg["output_dir"]

    os.makedirs(os.path.join(base_dir, "features"), exist_ok=True)

    # Base technical features are rebuilt from OHLCV first.
    try:
        build_stock_features()
        logger.info("✅ Base stock features built successfully.")
    except Exception as e:
        logger.error(f"❌ Failed to build base stock features: {e}")
        traceback.print_exc()
        raise

    # Optional enrichment merges use the latest stored ingestion outputs.
    try:
        build_macro_features()
        logger.info("✅ Macro features built successfully.")
    except Exception as e:
        logger.warning(f"⚠️ Skipped macro features: {e}")

    try:
        build_fundamental_features()
        logger.info("✅ Fundamental features built successfully.")
    except Exception as e:
        logger.warning(f"⚠️ Skipped fundamental features: {e}")

    try:
        build_corp_actions_features()
        logger.info("✅ Corporate actions features built successfully.")
    except Exception as e:
        logger.warning(f"⚠️ Skipped corporate actions features: {e}")

    try:
        build_insider_features()
        logger.info("✅ Insider features built successfully.")
    except Exception as e:
        logger.warning(f"⚠️ Skipped insider features: {e}")

    try:
        build_news_sentiment_features()
        logger.info("✅ News sentiment features built successfully.")
    except Exception as e:
        logger.warning(f"⚠️ Skipped news sentiment features: {e}")

    logger.info(
        "===== [Step 1 Complete] Feature build and enrichment merge done =====")


if __name__ == "__main__":
    main()
