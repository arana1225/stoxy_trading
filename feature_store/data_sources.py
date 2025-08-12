from feast import FileSource

# Feature files (no sentiment)
features_source = FileSource(
    path="../data/ohlcv_with_indicators/*_features.parquet",
    event_timestamp_column="timestamp"
)

# Sentiment-enhanced feature files (must have the same timestamp column)
sentiment_source = FileSource(
    path="../data/ohlcv_with_indicators/*_with_sentiment.parquet",
    event_timestamp_column="timestamp"
)
