import os

import pandas as pd

from core.config import load_stocks_config, get_universe
from core.logging_utils import setup_logging

logger = setup_logging("stocks.features.news_sentiment")

NEWS_FEATURE_COLUMNS = [
    "news_article_count",
    "news_sentiment_score",
    "news_positive_hits",
    "news_negative_hits",
    "news_sentiment_abs",
    "news_sentiment_confidence",
    "news_source_count",
    "max_relevance_score",
    "news_sentiment_rolling_mean",
    "news_sentiment_rolling_std",
    "news_volume_rolling_sum",
    "news_positive_negative_ratio",
    "news_feature_coverage",
]


def _apply_default_news_columns(features_df: pd.DataFrame) -> pd.DataFrame:
    enriched = features_df.copy()
    defaults = {
        "news_article_count": 0.0,
        "news_sentiment_score": 0.0,
        "news_positive_hits": 0.0,
        "news_negative_hits": 0.0,
        "news_sentiment_abs": 0.0,
        "news_sentiment_confidence": 0.0,
        "news_source_count": 0.0,
        "max_relevance_score": 0.0,
        "news_sentiment_rolling_mean": 0.0,
        "news_sentiment_rolling_std": 0.0,
        "news_volume_rolling_sum": 0.0,
        "news_positive_negative_ratio": 0.0,
        "news_feature_coverage": 0.0,
    }
    for column, default in defaults.items():
        if column not in enriched.columns:
            enriched[column] = default
    return enriched


def _normalize_date_series(series: pd.Series) -> pd.Series:
    series = pd.to_datetime(series, errors="coerce")
    tz = getattr(series.dt, "tz", None)
    if tz is not None:
        series = series.dt.tz_convert(None)
    return series.dt.normalize().astype("datetime64[ns]")


def _lag_news_inputs(features_df: pd.DataFrame, lag_days: int) -> pd.DataFrame:
    lagged = features_df.copy()
    base_columns = [
        "news_article_count",
        "news_sentiment_score",
        "news_positive_hits",
        "news_negative_hits",
        "news_sentiment_abs",
        "news_sentiment_confidence",
        "news_source_count",
        "max_relevance_score",
    ]
    for column in base_columns:
        if column not in lagged.columns:
            lagged[column] = 0.0
        lagged[column] = lagged[column].shift(lag_days)
    return lagged


def build_news_sentiment_features(news_df: pd.DataFrame = None):
    cfg = load_stocks_config()
    tickers = get_universe(cfg)
    base_dir = cfg["output_dir"]
    news_dir = os.path.join(base_dir, "news_sentiment")
    features_dir = os.path.join(base_dir, "features")
    sentiment_window_days = int(
        cfg.get("news", {}).get("sentiment_window_days", 7))
    feature_lag_days = int(cfg.get("news", {}).get("feature_lag_days", 1))

    if news_df is None:
        logger.info("No news dataframe provided, reading from disk.")
        news_files = [
            os.path.join(news_dir, f)
            for f in os.listdir(news_dir)
            if f.endswith(".parquet")
        ]
        if not news_files:
            logger.warning(
                "No news files found, defaulting news features to neutral values.")
            news_df = pd.DataFrame()
        else:
            news_df = pd.concat(
                [pd.read_parquet(f) for f in news_files], ignore_index=True
            )

    for ticker in tickers:
        feature_path = os.path.join(features_dir, f"{ticker}_features.parquet")
        if not os.path.exists(feature_path):
            continue

        features_df = pd.read_parquet(feature_path)
        features_df["date"] = _normalize_date_series(features_df["date"])
        features_df = features_df.sort_values("date")
        existing_news_columns = [
            column for column in NEWS_FEATURE_COLUMNS if column in features_df.columns
        ]
        if existing_news_columns:
            features_df = features_df.drop(columns=existing_news_columns)

        ticker_news_df = news_df[news_df["ticker"] == ticker].copy(
        ) if not news_df.empty else pd.DataFrame()

        if not ticker_news_df.empty:
            ticker_news_df["date"] = _normalize_date_series(
                ticker_news_df["date"])
            ticker_news_df = ticker_news_df.sort_values("date")
            features_df = pd.merge_asof(
                features_df, ticker_news_df, on="date", direction="backward")
        else:
            features_df = _apply_default_news_columns(features_df)

        features_df = _lag_news_inputs(features_df, feature_lag_days)

        features_df["news_article_count"] = features_df["news_article_count"].fillna(
            0.0)
        features_df["news_sentiment_score"] = features_df["news_sentiment_score"].fillna(
            0.0)
        features_df["news_positive_hits"] = features_df["news_positive_hits"].fillna(
            0.0)
        features_df["news_negative_hits"] = features_df["news_negative_hits"].fillna(
            0.0)
        features_df["news_sentiment_abs"] = features_df["news_sentiment_abs"].fillna(
            0.0)
        features_df["news_sentiment_rolling_mean"] = features_df["news_sentiment_score"].rolling(
            sentiment_window_days, min_periods=1).mean()
        features_df["news_sentiment_rolling_std"] = features_df["news_sentiment_score"].rolling(
            sentiment_window_days, min_periods=1).std().fillna(0.0)
        features_df["news_volume_rolling_sum"] = features_df["news_article_count"].rolling(
            sentiment_window_days, min_periods=1).sum()
        if "news_sentiment_confidence" not in features_df.columns:
            features_df["news_sentiment_confidence"] = 0.0
        features_df["news_sentiment_confidence"] = features_df["news_sentiment_confidence"].fillna(
            0.0)
        if "news_source_count" not in features_df.columns:
            features_df["news_source_count"] = 0.0
        features_df["news_source_count"] = features_df["news_source_count"].fillna(
            0.0)
        if "max_relevance_score" not in features_df.columns:
            features_df["max_relevance_score"] = 0.0
        features_df["max_relevance_score"] = features_df["max_relevance_score"].fillna(
            0.0)
        features_df["news_positive_negative_ratio"] = features_df["news_positive_hits"].div(
            features_df["news_negative_hits"].replace(0, pd.NA)).fillna(0.0)
        features_df["news_feature_coverage"] = features_df[[
            "news_article_count",
            "news_sentiment_score",
            "news_sentiment_rolling_mean",
        ]].notna().mean(axis=1)
        for column in NEWS_FEATURE_COLUMNS:
            if column not in features_df.columns:
                features_df[column] = 0.0
        features_df.to_parquet(feature_path, index=False)
        logger.info("%s: news sentiment merged into features.", ticker)


if __name__ == "__main__":
    build_news_sentiment_features()
