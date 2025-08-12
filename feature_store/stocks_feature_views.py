from datetime import timedelta
from feast import FeatureView, Field, ValueType
from entities import ticker
from data_sources import features_source, sentiment_source

ohlcv_fv = FeatureView(
    name="ohlcv_features",
    entities=[ticker],
    ttl=timedelta(days=1),
    schema=[
        Field(name="open", dtype=ValueType.FLOAT),
        Field(name="high", dtype=ValueType.FLOAT),
        Field(name="low", dtype=ValueType.FLOAT),
        Field(name="close", dtype=ValueType.FLOAT),
        Field(name="volume", dtype=ValueType.FLOAT),
        Field(name="rsi_14", dtype=ValueType.FLOAT),
        Field(name="macd", dtype=ValueType.FLOAT),
        Field(name="atr_14", dtype=ValueType.FLOAT),
        # Add any more indicator fields here
    ],
    online=True,
    source=features_source
)

sentiment_fv = FeatureView(
    name="sentiment_features",
    entities=[ticker],
    ttl=timedelta(days=1),
    schema=[Field(name=f"emb_{i}", dtype=ValueType.FLOAT) for i in range(768)],  # adjust if your embedding size differs
    online=True,
    source=sentiment_source
)
