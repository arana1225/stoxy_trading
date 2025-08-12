#!/usr/bin/env python3
# File: stoxy-model-training/stocks/pipeline_stocks.py


import os
import sys
import pandas as pd
import datetime

# Always load .env from the project root, regardless of working directory
from dotenv import load_dotenv, find_dotenv
# DOTENV_PATH = find_dotenv()
# print("Loading .env from:", DOTENV_PATH)
# load_dotenv(DOTENV_PATH)
# print("ZERODHA_API_KEY =", os.getenv("ZERODHA_API_KEY"))
# print("ZERODHA_ACCESS_TOKEN =", os.getenv("ZERODHA_ACCESS_TOKEN"))

from core.config        import load_stocks_config
from core.logging_utils import setup_logging
from core.check_env     import check_api_keys

from stocks.data_ingestion.fetch_stocks_ohlcv import batch_fetch_ohlcv
from stocks.data_ingestion.collect_macro       import batch_fetch_macro
from stocks.data_ingestion.collect_news        import batch_collect_news
from stocks.data_ingestion.collect_sentiment   import batch_collect_sentiment
from stocks.data_ingestion.fetch_corporate_actions import batch_fetch_corp_actions
from stocks.data_ingestion.fetch_fundamentals  import batch_fetch_fundamentals
from stocks.data_ingestion.fetch_insider_transactions import batch_fetch_insider_transactions
from stocks.features.calculate_indicators      import calculate_indicators
from stocks.features.build_macro_features      import build_macro_features
from stocks.features.build_stock_features      import build_stock_features
from stocks.features.build_sentiment_features  import merge_sentiment_with_features
from stocks.features.build_fundamental_features import build_fundamental_features
from stocks.features.build_corp_actions_features import build_corp_actions_features
from stocks.features.build_insider_features    import build_insider_features
from stocks.models.train_xgboost_model         import batch_train_xgb
from stocks.models.train_lstm_model            import batch_train_lstm
from stocks.models.train_transformer_model     import train_transformer_model

from stocks.backtesting.backtest_stocks        import batch_backtest
from feature_store.feast_client                import fetch_stock_features

# MLflow autolog (XGB & Keras)
from core.setup_mlflow import init_mlflow
init_mlflow()

def ensure_dirs(base_dir: str):
    """Create all required subdirectories under base_dir."""
    for sub in [
        "ohlcv_raw", "macro", "sentiment", "news",
        "features", "models", "backtests", "logs"
    ]:
        os.makedirs(os.path.join(base_dir, sub), exist_ok=True)

def assert_nonempty(path, kind, logger):
    """Utility to check that a directory contains at least one file of the right kind."""
    files = [f for f in os.listdir(path) if f.endswith(kind)]
    if not files:
        logger.error(f"❌ No {kind} files found in {path}. Aborting pipeline.")
        sys.exit(2)
    logger.info(f"✅ Found {len(files)} {kind} files in {path}.")

def main():
    cfg = load_stocks_config()
    base_dir = cfg["output_dir"]
    logger = setup_logging("stocks.pipeline")
    logger.info("===== Starting Stocks Pipeline =====")
    
    # 1. Robust API checks (fetches sample data as well)
    # if not check_api_keys(logger=logger):
    #     logger.error("❌ One or more required API keys are missing or invalid. Exiting pipeline.")
    #     sys.exit(1)

    # 2. Ensure directory structure
    ensure_dirs(base_dir)

    # 3. Dates from config (used for macro/news, etc.)
    date_cfg = cfg.get("date_range", {})
    start_date = pd.to_datetime(date_cfg.get("from", "2021-01-01"))
    end_date = pd.to_datetime(date_cfg.get("to", datetime.datetime.now().strftime('%Y-%m-%d')))

    # # 4. Data Ingestion -- Worked
    # logger.info("Step 1: Fetching OHLCV data from zerodha")
    # batch_fetch_ohlcv()
    # assert_nonempty(os.path.join(base_dir, "ohlcv_raw"), ".parquet", logger)
    
    #Worked
    # logger.info("Step 1b: Fetching macroeconomic data")
    # batch_fetch_macro(start_date, end_date)
    # assert_nonempty(os.path.join(base_dir, "macro"), ".parquet", logger)

    # ---- NEWS FETCH STEP (DYNAMIC RANGE) ---- Not Worked
    # news_cfg = cfg.get("nws", {})
    # news_from_date = news_cfg.get("from") or date_cfg.get("from", "2021-01-01")
    # news_to_date   = news_cfg.get("to") or date_cfg.get("to", datetime.datetime.now().strftime('%Y-%m-%d'))
    # logger.info(f"Step 1c: Fetching news (from {news_from_date} to {news_to_date})")
    # batch_collect_news(news_from_date, news_to_date)
    # assert_nonempty(os.path.join(base_dir, "news"), ".csv", logger)

    # logger.info("Step 1d: Fetching sentiment data")
    # batch_collect_sentiment()
    # assert_nonempty(os.path.join(base_dir, "sentiment"), ".parquet", logger)
    
    # logger.info("Step 1e: Fetching Fundamental Metrics")
    # batch_fetch_fundamentals()

    # logger.info("Step 1f: Fetching Corporate Actions")
    # batch_fetch_corp_actions()

    # logger.info("Step 1g: Fetching Insider Transactions")
    # batch_fetch_insider_transactions()


    # 5. Feature Engineering  --Worked
    # logger.info("Step 2: Calculating technical indicators")
    # calculate_indicators()

    # logger.info("Step 2b: Building macro features")
    # build_macro_features()
    
    #Worked 
    # logger.info("Step 2c: Building stock features")
    # build_stock_features()
    # assert_nonempty(os.path.join(base_dir, "features"), ".parquet", logger)


    # Not Worked as not sentiment data
    # logger.info("Step 2d: Merging sentiment into stock features")
    # merge_sentiment_with_features(
    #     os.path.join(base_dir, "sentiment"),
    #     os.path.join(base_dir, "features"),
    #     os.path.join(base_dir, "features"),
    # )
    
    #WORKED
    # logger.info("Step 2e: Building Fundamental Features")
    # build_fundamental_features()
    
    #NOT WORKED
    # logger.info("Step 2f: Building Corporate Actions Features")
    # build_corp_actions_features()

    # logger.info("Step 2g: Building Insider Transaction Features")
    # build_insider_features()


    # 6. Model Training -- Worked
    logger.info("Step 3a: Training XGBoost models")
    batch_train_xgb()
    #Worked
    # logger.info("Step 3b: Training LSTM models")
    # batch_train_lstm()
    
    #Worked
    # logger.info("Step 3c: Training Transformer models")
    # for symbol in cfg["underlyings"]:
    #     try:
    #         train_transformer_model(symbol)
    #     except Exception as e:
    #         logger.error(f"Transformer training failed for {symbol}: {e}")

    # 7. Backtesting
    logger.info("Step 4: Backtesting models")
    batch_backtest()

    logger.info("===== Stocks Pipeline Complete =====")

    # 8. SMOKE-TEST: fetch a sample of online features via Feast
    try:
        demo_ticker = cfg["underlyings"][0]
        online_df = fetch_stock_features(demo_ticker)
        logger.info(
            f"🔥 Online features for {demo_ticker}: "
            f"{online_df.to_dict(orient='records')}"
        )
    except Exception as e:
        logger.error(f"Failed to fetch online features demo: {e}")

if __name__ == "__main__":
    main()
