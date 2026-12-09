# #!/usr/bin/env python3
# # File: stoxy-model-training/stocks/pipeline_stocks.py


# from core.setup_mlflow import init_mlflow
# from feature_store.feast_client import fetch_stock_features
# from stocks.backtesting.backtest_stocks import batch_backtest
# from stocks.models.train_xgboost_model import batch_train_xgb
# from stocks.features.build_fno_features import build_fno_features
# from stocks.features.build_insider_features import build_insider_features
# from stocks.features.build_news_sentiment_features import build_news_sentiment_features
# from stocks.features.build_corp_actions_features import build_corp_actions_features
# from stocks.features.build_fundamental_features import build_fundamental_features
# from stocks.features.build_stock_features import build_stock_features
# from stocks.data_ingestion.fetch_news_sentiment import batch_fetch_news_sentiment
# from stocks.data_ingestion.fetch_reddit_sentiment import batch_fetch_reddit_sentiment
# from stocks.data_ingestion.fetch_insider_transactions import batch_fetch_insider_transactions
# from stocks.data_ingestion.fetch_fundamentals import batch_fetch_fundamentals
# from stocks.data_ingestion.fetch_corporate_actions import batch_fetch_corp_actions
# from stocks.data_ingestion.fetch_stocks_ohlcv import batch_fetch_ohlcv
# from stocks.data_validation.validate_eod_prices import validate_eod_prices
# from core.logging_utils import setup_logging
# from core.config import load_stocks_config
# from dotenv import load_dotenv, find_dotenv
# import os
# import sys
# import pandas as pd
# import datetime
# from pathlib import Path

# PROJECT_ROOT = Path(__file__).resolve().parents[1]
# if str(PROJECT_ROOT) not in sys.path:
#     sys.path.insert(0, str(PROJECT_ROOT))

# # Always load .env from the project root, regardless of working directory
# # DOTENV_PATH = find_dotenv()
# # print("Loading .env from:", DOTENV_PATH)
# # load_dotenv(DOTENV_PATH)
# # print("ZERODHA_API_KEY =", os.getenv("ZERODHA_API_KEY"))
# # print("ZERODHA_ACCESS_TOKEN =", os.getenv("ZERODHA_ACCESS_TOKEN"))


# # MLflow autolog (XGB & Keras)
# init_mlflow()


# def ensure_dirs(base_dir: str):
#     """Create all required subdirectories under base_dir."""
#     for sub in [
#         "ohlcv_raw", "fundamentals", "corporate_actions/dividends",
#         "corporate_actions/splits", "insider_transactions", "news_sentiment",
#         "social_sentiment/reddit", "fno", "features", "models", "backtests", "logs", "validation"
#     ]:
#         os.makedirs(os.path.join(base_dir, sub), exist_ok=True)


# def assert_nonempty(path, kind, logger):
#     """Utility to check that a directory contains at least one file of the right kind."""
#     files = [f for f in os.listdir(path) if f.endswith(kind)]
#     if not files:
#         logger.error(f"❌ No {kind} files found in {path}. Aborting pipeline.")
#         sys.exit(2)
#     logger.info(f"✅ Found {len(files)} {kind} files in {path}.")


# def main():
#     cfg = load_stocks_config()
#     base_dir = cfg["output_dir"]
#     logger = setup_logging("stocks.pipeline")
#     logger.info("===== Starting Stocks Pipeline =====")

#     # 1. Ensure directory structure
#     ensure_dirs(base_dir)

#     # 2. Dates from config
#     date_cfg = cfg.get("date_range", {})
#     _ = pd.to_datetime(date_cfg.get("from", "2021-01-01"))
#     _ = pd.to_datetime(date_cfg.get(
#         "to", datetime.datetime.now().strftime('%Y-%m-%d')))

#     logger.info("Step 1: Fetching OHLCV data from Zerodha")
#     batch_fetch_ohlcv()
#     assert_nonempty(os.path.join(base_dir, "ohlcv_raw"), ".parquet", logger)
#     validate_eod_prices()

#     logger.info("Step 2: Building base stock features")
#     build_stock_features()
#     assert_nonempty(os.path.join(base_dir, "features"), ".parquet", logger)

#     logger.info("Step 3: Fetching hybrid fallback fundamentals")
#     batch_fetch_fundamentals()
#     logger.info("Step 4: Fetching hybrid fallback corporate actions")
#     batch_fetch_corp_actions()
#     logger.info("Step 5: Fetching hybrid fallback insider transactions")
#     batch_fetch_insider_transactions()

#     logger.info("Step 6: Fetching stock news sentiment")
#     batch_fetch_news_sentiment()

#     logger.info("Step 6.1: Fetching Reddit sentiment scaffold if enabled")
#     batch_fetch_reddit_sentiment()

#     logger.info("Step 7: Building fundamental features")
#     build_fundamental_features()

#     logger.info("Step 8: Building corporate actions features")
#     build_corp_actions_features()

#     logger.info("Step 9: Building insider transaction features")
#     build_insider_features()

#     logger.info("Step 10: Building news sentiment features")
#     build_news_sentiment_features()

#     logger.info("Step 11: Building FnO-derived stock features")
#     build_fno_features()

#     logger.info("Step 12: Training XGBoost models")
#     batch_train_xgb()

#     logger.info("Step 13: Backtesting models")
#     batch_backtest()

#     logger.info("===== Stocks Pipeline Complete =====")

#     # 8. SMOKE-TEST: fetch a sample of online features via Feast
#     try:
#         demo_ticker = cfg["underlyings"][0]
#         online_df = fetch_stock_features(demo_ticker)
#         logger.info(
#             f"🔥 Online features for {demo_ticker}: "
#             f"{online_df.to_dict(orient='records')}"
#         )
#     except Exception as e:
#         logger.error(f"Failed to fetch online features demo: {e}")


# if __name__ == "__main__":
#     main()
