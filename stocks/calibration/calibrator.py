import os
import joblib
import numpy as np
from sklearn.isotonic import IsotonicRegression

def fit_isotonic(y_true, y_prob):
    iso = IsotonicRegression(out_of_bounds='clip')
    iso.fit(np.asarray(y_prob).ravel(), np.asarray(y_true, dtype=float).ravel())
    return iso

def save_calibrator(calibrator, models_dir, symbol, name="xgb_direction_calibrator"):
    path = os.path.join(models_dir, f"{name}_{symbol}.pkl")
    joblib.dump(calibrator, path)
    return path

def load_calibrator(models_dir, symbol, name="xgb_direction_calibrator"):
    path = os.path.join(models_dir, f"{name}_{symbol}.pkl")
    if os.path.exists(path):
        return joblib.load(path)
    return None

def apply_calibration(calibrator, raw_prob):
    if calibrator is None:
        return float(raw_prob)
    raw = np.array(raw_prob, dtype=float).ravel()
    cal = calibrator.predict(raw)
    return float(cal[0]) if cal.size == 1 else cal.tolist()
