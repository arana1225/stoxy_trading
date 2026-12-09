from storage.db import fetchall, execute
from datetime import date
import numpy as np
from collections import defaultdict

from storage.evaluation.evaluate_predictions import get_global_latest_available_date

today = date.today()
market_date = get_global_latest_available_date()
print(f"[EVAL] market_date = {market_date}")

rows = fetchall("""
SELECT
    s.horizon_days,
    s.model_version,
    s.regime,
    s.volatility,
    s.momentum,
    s.zscore,
    e.realized_return_pct,
    e.direction_correct,
    e.abs_error_pct,
    s.confidence_pct
FROM prediction_snapshot s
JOIN prediction_evaluation e
    ON s.id = e.prediction_id
WHERE DATE(e.evaluated_at) = ?
""", (market_date,))

if not rows:
    print("[AGG] No evaluations today.")
    exit(0)

grouped = defaultdict(list)

for h, version, regime, vol, mom, z, ret, correct, err, conf in rows:
    grouped[(h, version, regime)].append(
        (ret, correct, err, conf, vol, mom, z))

for (h, version, regime), vals in grouped.items():

    total = len(vals)

    if total < 10:
        continue

    returns = np.array([v[0] for v in vals])
    errors = np.array([v[2] for v in vals])
    confs = np.array([v[3] for v in vals])

    vol = np.array([v[4] for v in vals])
    mom = np.array([v[5] for v in vals])
    zscore = np.array([v[6] for v in vals])

    # Direction accuracy (safe)
    corrects = np.array([v[1] for v in vals if v[1] is not None])
    directional_accuracy = float(
        corrects.mean()) if len(corrects) > 0 else None

    # Confidence vs error correlation (better metric)
    if len(set(confs)) > 1 and len(confs) > 1:
        corr = float(np.corrcoef(confs, errors)[0, 1])
        if np.isnan(corr):
            corr = 0.0
    else:
        corr = 0.0

    execute("""
    INSERT OR REPLACE INTO daily_model_metrics (
        date,
        horizon_days,
        model_version,
        regime,
        total_predictions,
        directional_accuracy,
        avg_realized_return,
        median_realized_return,
        mean_abs_error,
        worst_loss,
        best_return,
        p95_loss,
        confidence_error_corr,
        avg_volatility,
        avg_momentum,
        avg_zscore
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        today,
        h,
        version,
        regime,
        total,
        directional_accuracy,
        float(returns.mean()),
        float(np.median(returns)),
        float(errors.mean()),
        float(returns.min()),
        float(returns.max()),
        float(np.percentile(returns, 5)),
        corr,
        float(vol.mean()),
        float(mom.mean()),
        float(zscore.mean())
    ))

print(
    f"[AGG] Aggregated metrics for {len(grouped)} horizon-version-regime groups.")
