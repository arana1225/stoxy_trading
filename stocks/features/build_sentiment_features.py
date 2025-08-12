#!/usr/bin/env python3
# File: stocks/features/build_sentiment_features.py

import os
import pandas as pd
import numpy as np

from core.config        import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.build_sentiment")

def _load_sentiment_file(sentiment_dir, ticker):
    """
    Tries to load sentiment embeddings for a ticker (parquet preferred).
    Returns DataFrame or None if not found.
    """
    # Prefer Parquet for performance/robustness
    sent_path_parquet = os.path.join(sentiment_dir, f"{ticker}_sentiment.parquet")
    sent_path_csv     = os.path.join(sentiment_dir, f"{ticker}_sentiment.csv")

    if os.path.exists(sent_path_parquet):
        return pd.read_parquet(sent_path_parquet)
    elif os.path.exists(sent_path_csv):
        return pd.read_csv(sent_path_csv)
    else:
        logger.warning(f"Sentiment file missing for {ticker}: "
                       f"{sent_path_parquet} / {sent_path_csv}")
        return None

def merge_sentiment_with_features(
    sentiment_dir: str,
    features_dir: str,
    output_dir: str = None
):
    """
    For each ticker in config, average its sentiment embeddings and merge
    into the existing features DataFrame, writing out *_with_sentiment.parquet.

    Args:
      sentiment_dir: Directory containing {ticker}_sentiment.parquet or .csv files
      features_dir:  Directory containing {ticker}_features.parquet files
      output_dir:    Directory to write merged outputs; defaults to features_dir
    """
    cfg = load_stocks_config()
    tickers = cfg.get('underlyings', [])
    out_dir = output_dir or features_dir
    os.makedirs(out_dir, exist_ok=True)

    for ticker in tickers:
        # Load sentiment embedding file
        sent_df = _load_sentiment_file(sentiment_dir, ticker)
        if sent_df is None:
            continue

        # Find embedding columns (usually emb_0, emb_1, ...)
        emb_cols = [c for c in sent_df.columns if c.startswith('emb_')]
        if not emb_cols:
            logger.warning(f"No embedding columns found for {ticker}, skipping.")
            continue

        # Compute average embedding vector (across all news for this ticker)
        emb_values = sent_df[emb_cols].values
        avg_emb = np.nanmean(emb_values, axis=0)

        # Load base features table
        feat_path = os.path.join(features_dir,  f"{ticker}_features.parquet")
        if not os.path.exists(feat_path):
            logger.warning(f"Features file missing for {ticker}, skipping: {feat_path}")
            continue
        feats_df = pd.read_parquet(feat_path)

        # Add each emb_i column to all rows in features_df
        for idx, col in enumerate(emb_cols):
            feats_df[col] = avg_emb[idx]

        # Save merged features to output directory
        out_path = os.path.join(out_dir, f"{ticker}_with_sentiment.parquet")
        feats_df.to_parquet(out_path, index=False)
        logger.info(f"Merged features with sentiment for {ticker} → {out_path}")

if __name__ == "__main__":
    # CLI entrypoint: defaults to config paths
    cfg = load_stocks_config()
    base = cfg['output_dir']
    sentiment_dir = os.path.join(base, 'sentiment')
    features_dir  = os.path.join(base, 'features')
    merge_sentiment_with_features(sentiment_dir, features_dir)
