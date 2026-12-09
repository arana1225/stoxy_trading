from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Query

from core.config import load_stocks_config
from storage.db import fetchall, fetchone

router = APIRouter(prefix="/metrics", tags=["metrics"])

COMPOSITE_SCORE_MIN = -100.0
COMPOSITE_SCORE_MAX = 100.0


def _clamp(value: Optional[float], minimum: float, maximum: float) -> Optional[float]:
    if value is None:
        return None
    return max(minimum, min(maximum, value))


def _signal_config() -> Dict[str, Any]:
    cfg = load_stocks_config()
    signal_cfg = cfg.get("model_signals", {})
    thresholds = signal_cfg.get("thresholds", {})
    labels = signal_cfg.get("labels", {})
    confidence = signal_cfg.get("confidence", {})

    return {
        "good_accuracy": float(thresholds.get("accuracy", {}).get("good", 0.6)),
        "warning_accuracy": float(thresholds.get("accuracy", {}).get("warning", 0.5)),
        "good_error": float(thresholds.get("error_pct", {}).get("good", 3.0)),
        "overconfidence_gap": float(confidence.get("overconfidence_gap", 0.15)),
        "good_label": labels.get("good", "GOOD"),
        "warning_label": labels.get("warning", "WARNING"),
        "critical_label": labels.get("critical", "CRITICAL"),
        "overconfident_suffix": labels.get("overconfident_suffix", " (OVERCONFIDENT)"),
        "default_horizons": cfg.get("multi_horizon", [1, 5, 21, 63]),
    }


def _row_to_dict(row: Any) -> Dict[str, Any]:
    return dict(row) if row is not None else {}


def _rows_to_dicts(rows: List[Any]) -> List[Dict[str, Any]]:
    return [dict(row) for row in rows]


def _evaluation_filters(
    symbol: Optional[str],
    horizon: Optional[int],
    start_date: Optional[str],
    end_date: Optional[str],
) -> Tuple[str, List[Any]]:
    clauses: List[str] = []
    params: List[Any] = []

    if symbol:
        clauses.append("ps.symbol = ?")
        params.append(symbol)

    if horizon is not None:
        clauses.append("ps.horizon_days = ?")
        params.append(horizon)

    if start_date:
        clauses.append("DATE(ps.prediction_date) >= DATE(?)")
        params.append(start_date)

    if end_date:
        clauses.append("DATE(ps.prediction_date) <= DATE(?)")
        params.append(end_date)

    where_sql = ""
    if clauses:
        where_sql = "WHERE " + " AND ".join(clauses)

    return where_sql, params


def _compute_signal(
    accuracy: Optional[float],
    avg_error: Optional[float],
    avg_confidence: Optional[float],
    signal_cfg: Dict[str, Any],
) -> Optional[str]:
    if accuracy is None or avg_error is None:
        return None

    if accuracy > signal_cfg["good_accuracy"] and avg_error < signal_cfg["good_error"]:
        signal = signal_cfg["good_label"]
    elif accuracy > signal_cfg["warning_accuracy"]:
        signal = signal_cfg["warning_label"]
    else:
        signal = signal_cfg["critical_label"]

    if avg_confidence is not None:
        confidence_gap = (avg_confidence / 100.0) - accuracy
        if confidence_gap > signal_cfg["overconfidence_gap"]:
            signal += signal_cfg["overconfident_suffix"]

    return signal


def _recommended_action(signal: Optional[str]) -> Optional[str]:
    if signal is None:
        return None
    if signal.startswith("GOOD"):
        return "NORMAL_OPERATION"
    if signal.startswith("WARNING"):
        return "MONITOR_AND_DAMPEN_CONFIDENCE"
    return "REVIEW_AND_RETRAIN"


def _table_exists(table_name: str) -> bool:
    row = fetchone(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    )
    return row is not None


def _latest_diagnosis_by_horizon() -> Dict[int, Dict[str, Any]]:
    if not _table_exists("model_diagnosis"):
        return {}

    latest_date_row = fetchone(
        "SELECT MAX(date) AS latest_date FROM model_diagnosis")
    latest_date = latest_date_row["latest_date"] if latest_date_row else None
    if not latest_date:
        return {}

    rows = fetchall(
        """
        SELECT horizon_days, issue_type, severity, recommended_action, date
        FROM model_diagnosis
        WHERE date = ?
        ORDER BY horizon_days, id DESC
        """,
        (latest_date,),
    )
    by_horizon: Dict[int, Dict[str, Any]] = {}
    for row in rows:
        horizon = int(row["horizon_days"])
        by_horizon.setdefault(horizon, dict(row))
    return by_horizon


