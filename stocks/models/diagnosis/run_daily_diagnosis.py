#!/usr/bin/env python3

from datetime import date, timedelta
from statistics import mean

from storage.db import fetchall, execute

TODAY_DATE = date.today()
TODAY = TODAY_DATE.isoformat()
HORIZONS = [1, 5, 21, 63]

# ----------------------------
# LOCKED THRESHOLDS (v1)
# ----------------------------
THRESHOLDS = {
    1:  {"acc7": 0.55, "acc30": 0.57, "mae30": 1.6},
    5:  {"acc7": 0.53, "acc30": 0.55, "mae30": 3.5},
    21: {"acc30": 0.52, "mae30": 7.0},
    63: {"acc30": 0.50, "mae30": 13.0},
}


def classify_state(h, acc7, acc30, mae30):
    t = THRESHOLDS[h]

    if h in (1, 5):
        if acc7 is not None and acc7 < t["acc7"]:
            return "CRITICAL"
        if acc30 is not None and acc30 < t["acc30"]:
            return "WARNING"
        if mae30 is not None and mae30 > t["mae30"]:
            return "WARNING"
        return "HEALTHY"

    # 21d / 63d
    if acc30 is not None and acc30 < t["acc30"]:
        return "CRITICAL"
    if mae30 is not None and mae30 > t["mae30"]:
        return "WARNING"
    return "HEALTHY"


def run_diagnosis():
    for h in HORIZONS:
        rows_30 = fetchall("""
            SELECT
                pe.realized_return_pct,
                pe.direction_correct
            FROM prediction_evaluation pe
            JOIN prediction_snapshot ps
              ON ps.id = pe.prediction_id
            WHERE ps.horizon_days = ?
              AND DATE(pe.evaluated_at) >= ?
        """, (h, (TODAY_DATE - timedelta(days=30)).isoformat()))

        if not rows_30:
            continue

        rows_7 = rows_30[-7:]

        acc_30 = mean(r[1] for r in rows_30)
        acc_7 = mean(r[1] for r in rows_7) if len(rows_7) >= 3 else None
        mae_30 = mean(abs(r[0]) for r in rows_30)
        bias_30 = mean(r[0] for r in rows_30)

        state = classify_state(h, acc_7, acc_30, mae_30)

        action = {
            "HEALTHY": "NORMAL_OPERATION",
            "WARNING": "DAMPEN_CONFIDENCE",
            "CRITICAL": "DISABLE_HORIZON"
        }[state]

        execute("""
            INSERT OR REPLACE INTO model_diagnosis_daily (
                diagnosis_date,
                horizon_days,
                accuracy_7d,
                accuracy_30d,
                mae_30d,
                bias_30d,
                state,
                action_taken
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            TODAY,
            h,
            acc_7,
            acc_30,
            mae_30,
            bias_30,
            state,
            action
        ))

        print(f"[DIAGNOSIS] t+{h} → {state}")


if __name__ == "__main__":
    run_diagnosis()
