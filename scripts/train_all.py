#!/usr/bin/env python3
"""
MVP Model Training Script (Production-Ready)
--------------------------------------------
• Trains specialized XGBoost models per symbol & horizon
• Saves models to disk
• Registers models for predict_xgboost()
"""

import os
import traceback
import joblib

from core.config import load_stocks_config
from core.logging_utils import setup_logging

from stocks.models.train_xgboost_model import train_specialized_xgb
from services.learning.model_registry import register_model
from scripts.monthly_walkforward_eval import _prep_targets, _load_df

logger = setup_logging("stoxy.train_all")


def main():
    logger.info("===== 🚀 MVP MODEL TRAINING STARTED =====")

    cfg = load_stocks_config()
    symbols = cfg["underlyings"]

    for symbol in symbols:
        try:
            logger.info(f"⚙️ Training specialized XGBoost models for {symbol}")

            train_specialized_xgb(
                symbol=symbol,
                cfg=cfg,
            )

            logger.info(f"✅ Training complete for {symbol}")

        except Exception as e:
            logger.error(f"❌ Failed training for {symbol}: {e}")
            traceback.print_exc()

    logger.info("===== ✅ MVP MODEL TRAINING COMPLETE =====")


if __name__ == "__main__":
    main()