def _overview_payload(
    symbol: Optional[str],
    horizon: Optional[int],
    start_date: Optional[str],
    end_date: Optional[str],
) -> Dict[str, Any]:
    signal_cfg = _signal_config()
    where_sql, params = _evaluation_filters(
        symbol, horizon, start_date, end_date)

    summary_row = fetchone(
        f"""
        SELECT
            COUNT(*) AS sample_size,
            AVG(CAST(pe.direction_correct AS REAL)) AS accuracy,
            AVG(pe.realized_return_pct) AS avg_return,
            AVG(pe.abs_error_pct) AS avg_error,
            AVG(COALESCE(pe.confidence_pct, ps.confidence_pct)) AS avg_confidence
        FROM prediction_evaluation pe
        JOIN prediction_snapshot ps ON ps.id = pe.prediction_id
        {where_sql}
        """,
        tuple(params),
    )

    horizon_rows = fetchall(
        f"""
        SELECT
            ps.horizon_days AS horizon_days,
            COUNT(*) AS sample_size,
            AVG(CAST(pe.direction_correct AS REAL)) AS accuracy,
            AVG(pe.realized_return_pct) AS avg_return,
            AVG(pe.abs_error_pct) AS avg_error,
            AVG(COALESCE(pe.confidence_pct, ps.confidence_pct)) AS avg_confidence
        FROM prediction_evaluation pe
        JOIN prediction_snapshot ps ON ps.id = pe.prediction_id
        {where_sql}
        GROUP BY ps.horizon_days
        ORDER BY ps.horizon_days
        """,
        tuple(params),
    )

    summary = _row_to_dict(summary_row)
    if summary:
        summary["signal"] = _compute_signal(
            summary.get("accuracy"),
            summary.get("avg_error"),
            summary.get("avg_confidence"),
            signal_cfg,
        )
        summary["recommended_action"] = _recommended_action(
            summary.get("signal"))

    horizons: List[Dict[str, Any]] = []
    for row in _rows_to_dicts(horizon_rows):
        row["signal"] = _compute_signal(
            row.get("accuracy"),
            row.get("avg_error"),
            row.get("avg_confidence"),
            signal_cfg,
        )
        row["recommended_action"] = _recommended_action(row.get("signal"))
        horizons.append(row)

    return {
        "filters": {
            "symbol": symbol,
            "horizon": horizon,
            "start_date": start_date,
            "end_date": end_date,
        },
        "summary": summary,
        "horizons": horizons,
    }


def _stock_rankings_payload(
    horizon: Optional[int],
    start_date: Optional[str],
    end_date: Optional[str],
    min_samples: int,
    limit: int,
) -> Dict[str, Any]:
    signal_cfg = _signal_config()
    where_sql, params = _evaluation_filters(
        None, horizon, start_date, end_date)

    rows = fetchall(
        f"""
        SELECT
            ps.symbol AS symbol,
            COUNT(*) AS sample_size,
            AVG(CAST(pe.direction_correct AS REAL)) AS accuracy,
            AVG(pe.realized_return_pct) AS avg_return,
            AVG(pe.abs_error_pct) AS avg_error,
            AVG(COALESCE(pe.confidence_pct, ps.confidence_pct)) AS avg_confidence
        FROM prediction_evaluation pe
        JOIN prediction_snapshot ps ON ps.id = pe.prediction_id
        {where_sql}
        GROUP BY ps.symbol
        HAVING COUNT(*) >= ?
        ORDER BY ps.symbol
        """,
        tuple([*params, min_samples]),
    )

    ranked_rows: List[Dict[str, Any]] = []
    for row in _rows_to_dicts(rows):
        accuracy = row.get("accuracy")
        avg_return = row.get("avg_return")
        avg_error = row.get("avg_error")
        avg_confidence = row.get("avg_confidence")

        confidence_gap = None
        if accuracy is not None and avg_confidence is not None:
            confidence_gap = avg_confidence - (accuracy * 100.0)

        composite_score = None
        if accuracy is not None and avg_error is not None:
            composite_score = (
                (accuracy * 100.0)
                + (avg_return or 0.0) * 0.5
                - avg_error
                - max(confidence_gap or 0.0, 0.0) * 0.25
            )

        row["confidence_gap"] = confidence_gap
        row["composite_score"] = _clamp(
            composite_score,
            COMPOSITE_SCORE_MIN,
            COMPOSITE_SCORE_MAX,
        )
        row["signal"] = _compute_signal(
            accuracy,
            avg_error,
            avg_confidence,
            signal_cfg,
        )
        ranked_rows.append(row)

    ranked_rows.sort(
        key=lambda item: (
            item.get("composite_score") is None,
            -(item.get("composite_score") or 0.0),
            -(item.get("accuracy") or 0.0),
        )
    )
    top_performers = ranked_rows[:limit]
    worst_performers = sorted(
        ranked_rows,
        key=lambda item: (
            item.get("composite_score") is None,
            item.get("composite_score") or 0.0,
            item.get("accuracy") or 0.0,
        ),
    )[:limit]

    return {
        "filters": {
            "horizon": horizon,
            "start_date": start_date,
            "end_date": end_date,
            "min_samples": min_samples,
            "limit": limit,
        },
        "top_performers": top_performers,
        "worst_performers": worst_performers,
        "stocks": ranked_rows,
    }


