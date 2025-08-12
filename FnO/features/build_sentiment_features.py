import os
import pandas as pd
from core.config import get_data_path
from core.logging_utils import setup_logging

logger = setup_logging(__name__)

def merge_sentiment_with_features(
    sentiment_dir: str,
    features_dir: str,
    output_dir: str
):
    # Find all tickers by looking for *_sentiment.csv files
    tickers = [
        f.replace('_sentiment.csv', '')
        for f in os.listdir(sentiment_dir)
        if f.endswith('_sentiment.csv')
    ]

    for ticker in tickers:
        sentiment_path = os.path.join(sentiment_dir, f"{ticker}_sentiment.csv")
        features_path = os.path.join(features_dir, f"{ticker}_features.parquet")
        output_path = os.path.join(output_dir, f"{ticker}_with_sentiment.parquet")

        if not (os.path.exists(sentiment_path) and os.path.exists(features_path)):
            logger.warning(f"Files missing for {ticker}, skipping.")
            continue

        # Load sentiment and features
        sentiment_df = pd.read_csv(sentiment_path)
        features_df = pd.read_parquet(features_path)

        # Average embeddings (columns starting with emb_)
        emb_cols = [c for c in sentiment_df.columns if c.startswith('emb_')]
        if not emb_cols:
            logger.warning(f"No embedding columns for {ticker}, skipping.")
            continue

        avg_emb = sentiment_df[emb_cols].mean(axis=0)
        # Add each emb_i column to all rows in features_df
        for c in emb_cols:
            features_df[c] = avg_emb[c]

        features_df.to_parquet(output_path, index=False)
        logger.info(f"{ticker}: merged sentiment into features. Saved to {output_path}")

if __name__ == "__main__":
    # These should be configured per env
    BASE_DATA_PATH = get_data_path()  # e.g. 'stocks/data' or 'fno/data'
    SENTIMENT_DIR = os.path.join(BASE_DATA_PATH, "sentiment")
    FEATURES_DIR = os.path.join(BASE_DATA_PATH, "features")
    OUTPUT_DIR = FEATURES_DIR
    merge_sentiment_with_features(SENTIMENT_DIR, FEATURES_DIR, OUTPUT_DIR)
