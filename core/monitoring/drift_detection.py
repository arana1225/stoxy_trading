# core/monitoring/drift_detection.py

from scipy.stats import ks_2samp
from core.logging_utils import setup_logging

logger = setup_logging("monitoring.drift_detection")

def run_drift_detection(reference_data, recent_data, alpha=0.05):
    drift_results = {}
    numeric_cols = reference_data.select_dtypes(include=['number']).columns

    for col in numeric_cols:
        ref_col, recent_col = reference_data[col].dropna(), recent_data[col].dropna()
        stat, p_value = ks_2samp(ref_col, recent_col)
        drift_detected = p_value < alpha
        drift_results[col] = {"statistic": stat, "p_value": p_value, "drift": drift_detected}

        logger.info(f"{col}: Drift={drift_detected}, p-value={p_value:.4f}, stat={stat:.4f}")

    return drift_results
