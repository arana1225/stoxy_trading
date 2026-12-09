from services.learning.adaptive_retrain import retrain_if_drift

if __name__ == "__main__":
    result = retrain_if_drift(window_days=30, dry_run=False)
    print(result)
