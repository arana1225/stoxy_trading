# automation/auto_retrain.py
import os
import subprocess
from datetime import datetime

DRIFT_LOG_PATH = "../backtesting/results/drift_log.txt"
RETRAIN_SCRIPT_XGB = "../model_training/train_xgboost_model.py"
RETRAIN_SCRIPT_LSTM = "../model_training/train_lstm_model.py"
NOTIFY_EMAIL = "your_email@yourdomain.com"  # (Optional)

def parse_drift_log():
    """
    Returns a set of model names where drift was detected, e.g., {"XGBoost", "LSTM"}
    """
    drifted_models = set()
    if not os.path.exists(DRIFT_LOG_PATH):
        print("[Auto-Retrain] No drift log found.")
        return drifted_models
    with open(DRIFT_LOG_PATH, "r") as f:
        lines = f.readlines()
        for line in lines:
            if "XGBoost" in line and "Drift" in line:
                drifted_models.add("XGBoost")
            if "LSTM" in line and "Drift" in line:
                drifted_models.add("LSTM")
    if drifted_models:
        print(f"[Auto-Retrain] Drift detected in: {', '.join(drifted_models)}")
    else:
        print("[Auto-Retrain] No drift detected.")
    return drifted_models

def retrain_model(model_name):
    if model_name == "XGBoost":
        print(f"[Auto-Retrain] Retraining XGBoost model at {datetime.now()}")
        subprocess.call(["python", RETRAIN_SCRIPT_XGB])
    elif model_name == "LSTM":
        print(f"[Auto-Retrain] Retraining LSTM model at {datetime.now()}")
        subprocess.call(["python", RETRAIN_SCRIPT_LSTM])

def send_email_notification(models):
    """Stub for email/Slack/other notifications."""
    msg = f"[Auto-Retrain] Drift detected and retraining triggered for: {', '.join(models)}"
    print(msg)
    # Integrate real email/Slack here if you wish.

if __name__ == "__main__":
    drifted_models = parse_drift_log()
    if drifted_models:
        for model in drifted_models:
            retrain_model(model)
        send_email_notification(drifted_models)
    else:
        print("[Auto-Retrain] No action needed.")
