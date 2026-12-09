import logging
from storage.db import fetchall, execute

logger = logging.getLogger("stoxy.learning_engine")


# ---------------------------------------------------
# 1. Log high-signal prediction mistakes
# ---------------------------------------------------
def log_prediction_feedback():

    rows = fetchall("""
    SELECT
        s.symbol,
        s.horizon_days,
        s.predicted_return_pct,
        e.realized_return_pct,
        e.confidence_pct,
        s.regime,
        s.volatility,
        s.momentum,
        s.zscore,
        e.direction_correct,
        e.abs_error_pct
    FROM prediction_evaluation e
    JOIN prediction_snapshot s
        ON e.prediction_id = s.id
    """)

    stored = 0

    for r in rows:

        symbol = r[0]
        horizon = r[1]
        pred_ret = r[2]
        real_ret = r[3]
        confidence = r[4]
        regime = r[5]
        volatility = r[6]
        momentum = r[7]
        zscore = r[8]
        direction_correct = r[9]
        error = r[10]

        # ---------------------------
        # SAFE CONDITIONS
        # ---------------------------
        is_wrong_direction = (direction_correct == 0)

        is_high_conf_bad = (
            direction_correct is not None
            and confidence is not None
            and error is not None
            and confidence > 70
            and error > 3
        )

        if is_wrong_direction or is_high_conf_bad:

            execute("""
            INSERT INTO model_feedback_events
            (symbol, horizon_days, error_pct, confidence_pct,
             regime, volatility, momentum, zscore, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """, (
                symbol,
                horizon,
                error,
                confidence,
                regime,
                volatility,
                momentum,
                zscore
            ))

            stored += 1

    logger.info(f"[LEARNING] Feedback events stored: {stored}")


# ---------------------------------------------------
# 2. Weekly aggregation of errors
# ---------------------------------------------------
def aggregate_weekly_errors():

    rows = fetchall("""
        SELECT
            s.regime,
            s.horizon_days,
            COUNT(*) as total,
            SUM(CASE WHEN e.direction_correct = 0 THEN 1 ELSE 0 END) as wrong,
            AVG(e.abs_error_pct),
            AVG(e.confidence_pct)
        FROM prediction_evaluation e
        JOIN prediction_snapshot s
            ON e.prediction_id = s.id
        WHERE DATE(e.evaluated_at) >= DATE('now','-7 day')
        GROUP BY s.regime, s.horizon_days
    """)

    for r in rows:

        regime = r[0]
        horizon = r[1]
        total = r[2]
        wrong = r[3]
        avg_error = r[4]
        avg_conf = r[5]

        execute("""
        INSERT INTO model_error_summary
        (regime, horizon_days, total_predictions,
         wrong_predictions, avg_error, avg_confidence, summary_date)
        VALUES (?, ?, ?, ?, ?, ?, DATE('now'))
        """, (
            regime,
            horizon,
            total,
            wrong,
            avg_error,
            avg_conf
        ))

    logger.info("[LEARNING] Weekly error aggregation completed")


# ---------------------------------------------------
# 3. Regime performance analysis
# ---------------------------------------------------
def analyze_regime_performance():

    rows = fetchall("""
        SELECT
            s.regime,
            s.horizon_days,
            COUNT(*),
            AVG(e.direction_correct),
            AVG(e.abs_error_pct)
        FROM prediction_evaluation e
        JOIN prediction_snapshot s
            ON e.prediction_id = s.id
        GROUP BY s.regime, s.horizon_days
    """)

    logger.info("===== Regime Performance =====")

    for r in rows:

        regime = r[0]
        horizon = r[1]
        samples = r[2]
        accuracy = r[3] if r[3] is not None else 0
        mae = r[4] if r[4] is not None else 0

        logger.info(
            f"Regime={regime} Horizon={horizon} "
            f"Samples={samples} Accuracy={accuracy:.3f} MAE={mae:.2f}"
        )


# ---------------------------------------------------
# 4. Confidence calibration check
# ---------------------------------------------------
def check_confidence_calibration():

    rows = fetchall("""
        SELECT
            s.horizon_days,
            AVG(e.confidence_pct),
            AVG(e.direction_correct)
        FROM prediction_evaluation e
        JOIN prediction_snapshot s
            ON e.prediction_id = s.id
        GROUP BY s.horizon_days
    """)

    logger.info("===== Confidence Calibration =====")

    for r in rows:

        horizon = r[0]
        conf = r[1] if r[1] is not None else 0
        acc = r[2] if r[2] is not None else 0

        logger.info(
            f"Horizon={horizon} AvgConfidence={conf:.2f} "
            f"ActualAccuracy={acc:.2f}"
        )


# ---------------------------------------------------
# 5. Retraining decision logic
# ---------------------------------------------------
def retraining_decision():

    rows = fetchall("""
        SELECT state
        FROM model_diagnosis_daily
        WHERE diagnosis_date >= DATE('now','-7 day')
    """)

    critical = sum(1 for r in rows if r[0] == "CRITICAL")

    if critical >= 3:

        logger.warning(
            "[LEARNING] Retraining recommended due to persistent CRITICAL states")

        execute("""
        INSERT INTO retraining_recommendations
        (reason, created_at)
        VALUES ('Persistent model degradation', CURRENT_TIMESTAMP)
        """)

    else:

        logger.info("[LEARNING] Retraining not required")


# ---------------------------------------------------
# MAIN RUNNER
# ---------------------------------------------------
def run_learning_engine():

    logger.info("===== Learning Engine Started =====")

    try:
        log_prediction_feedback()
        aggregate_weekly_errors()
        analyze_regime_performance()
        check_confidence_calibration()
        retraining_decision()

        logger.info("===== Learning Engine Completed =====")

    except Exception as e:
        logger.error(f"[LEARNING] FAILED: {e}", exc_info=True)


if __name__ == "__main__":
    run_learning_engine()
