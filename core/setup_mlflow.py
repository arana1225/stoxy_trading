# File: core/setup_mlflow.py

import mlflow
import mlflow.xgboost
import mlflow.tensorflow

from core.config import MLFLOW_TRACKING_URI, MLFLOW_EXPERIMENT

def init_mlflow():
    """
    Call once at the very start of your pipeline (any module).
    Enables autologging for XGBoost and TensorFlow/Keras.
    """
    # Point to your tracking store & experiment
    mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
    mlflow.set_experiment(MLFLOW_EXPERIMENT)

    # XGBoost: auto-log params, metrics, and models on .fit()
    mlflow.xgboost.autolog()

    # TensorFlow/Keras: auto-log training/validation metrics, model, etc.
    mlflow.tensorflow.autolog(log_models=True)
