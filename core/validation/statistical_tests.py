# core/validation/statistical_tests.py

from scipy.stats import ttest_rel
from core.logging_utils import setup_logging

logger = setup_logging("validation.statistical_tests")

def statistical_significance_test(model_errors, benchmark_errors, alpha=0.05):
    t_stat, p_value = ttest_rel(model_errors, benchmark_errors)

    significant = p_value < alpha
    logger.info(f"Paired T-test results: t-stat={t_stat:.4f}, p-value={p_value:.4f}, significant={significant}")

    return {"t_stat": t_stat, "p_value": p_value, "significant": significant}