@router.get("/filters")
def metrics_filters():
    signal_cfg = _signal_config()
    symbols = [row["symbol"] for row in fetchall(
        "SELECT DISTINCT symbol FROM prediction_snapshot ORDER BY symbol")]
    horizons = [
        int(row["horizon_days"])
        for row in fetchall("SELECT DISTINCT horizon_days FROM prediction_snapshot ORDER BY horizon_days")
    ]
    bounds = fetchone(
        """
        SELECT
            MIN(prediction_date) AS min_prediction_date,
            MAX(prediction_date) AS max_prediction_date,
            MIN(target_date) AS min_target_date,
            MAX(target_date) AS max_target_date
        FROM prediction_snapshot
        """
    )

    return {
        "symbols": symbols,
        "horizons": horizons or signal_cfg["default_horizons"],
        "date_bounds": _row_to_dict(bounds),
    }


@router.get("/overview")
def metrics_overview(
    symbol: Optional[str] = Query(default=None),
    horizon: Optional[int] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
):
    return _overview_payload(symbol, horizon, start_date, end_date)


@router.get("/stock-rankings")
def metrics_stock_rankings(
    horizon: Optional[int] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    min_samples: int = Query(default=5, ge=1, le=200),
    limit: int = Query(default=5, ge=1, le=25),
):
    return _stock_rankings_payload(
        horizon=horizon,
        start_date=start_date,
        end_date=end_date,
        min_samples=min_samples,
        limit=limit,
    )


@router.get("/calibration")
def metrics_calibration(
    symbol: Optional[str] = Query(default=None),
    horizon: Optional[int] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    bucket_size: int = Query(default=10, ge=5, le=25),
):
    where_sql, params = _evaluation_filters(
        symbol, horizon, start_date, end_date)
    query_params = list(params)
    query_params.extend([bucket_size, bucket_size, bucket_size, bucket_size])
    rows = fetchall(
        f"""
        SELECT
            CAST(COALESCE(pe.confidence_pct, ps.confidence_pct) / ? AS INTEGER) * ? AS bucket_start,
            MIN(COALESCE(pe.confidence_pct, ps.confidence_pct)) AS min_confidence,
            MAX(COALESCE(pe.confidence_pct, ps.confidence_pct)) AS max_confidence,
            AVG(CAST(pe.direction_correct AS REAL)) AS accuracy,
            AVG(COALESCE(pe.confidence_pct, ps.confidence_pct)) AS avg_confidence,
            COUNT(*) AS sample_size
        FROM prediction_evaluation pe
        JOIN prediction_snapshot ps ON ps.id = pe.prediction_id
        {where_sql}
        GROUP BY CAST(COALESCE(pe.confidence_pct, ps.confidence_pct) / ? AS INTEGER) * ?
        ORDER BY bucket_start
        """,
        tuple(query_params),
    )

    buckets = []
    for row in _rows_to_dicts(rows):
        bucket_start = int(row["bucket_start"] or 0)
        row["bucket_end"] = min(bucket_start + bucket_size, 100)
        row["bucket_label"] = f"{bucket_start}-{row['bucket_end']}"
        buckets.append(row)

    return {
        "filters": {
            "symbol": symbol,
            "horizon": horizon,
            "start_date": start_date,
            "end_date": end_date,
            "bucket_size": bucket_size,
        },
        "buckets": buckets,
    }


@router.get("/regime")
def metrics_regime(
    symbol: Optional[str] = Query(default=None),
    horizon: Optional[int] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
):
    where_sql, params = _evaluation_filters(
        symbol, horizon, start_date, end_date)
    regime_expr = "COALESCE(NULLIF(TRIM(COALESCE(pe.regime, ps.regime)), ''), 'UNKNOWN')"
    rows = fetchall(
        f"""
        SELECT
            {regime_expr} AS regime,
            ps.horizon_days AS horizon_days,
            COUNT(*) AS sample_size,
            AVG(CAST(pe.direction_correct AS REAL)) AS accuracy,
            AVG(pe.realized_return_pct) AS avg_return,
            AVG(pe.abs_error_pct) AS avg_error,
            AVG(COALESCE(pe.confidence_pct, ps.confidence_pct)) AS avg_confidence
        FROM prediction_evaluation pe
        JOIN prediction_snapshot ps ON ps.id = pe.prediction_id
        {where_sql}
        GROUP BY {regime_expr}, ps.horizon_days
        ORDER BY {regime_expr}, ps.horizon_days
        """,
        tuple(params),
    )
    return {
        "filters": {
            "symbol": symbol,
            "horizon": horizon,
            "start_date": start_date,
            "end_date": end_date,
        },
        "regimes": _rows_to_dicts(rows),
    }


