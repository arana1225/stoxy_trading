"""
Decision Journal — Outcome Evaluator (P1.11)

evaluate_matured_decisions(user_id=None, maturity_days=21)
    Fills realized_pnl and outcome_pct for decision_journal rows whose
    trade has had at least `maturity_days` trading days to mature.

    Matching logic:
      For a BUY or SELL journal row (symbol=S, created_at=T, quantity=Q):
        1. Find the most recent price in user_trade_history for symbol S
           with trade_ts >= T  (the actual execution fill, if recorded).
           If found: entry_price = that fill's price.
           Else: use intended_price from the journal row (postback path).
        2. Fetch the latest available close price from the feature parquet
           (stocks/outputs/features/{S}_features.parquet → last `close` row).
        3. outcome_pct  = (current_close / entry_price - 1) × 100
           realized_pnl = quantity × (current_close - entry_price)
        4. Update the row; set outcome_evaluated_at = now.

    Call this as a scheduled job (e.g. daily after market close).
    Passing user_id=None processes all users.

    Notes:
      - Only rows older than `maturity_days` and with outcome_pct IS NULL
        are processed.
      - Falls back gracefully when parquet or price data is absent.
      - Errors per row are logged and skipped; the job continues.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

logger = logging.getLogger("stoxy.journal.evaluator")

_DB_PATH = Path(__file__).parent.parent.parent / "storage" / "stoxy.db"
_FEATURES_DIR = Path(__file__).parent.parent.parent / "stocks" / "outputs" / "features"

# One trading day ≈ 1 calendar day (rough; good enough for maturity gate)
_MATURITY_DAYS = 21


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _latest_parquet_close(symbol: str) -> Optional[float]:
    """Return the most recent close price from the feature parquet, or None."""
    try:
        import pandas as pd  # type: ignore
        path = _FEATURES_DIR / f"{symbol.upper()}_features.parquet"
        if not path.exists():
            return None
        df = pd.read_parquet(path, columns=["close"])
        if df.empty:
            return None
        return float(df["close"].iloc[-1])
    except Exception as exc:
        logger.debug("_latest_parquet_close(%s) failed: %s", symbol, exc)
        return None


def _fill_entry_price(
    conn: sqlite3.Connection, user_id: str, symbol: str, created_at: str
) -> Optional[float]:
    """
    Try to find the actual execution fill price from trade history.
    Falls back to None (caller uses intended_price).
    """
    try:
        row = conn.execute(
            """
            SELECT price FROM user_trade_history
            WHERE user_id = ? AND symbol = ? AND trade_ts >= ?
            ORDER BY trade_ts ASC
            LIMIT 1
            """,
            (user_id, symbol.upper(), created_at),
        ).fetchone()
        return float(row["price"]) if row else None
    except Exception:
        return None


def evaluate_matured_decisions(
    user_id: Optional[str] = None,
    maturity_days: int = _MATURITY_DAYS,
) -> dict:
    """
    Fill outcome columns for matured, un-evaluated journal rows.

    Returns:
        {evaluated: int, skipped: int, errors: int}
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=maturity_days)).isoformat()

    evaluated = skipped = errors = 0

    try:
        conn = _get_conn()
        try:
            where = "outcome_pct IS NULL AND created_at <= ?"
            params: list = [cutoff]
            if user_id:
                where += " AND user_id = ?"
                params.append(user_id)

            rows = conn.execute(
                f"""
                SELECT id, user_id, symbol, decision_type, quantity, intended_price, created_at
                FROM decision_journal
                WHERE {where}
                ORDER BY created_at ASC
                """,
                params,
            ).fetchall()

            now = datetime.now(timezone.utc).isoformat()

            for row in rows:
                try:
                    symbol = row["symbol"]
                    qty = row["quantity"] or 0.0
                    uid = row["user_id"]

                    # Determine entry price
                    entry_price = _fill_entry_price(conn, uid, symbol, row["created_at"])
                    if entry_price is None:
                        entry_price = row["intended_price"]
                    if not entry_price or entry_price <= 0:
                        skipped += 1
                        continue

                    # Fetch current price from parquet
                    current_close = _latest_parquet_close(symbol)
                    if current_close is None or current_close <= 0:
                        skipped += 1
                        continue

                    outcome_pct = round((current_close / entry_price - 1) * 100, 2)
                    realized_pnl = round(qty * (current_close - entry_price), 2) if qty > 0 else None

                    conn.execute(
                        """
                        UPDATE decision_journal
                        SET outcome_pct = ?, realized_pnl = ?, outcome_evaluated_at = ?
                        WHERE id = ?
                        """,
                        (outcome_pct, realized_pnl, now, row["id"]),
                    )
                    evaluated += 1
                    logger.info(
                        "Evaluated %s: %s outcome=%.2f%% pnl=%s",
                        row["id"], symbol, outcome_pct, realized_pnl,
                    )

                except Exception as exc:
                    logger.error("evaluate row %s failed: %s", row["id"], exc)
                    errors += 1

            conn.commit()

        finally:
            conn.close()

    except Exception as exc:
        logger.error("evaluate_matured_decisions outer error: %s", exc)
        errors += 1

    logger.info(
        "Evaluator complete: evaluated=%d  skipped=%d  errors=%d",
        evaluated, skipped, errors,
    )
    return {"evaluated": evaluated, "skipped": skipped, "errors": errors}
