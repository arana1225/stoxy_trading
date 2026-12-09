import os, joblib, datetime as dt
from stocks.backtesting.backtest_stocks import run_backtest  # assumes you have a runner returning dict of metrics

ARTIFACT_DIR = os.getenv("MODEL_ARTIFACT_DIR", "artifacts")

def autosave_and_backtest(model, model_name: str, version: int = 1):
    """
    Save trained model to artifacts and run backtest.
    Returns path + metrics.
    """
    os.makedirs(ARTIFACT_DIR, exist_ok=True)
    artifact_path = os.path.join(ARTIFACT_DIR, f"{model_name}_v{version}.pkl")

    # Save model
    joblib.dump(model, artifact_path)

    # Run backtest
    try:
        metrics = run_backtest(model_name=model_name, artifact_path=artifact_path)
    except Exception as e:
        metrics = {"error": str(e)}

    # Log result
    print(f"[{model_name}] saved to {artifact_path}")
    print(f"[{model_name}] backtest metrics: {metrics}")

    return artifact_path, metrics

# === Stoxy Threshold Guard Integration ===
from services.learning.performance_tracker import log_performance

def autosave_and_backtest(model, model_name: str, version: int = 1):
    import os, joblib
    from stocks.backtesting.backtest_stocks import run_backtest

    ARTIFACT_DIR = os.getenv("MODEL_ARTIFACT_DIR", "artifacts")
    os.makedirs(ARTIFACT_DIR, exist_ok=True)
    artifact_path = os.path.join(ARTIFACT_DIR, f"{model_name}_v{version}.pkl")
    joblib.dump(model, artifact_path)

    try:
        metrics = run_backtest(model_name=model_name, artifact_path=artifact_path)
    except Exception as e:
        metrics = {"error": str(e)}

    print(f"[{model_name}] saved to {artifact_path}")
    print(f"[{model_name}] backtest metrics: {metrics}")

    # log pass/fail to DB
    if isinstance(metrics, dict):
        log_performance(model_name, version, metrics)

    return artifact_path, metrics
# === /Stoxy Threshold Guard Integration ===
