"""
Thesis-Drift Detector — P3.4

Compares key fundamental metrics at the time of first purchase
against the most recent available values. Flags when a holding's
original investment thesis may have materially changed.

No buy/sell recommendations — Socratic framing only.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)

_IST = timezone(timedelta(hours=5, minutes=30))

# Fundamental columns to track for drift (from fund_* feature columns)
_DRIFT_METRICS: dict[str, dict] = {
    "fund_revenue": {
        "label": "Revenue",
        "threshold_pct": 20.0,     # >20% change = flag
        "direction": "any",
    },
    "fund_ebitda": {
        "label": "EBITDA",
        "threshold_pct": 25.0,
        "direction": "any",
    },
    "fund_net_income": {
        "label": "Net Income",
        "threshold_pct": 30.0,
        "direction": "any",
    },
    "fund_debt_to_equity": {
        "label": "Debt/Equity",
        "threshold_pct": 40.0,     # leverage expansion is riskier
        "direction": "increase",   # only flag increases
    },
    "fund_metric_pe_ttm": {
        "label": "P/E (TTM)",
        "threshold_pct": 50.0,
        "direction": "any",
    },
    "fund_current_ratio": {
        "label": "Current Ratio",
        "threshold_pct": 30.0,
        "direction": "decrease",   # liquidity deterioration
    },
    "fund_operating_cash_flow": {
        "label": "Operating Cash Flow",
        "threshold_pct": 30.0,
        "direction": "decrease",
    },
    "scrn_roe": {
        "label": "Return on Equity",
        "threshold_pct": 25.0,
        "direction": "decrease",
    },
    "scrn_promoter_holding_pct": {
        "label": "Promoter Holding %",
        "threshold_pct": 5.0,      # even 5% pledging/dilution is significant
        "direction": "decrease",
    },
}

_DB_PATH = "storage/stoxy.db"


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _load_feature_fundamentals(symbol: str) -> dict[str, float | None]:
    """Load latest fundamental values from the feature parquet."""
    try:
        import pandas as pd
        import os

        path = f"stocks/outputs/features/{symbol}_features.parquet"
        if not os.path.exists(path):
            return {}

        df = pd.read_parquet(path)
        if df.empty:
            return {}

        latest = df.sort_values("date").iloc[-1]
        result: dict[str, float | None] = {}
        for metric in _DRIFT_METRICS:
            if metric in latest.index:
                val = latest[metric]
                result[metric] = float(val) if (val is not None and not (isinstance(val, float) and math.isnan(val))) else None
        return result
    except Exception as e:
        logger.warning("Failed to load fundamentals for %s: %s", symbol, e)
        return {}


def _load_purchase_snapshot(conn: sqlite3.Connection, user_id: str, symbol: str) -> dict | None:
    row = conn.execute(
        "SELECT fundamentals FROM thesis_snapshots WHERE user_id=? AND symbol=? AND snapshot_type='purchase' ORDER BY snapshot_date ASC LIMIT 1",
        (user_id, symbol),
    ).fetchone()
    if row:
        return json.loads(row["fundamentals"])
    return None


def _save_snapshot(conn: sqlite3.Connection, user_id: str, symbol: str, snapshot_type: str, fundamentals: dict) -> None:
    today = date.today().isoformat()
    conn.execute(
        """INSERT OR REPLACE INTO thesis_snapshots(user_id, symbol, snapshot_date, snapshot_type, fundamentals)
           VALUES (?, ?, ?, ?, ?)""",
        (user_id, symbol, today, snapshot_type, json.dumps(fundamentals)),
    )


def _compute_drift(purchase: dict, current: dict) -> tuple[dict, float]:
    """
    Compare purchase vs current fundamentals.
    Returns (drift_metrics_detail, drift_score 0.0-1.0).
    """
    drift_details: dict[str, Any] = {}
    flagged_count = 0
    total_checked = 0

    for metric, cfg in _DRIFT_METRICS.items():
        p_val = purchase.get(metric)
        c_val = current.get(metric)

        if p_val is None or c_val is None or p_val == 0:
            drift_details[metric] = {
                "label": cfg["label"],
                "purchase": p_val,
                "current": c_val,
                "pct_change": None,
                "flagged": False,
                "reason": "insufficient_data",
            }
            continue

        pct_change = ((c_val - p_val) / abs(p_val)) * 100.0
        total_checked += 1

        direction = cfg["direction"]
        threshold = cfg["threshold_pct"]

        flagged = False
        if direction == "any" and abs(pct_change) >= threshold:
            flagged = True
        elif direction == "increase" and pct_change >= threshold:
            flagged = True
        elif direction == "decrease" and pct_change <= -threshold:
            flagged = True

        if flagged:
            flagged_count += 1

        drift_details[metric] = {
            "label": cfg["label"],
            "purchase": round(p_val, 4),
            "current": round(c_val, 4),
            "pct_change": round(pct_change, 2),
            "flagged": flagged,
            "direction": direction,
        }

    drift_score = (flagged_count / total_checked) if total_checked > 0 else 0.0
    return drift_details, round(drift_score, 3)


def _generate_drift_summary(symbol: str, drift_details: dict, drift_score: float) -> str:
    """Generate Socratic summary using Haiku. Falls back to rule-based summary."""
    flagged = [
        f"{v['label']}: {'+' if v['pct_change'] >= 0 else ''}{v['pct_change']:.1f}%"
        for v in drift_details.values()
        if v.get("flagged") and v.get("pct_change") is not None
    ]

    if not flagged:
        return f"No material drift detected in tracked metrics for {symbol}."

    try:
        from services.llm.claude_provider import get_llm
        from services.assistant.output_guard import output_guard

        llm = get_llm()
        if llm is None:
            raise RuntimeError("LLM unavailable")

        changes_text = "; ".join(flagged)
        prompt = f"""You are a financial research assistant helping an investor think critically about a position.

