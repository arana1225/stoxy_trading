# core/validation/rolling_window.py

import importlib
from sklearn.model_selection import TimeSeriesSplit
from core.validation.validation_utils import evaluate_performance
from core.logging_utils import setup_logging
from core.config import load_config_by_module

logger = setup_logging("validation.rolling_window")

def rolling_window_validation(module_name, model_type, symbol, data, n_splits=10):
    cfg = load_config_by_module(module_name)
    tscv = TimeSeriesSplit(n_splits=n_splits)

    predict_module = importlib.import_module(f"{module_name}.models.predict_{model_type}")

    scores = []
    for train_idx, test_idx in tscv.split(data):
        train, test = data.iloc[train_idx], data.iloc[test_idx]
        preds = predict_module.predict(symbol, test)
        score = evaluate_performance(preds, test["actual"])
        scores.append(score)
        logger.info(f"{symbol}-{model_type}: Window score: {score}")

    avg_scores = pd.DataFrame(scores).mean().to_dict()
    logger.info(f"{symbol}-{model_type}: Avg rolling window scores: {avg_scores}")
    return avg_scores
