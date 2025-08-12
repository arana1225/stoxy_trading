# core/validation/validation_utils.py

import pandas as pd
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score

def evaluate_performance(predictions, actuals):
    return {
        "accuracy": accuracy_score(actuals, predictions),
        "precision": precision_score(actuals, predictions, zero_division=0),
        "recall": recall_score(actuals, predictions, zero_division=0),
        "f1_score": f1_score(actuals, predictions, zero_division=0)
    }

def load_data(file_path):
    return pd.read_parquet(file_path).dropna().reset_index(drop=True)
