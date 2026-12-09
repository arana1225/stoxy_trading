"""
This module provides functions for cleaning, validating, and polishing data
ingested from various sources before it is used in feature engineering.
"""

import pandas as pd
from core.logging_utils import setup_logging

logger = setup_logging(__name__)


def polish_fundamentals(df: pd.DataFrame) -> pd.DataFrame:
    """
    Cleans and polishes the fundamentals data.

    Args:
        df: Raw fundamentals dataframe.

    Returns:
        Polished fundamentals dataframe.
    """
    if df is None or df.empty:
        logger.warning("Fundamentals dataframe is empty, skipping polishing.")
        return pd.DataFrame()

    working = df.copy()

    logger.info(f"Polishing fundamentals data. Initial shape: {working.shape}")

    for col in working.columns:
        if "date" in col.lower():
            working[col] = pd.to_datetime(working[col], errors='coerce')

    date_column = 'date' if 'date' in working.columns else 'reportDate'
    sort_columns = [col for col in [
        'ticker', date_column] if col in working.columns]
    if sort_columns:
        working = working.sort_values(by=sort_columns)

    date_columns = [col for col in working.columns if 'date' in col.lower()]
    if date_columns:
        working = working.dropna(subset=date_columns)

    if 'ticker' in working.columns and date_column in working.columns:
        working = working.drop_duplicates(
            subset=['ticker', date_column], keep='last')

    logger.info(f"Polished fundamentals data. Final shape: {working.shape}")
    return working


def polish_news_sentiment(df: pd.DataFrame) -> pd.DataFrame:
    """
    Cleans and polishes the news and sentiment data.

    Args:
        df: Raw news sentiment dataframe.

    Returns:
        Polished news sentiment dataframe.
    """
    if df is None or df.empty:
        logger.warning(
            "News sentiment dataframe is empty, skipping polishing.")
        return pd.DataFrame()

    logger.info(f"Polishing news sentiment data. Initial shape: {df.shape}")

    # Ensure correct data types
    df['datetime'] = pd.to_datetime(df['datetime'], unit='s', errors='coerce')
    df = df.dropna(subset=['datetime'])

    # Fill missing sentiment scores with neutral (0)
    for col in ['sentiment_score', 'sentiment_score_finnhub', 'sentiment_score_bse']:
        if col in df.columns:
            df[col] = df[col].fillna(0)

    # Remove duplicates
    df = df.drop_duplicates(subset=['id'], keep='last')

    logger.info(f"Polished news sentiment data. Final shape: {df.shape}")
    return df


def polish_corporate_actions(df: pd.DataFrame) -> pd.DataFrame:
    """
    Cleans and polishes corporate actions data.

    Args:
        df: Raw corporate actions dataframe.

    Returns:
        Polished corporate actions dataframe.
    """
    if df is None or df.empty:
        logger.warning(
            "Corporate actions dataframe is empty, skipping polishing.")
        return pd.DataFrame()

    logger.info(f"Polishing corporate actions data. Initial shape: {df.shape}")

    working = df.copy()
    date_column = 'date' if 'date' in working.columns else 'exDate'
    dedupe_keys = [column for column in ['ticker', date_column,
                                         'purpose', 'amount', 'ratio'] if column in working.columns]

    working[date_column] = pd.to_datetime(
        working[date_column], errors='coerce')
    working = working.dropna(subset=[date_column])

    if dedupe_keys:
        working = working.drop_duplicates(subset=dedupe_keys, keep='last')

    logger.info(
        f"Polished corporate actions data. Final shape: {working.shape}")
    return working
