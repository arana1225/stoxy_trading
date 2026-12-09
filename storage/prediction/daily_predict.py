#!/usr/bin/env python3

import json

from storage.db import execute
from datetime import timedelta
import logging
from stocks.models.predict_xgboost import predict_xgboost_core
from core.config import load_stocks_config
from core.trading_calendar import add_trading_days, get_next_trading_day
logger = logging.getLogger("daily_predict")

MAX_SYMBOLS = 50   # MVP cap


def store_predictions(result):

    symbol = result["symbol"]
    prediction_date = result["prediction_date"]
    if hasattr(prediction_date, 'date'):
        prediction_date = prediction_date.date()
    base_price = result["base_price"]
    regime = result["regime"]
    feature_snapshot = json.dumps(result["feature_snapshot"])

    for h, data in result["horizons"].items():

        # Ensure prediction_date is trading day
        prediction_date = get_next_trading_day(prediction_date)

        # Correct target_date
        target_date = add_trading_days(prediction_date, h)
        print(
            f"[TARGET] {symbol} t+{h} | "
            f"pred={prediction_date} → target={target_date}"
        )
        execute("""
            INSERT INTO prediction_snapshot (
                symbol,
                prediction_date,
                target_date,
                horizon_days,
                base_price,
                expected_price,
                predicted_return_pct,
                predicted_direction,
                confidence_pct,
                prob_up,
                model_name,
                model_version,
                feature_snapshot,
                volatility,
                zscore,
                momentum,
                regime
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            symbol,
            prediction_date,
            target_date,
            h,
            base_price,
            data["expected_price"],
            data["return_pct"],
            data["direction"],
            data["confidence"],
            data["prob_up"],
            "xgb",
            str(data["model_version"]),
            feature_snapshot,
            result["feature_snapshot"].get("volatility"),
            result["feature_snapshot"].get("zscore"),
            result["feature_snapshot"].get("momentum"),
            regime
        ))


def run_daily_predictions(price_mode: str = "EOD"):
    """
    Run daily predictions for configured symbols.
    Intended to be called from daily pipeline / cron.
    """
    cfg = load_stocks_config()
    symbols = cfg.get("underlyings", [])[:MAX_SYMBOLS]

    if not symbols:
        logger.warning("[DAILY_PREDICT] No symbols found in config")
        return

    logger.info(
        f"[DAILY_PREDICT] Running predictions for {len(symbols)} symbols "
        f"(price_mode={price_mode})"
    )

    for symbol in symbols:
        try:
            result = predict_xgboost_core(symbol)

            if result and result.get("horizons"):
                store_predictions(result)
            logger.info(f"[DAILY_PREDICT] {symbol} OK")
        except Exception as e:
            logger.error(
                f"[DAILY_PREDICT] {symbol} FAILED: {e}", exc_info=True)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] %(levelname)s %(name)s: %(message)s",
    )
    run_daily_predictions(price_mode="EOD")
