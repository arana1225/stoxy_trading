# services/signals/predictor.py

from typing import Dict, Any, Optional

from stocks.models.predict_xgboost import predict_xgboost


def unified_predict(
    symbol: str,
    *,
    model_type: str = "xgboost",
    features_input: Optional[object] = None,
) -> Dict[str, Any]:
    """
    Thin wrapper over model-specific predictors.

    For MVP:
    - model_type="xgboost" only
    - Later: plug in LSTM/Transformer or hybrid ensemble here
    """

    symbol = (symbol or "").strip().upper()

    if model_type == "xgboost":
        return predict_xgboost(symbol, features_input)

    # Future extension: other model types
    raise ValueError(f"Unsupported model_type={model_type}")
