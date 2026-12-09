# core/validation/benchmarking.py

from core.validation.validation_utils import evaluate_performance
from core.logging_utils import setup_logging

logger = setup_logging("validation.benchmarking")

def compare_with_benchmark(model_preds, benchmark_preds, actuals):
    model_scores = evaluate_performance(model_preds, actuals)
    benchmark_scores = evaluate_performance(benchmark_preds, actuals)

    improvement = {
        metric: model_scores[metric] - benchmark_scores[metric]
        for metric in model_scores
    }

    logger.info(f"Model scores: {model_scores}")
    logger.info(f"Benchmark scores: {benchmark_scores}")
    logger.info(f"Performance Improvement: {improvement}")

    return {"model": model_scores, "benchmark": benchmark_scores, "improvement": improvement}
