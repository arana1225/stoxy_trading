import logging
from storage.db import fetchall

logger = logging.getLogger("stoxy.regime_performance")


def run_regime_performance():

    logger.info("Running regime performance analytics")

    rows = fetchall("""
        SELECT
            regime,
            horizon_days,
            COUNT(*),
            AVG(direction_correct),
            AVG(abs_error),
            AVG(confidence_pct)
        FROM prediction_evaluation
        GROUP BY regime, horizon_days
    """)

    for r in rows:

        regime = r[0]
        horizon = r[1]
        total = r[2]
        accuracy = r[3]
        mae = r[4]
        confidence = r[5]

        logger.info(
            f"Regime={regime} | Horizon={horizon}d "
            f"| Samples={total} "
            f"| Accuracy={accuracy:.3f} "
            f"| MAE={mae:.3f} "
            f"| Confidence={confidence:.2f}"
        )


def analyze_failure_conditions():

    rows = fetchall("""
        SELECT
            regime,
            ROUND(volatility,4),
            ROUND(momentum,4),
            ROUND(zscore,2),
            COUNT(*)
        FROM prediction_evaluation
        WHERE direction_correct = 0
        GROUP BY regime, volatility, momentum, zscore
        ORDER BY COUNT(*) DESC
        LIMIT 20
    """)

    logger.info("Top failure conditions")

    for r in rows:

        logger.info(
            f"Regime={r[0]} Vol={r[1]} Momentum={r[2]} "
            f"Zscore={r[3]} Failures={r[4]}"
        )


if __name__ == "__main__":

    run_regime_performance()
    analyze_failure_conditions()