@router.get("/failures")
def metrics_failures(
    symbol: Optional[str] = Query(default=None),
    horizon: Optional[int] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    min_confidence: float = Query(default=70.0, ge=0.0, le=100.0),
    limit: int = Query(default=25, ge=1, le=200),
):
    where_sql, params = _evaluation_filters(
        symbol, horizon, start_date, end_date)
    clauses: List[str] = []
    if where_sql:
        clauses.append(where_sql[6:])
    clauses.append("CAST(pe.direction_correct AS INTEGER) = 0")
    clauses.append("COALESCE(pe.confidence_pct, ps.confidence_pct) >= ?")
    params.extend([min_confidence, limit])
    filtered_where = "WHERE " + " AND ".join(clauses)

    rows = fetchall(
        f"""
        SELECT
            ps.symbol AS symbol,
            ps.prediction_date AS prediction_date,
            ps.target_date AS target_date,
            ps.horizon_days AS horizon_days,
            ps.predicted_direction AS predicted_direction,
            COALESCE(pe.regime, ps.regime) AS regime,
            COALESCE(pe.confidence_pct, ps.confidence_pct) AS confidence_pct,
            pe.realized_return_pct AS realized_return_pct,
            pe.abs_error_pct AS abs_error_pct,
            ps.expected_price AS expected_price,
            pe.actual_price AS actual_price,
            ps.model_name AS model_name,
            ps.model_version AS model_version
        FROM prediction_evaluation pe
        JOIN prediction_snapshot ps ON ps.id = pe.prediction_id
        {filtered_where}
        ORDER BY confidence_pct DESC, pe.abs_error_pct DESC
        LIMIT ?
        """,
        tuple(params),
    )
    return {
        "filters": {
            "symbol": symbol,
            "horizon": horizon,
            "start_date": start_date,
            "end_date": end_date,
            "min_confidence": min_confidence,
            "limit": limit,
        },
        "failures": _rows_to_dicts(rows),
    }


@router.get("/diagnosis")
def metrics_diagnosis(
    symbol: Optional[str] = Query(default=None),
    horizon: Optional[int] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
):
    signal_cfg = _signal_config()
    latest_diagnosis = _latest_diagnosis_by_horizon()
    overview = _overview_payload(symbol, horizon, start_date, end_date)

    diagnosis = []
    for row in overview["horizons"]:
        horizon_days = int(row["horizon_days"])
        db_diagnosis = latest_diagnosis.get(horizon_days, {})
        signal = _compute_signal(
            row.get("accuracy"),
            row.get("avg_error"),
            row.get("avg_confidence"),
            signal_cfg,
        )
        diagnosis.append(
            {
                **row,
                "signal": signal,
                "recommended_action": db_diagnosis.get("recommended_action")
                or _recommended_action(signal),
                "issue_type": db_diagnosis.get("issue_type"),
                "severity": db_diagnosis.get("severity"),
                "diagnosis_date": db_diagnosis.get("date"),
            }
        )

    return {
        "filters": overview["filters"],
        "diagnosis": diagnosis,
    }


@router.get("/logs")
def metrics_logs(
    symbol: Optional[str] = Query(default=None),
    horizon: Optional[int] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
):
    diagnosis_payload = metrics_diagnosis(
        symbol, horizon, start_date, end_date)
    diagnosis = diagnosis_payload["diagnosis"]

    logs = []
    critical_count = 0
    for row in diagnosis:
        signal = row.get("signal") or "NO_DATA"
        if signal.startswith("CRITICAL"):
            critical_count += 1
        accuracy = row.get("accuracy")
        accuracy_display = f"{accuracy:.2f}" if accuracy is not None else "n/a"
        logs.append(
            {
                "horizon_days": row["horizon_days"],
                "signal": signal,
                "message": f"t+{row['horizon_days']} -> Accuracy {accuracy_display} -> {signal}",
                "recommended_action": row.get("recommended_action"),
            }
        )

    return {
        "filters": diagnosis_payload["filters"],
        "retrain_recommended": critical_count > 0,
        "logs": logs,
    }