Symbol: {symbol}
Drift score: {drift_score:.0%} of tracked metrics have changed materially.
Flagged changes: {changes_text}

Write 2-3 sentences in Socratic style (questions, not directives) prompting the investor to
reconsider whether their original thesis still holds. Do NOT say buy, sell, hold, or make
any recommendation. Focus on what questions to ask, not what to do."""

        raw = llm.complete(prompt, max_tokens=200, temperature=0.3)
        return output_guard(raw or "", symbol=symbol)
    except Exception as e:
        logger.debug("LLM drift summary fallback for %s: %s", symbol, e)
        return (
            f"{symbol} has seen material changes in: {', '.join(flagged)}. "
            "Has the original investment thesis changed? Are these changes temporary or structural?"
        )


def _get_holdings_symbols(user_id: str) -> list[tuple[str, str]]:
    """Returns [(symbol, first_purchase_date)] for user's holdings."""
    try:
        with _db() as conn:
            rows = conn.execute(
                "SELECT DISTINCT symbol, MIN(trade_ts) as first_ts FROM user_trade_history WHERE user_id=? AND side='buy' GROUP BY symbol",
                (user_id,),
            ).fetchall()
            return [(r["symbol"], r["first_ts"][:10] if r["first_ts"] else date.today().isoformat()) for r in rows]
    except Exception as e:
        logger.warning("Could not fetch holdings for drift: %s", e)
        return []


def get_drift_alerts(user_id: str, force_refresh: bool = False) -> dict:
    """
    Main entry: returns drift alerts for all of user's holdings.
    Caches per-day; force_refresh rebuilds.
    """
    today = date.today().isoformat()

    with _db() as conn:
        if not force_refresh:
            rows = conn.execute(
                "SELECT * FROM thesis_drift_alerts WHERE user_id=? AND alert_date=? AND acknowledged=0",
                (user_id, today),
            ).fetchall()
            if rows:
                alerts = []
                for row in rows:
                    alerts.append({
                        "id": row["id"],
                        "symbol": row["symbol"],
                        "drift_score": row["drift_score"],
                        "drift_metrics": json.loads(row["drift_metrics"]),
                        "summary": row["summary"],
                        "alert_date": row["alert_date"],
                        "acknowledged": bool(row["acknowledged"]),
                    })
                return {"alerts": alerts, "generated_at": today, "cached": True}

        holdings = _get_holdings_symbols(user_id)
        alerts = []

        for symbol, first_purchase_date in holdings:
            try:
                current_fundamentals = _load_feature_fundamentals(symbol)
                if not current_fundamentals:
                    continue

                purchase_fundamentals = _load_purchase_snapshot(conn, user_id, symbol)

                if purchase_fundamentals is None:
                    # First time: save purchase snapshot using current data as baseline
                    # (best approximation — ideally seeded from trade date features)
                    _save_snapshot(conn, user_id, symbol, "purchase", current_fundamentals)
                    conn.commit()
                    continue

                _save_snapshot(conn, user_id, symbol, "current", current_fundamentals)

                drift_details, drift_score = _compute_drift(purchase_fundamentals, current_fundamentals)

                flagged_any = any(v.get("flagged") for v in drift_details.values())
                if not flagged_any:
                    continue

                summary = _generate_drift_summary(symbol, drift_details, drift_score)

                # Upsert drift alert
                conn.execute(
                    """INSERT OR REPLACE INTO thesis_drift_alerts
                       (user_id, symbol, alert_date, drift_metrics, drift_score, summary, acknowledged)
                       VALUES (?, ?, ?, ?, ?, ?, 0)""",
                    (user_id, symbol, today, json.dumps(drift_details), drift_score, summary),
                )
                conn.commit()

                alert_id = conn.execute(
                    "SELECT id FROM thesis_drift_alerts WHERE user_id=? AND symbol=? AND alert_date=?",
                    (user_id, symbol, today),
                ).fetchone()["id"]

                alerts.append({
                    "id": alert_id,
                    "symbol": symbol,
                    "drift_score": drift_score,
                    "drift_metrics": drift_details,
                    "summary": summary,
                    "alert_date": today,
                    "acknowledged": False,
                })

            except Exception as e:
                logger.error("Drift detection failed for %s/%s: %s", user_id, symbol, e)

        return {"alerts": alerts, "generated_at": today, "cached": False}


def ack_drift_alert(user_id: str, alert_id: int) -> bool:
    with _db() as conn:
        result = conn.execute(
            "UPDATE thesis_drift_alerts SET acknowledged=1 WHERE id=? AND user_id=?",
            (alert_id, user_id),
        )
        conn.commit()
        return result.rowcount > 0
