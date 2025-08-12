from datetime import timedelta
from feast import FeatureView, Field, ValueType
from feature_store.entities import ticker
from feature_store.data_sources import features_source, sentiment_source

# Intraday market data features
intraday_fv = FeatureView(
    name="intraday_features",
    entities=[ticker],
    ttl=timedelta(hours=1),
    schema=[
        Field(name="open", dtype=ValueType.FLOAT),
        Field(name="high", dtype=ValueType.FLOAT),
        Field(name="low", dtype=ValueType.FLOAT),
        Field(name="close", dtype=ValueType.FLOAT),
        Field(name="volume", dtype=ValueType.FLOAT),
        # add your intraday indicators here, e.g.:
        # Field(name="rsi_intraday", dtype=ValueType.FLOAT),
        # Field(name="vwap_intraday", dtype=ValueType.FLOAT),
    ],
    online=True,
    source=features_source,
)

# Intraday sentiment embeddings features
intraday_sentiment_fv = FeatureView(
    name="intraday_sentiment",
    entities=[ticker],
    ttl=timedelta(hours=1),
    schema=[
        Field(name=f"emb_{i}", dtype=ValueType.FLOAT) for i in range(768)
    ],
    online=True,
    source=sentiment_source,
)
