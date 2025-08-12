# core/validation/scenario_testing.py

import importlib
from core.validation.validation_utils import evaluate_performance
from core.logging_utils import setup_logging
from core.config import load_config_by_module

logger = setup_logging("validation.scenario_testing")

def scenario_test(module_name, symbol, scenario, model_type, data):
    cfg = load_config_by_module(module_name)
    predict_module = importlib.import_module(f"{module_name}.models.predict_{model_type}")

    # Define scenarios in config
    scenario_cfg = cfg["validation"]["scenarios"].get(scenario)
    if not scenario_cfg:
        logger.error(f"Scenario '{scenario}' not found in config.")
        return None

    start_date, end_date = scenario_cfg["start_date"], scenario_cfg["end_date"]
    scenario_data = data[(data["date"] >= start_date) & (data["date"] <= end_date)]
    
    preds = predict_module.predict(symbol, scenario_data)
    scores = evaluate_performance(preds, scenario_data["actual"])

    logger.info(f"{symbol}-{scenario}-{model_type}: Scenario scores: {scores}")
    return scores
