#!/usr/bin/env python3
# File: stoxy-model-training/intraday/pipeline_intraday.py
# MLflow autolog (XGB & Keras)
from core.setup_mlflow import init_mlflow
init_mlflow()
import os
from dotenv import load_dotenv
from core.logging_utils import setup_logging
from core.config        import load_intraday_config

# stage entry-points
from intraday.data_ingestion.fetch_intraday import batch_fetch_intraday
from intraday.features.build_intraday_features import batch_build_intraday_features
from intraday.features.prepare_intraday_multiwindow_features import batch_prepare_multiwindow_features
from intraday.features.build_sentiment_features import merge_sentiment_with_features
from intraday.models.train_intraday_xgboost_model import batch_train_intraday_xgb
from intraday.models.train_intraday_lstm_model    import batch_train_intraday_lstm
from intraday.backtesting.backtest_intraday_strategy  import batch_backtest_intraday

# Feast fetcher for intraday
from feature_store.feast_client import fetch_intraday_features

logger = setup_logging("intraday.pipeline")


def ensure_dirs(cfg: dict):
    """
    Create the subdirectories under output_dir:
      raw/, features/, multiwindow_features/, models/xgboost/,
      models/lstm/, backtests/, sentiment/
    """
    base = cfg["output_dir"]
    for sub in (
        "raw",
        "features",
        "multiwindow_features",
        "sentiment",
        "models/xgboost",
        "models/lstm",
        "backtests",
    ):
        os.makedirs(os.path.join(base, sub), exist_ok=True)


def main():
    # Load .env (API keys, tokens)
    load_dotenv()

    # 1. Load config
    cfg = load_intraday_config()
    logger.info("Loaded intraday config")

    # 2. Prepare directory structure
    ensure_dirs(cfg)
    logger.info(f"Ensured directories under '{cfg['output_dir']}'")

    # 3. Fetch raw intraday data
    logger.info("Starting raw intraday data fetch...")
    batch_fetch_intraday()
    logger.info("Completed raw data fetch")

    # 4. Build single-window features
    logger.info("Building intraday features...")
    batch_build_intraday_features()
    logger.info("Completed feature build")

    # 5. Optionally build multi-window features
    if cfg.get("multi_window", False):
        logger.info("Building multi-window intraday features...")
        batch_prepare_multiwindow_features()
        logger.info("Completed multi-window features")

    # 6. Merge sentiment into intraday features
    logger.info("Merging sentiment embeddings into intraday features...")
    merge_sentiment_with_features(
        os.path.join(cfg['output_dir'], 'sentiment'),
        os.path.join(cfg['output_dir'], 'features'),
        os.path.join(cfg['output_dir'], 'features')
    )
    logger.info("Completed sentiment merge")

    # 7. Train models
    logger.info("Training XGBoost intraday models...")
    batch_train_intraday_xgb()
    logger.info("Training LSTM intraday models...")
    batch_train_intraday_lstm()

    # 8. Backtest
    logger.info("Running intraday backtests...")
    batch_backtest_intraday()
    logger.info("Intraday pipeline complete")

    # 9. 🔥 SMOKE-TEST: fetch online intraday features via Feast
    try:
        demo = cfg.get('underlyings', [None])[0]
        if demo:
            df_online = fetch_intraday_features(demo)
            logger.info(
                f"🔥 Intraday online features for {demo}: {df_online.head().to_dict(orient='records')}"
            )
    except Exception as e:
        logger.error(f"Intraday smoke-test failed: {e}")


if __name__ == "__main__":
    main()
