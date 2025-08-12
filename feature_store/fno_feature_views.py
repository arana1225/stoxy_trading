from datetime import timedelta
from feast import FeatureView, Field, ValueType
from entities import underlying
from data_sources import features_source, sentiment_source

fno_ohlcv_fv = FeatureView(
    name="fno_ohlcv_features",
    entities=[underlying],
    ttl=timedelta(days=1),
    schema=[
        Field(name="open", dtype=ValueType.FLOAT),
        Field(name="high", dtype=ValueType.FLOAT),
        Field(name="low", dtype=ValueType.FLOAT),
        Field(name="close", dtype=ValueType.FLOAT),
        Field(name="volume", dtype=ValueType.FLOAT),
        # Add F&O-specific features here
    ],
    online=True,
    source=features_source
)

fno_sentiment_fv = FeatureView(
    name="fno_sentiment_features",
    entities=[underlying],
    ttl=timedelta(days=1),
    schema=[Field(name=f"emb_{i}", dtype=ValueType.FLOAT) for i in range(768)],
    online=True,
    source=sentiment_source
)
