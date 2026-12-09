#!/usr/bin/env bash
# scripts/add_feedback_autolog_patch.sh
# Adds SQLite (SQLAlchemy) feedback backend, client, and patches backtest_stocks.py to autolog predictions.

set -euo pipefail

ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"

mkdir -p "$ROOT/services/db"
mkdir -p "$ROOT/services/feedback"
mkdir -p "$ROOT/storage"
mkdir -p "$ROOT/scripts"

# ---------------------------
# services/db/session.py
# ---------------------------
cat > "$ROOT/services/db/session.py" <<'PY'
from __future__ import annotations
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# SQLite file under storage/
DB_PATH = os.getenv("STOXY_DB_URL", "sqlite:///storage/stoxy.sqlite3")
# echo can be enabled via env if you want to debug SQL
ECHO = bool(int(os.getenv("STOXY_DB_ECHO", "0")))

engine = create_engine(DB_PATH, echo=ECHO, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
PY

# ---------------------------
# services/db/models.py
# ---------------------------
cat > "$ROOT/services/db/models.py" <<'PY'
from __future__ import annotations
import datetime as dt
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy import String, Float, Integer, DateTime, Text


class Base(DeclarativeBase):
    pass


class FeedbackEvent(Base):
    __tablename__ = "feedback_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # who/what
    user_id: Mapped[str | None]   = mapped_column(String(128), nullable=True)
    symbol: Mapped[str]           = mapped_column(String(32), index=True)
    model: Mapped[str]            = mapped_column(String(32), index=True)          # xgb|lstm|transformer|other
    source: Mapped[str | None]    = mapped_column(String(64), nullable=True)       # api|backtest|pipeline|cli

    # prediction snapshot
    horizon_days: Mapped[int | None]   = mapped_column(Integer, nullable=True)
    action: Mapped[str | None]         = mapped_column(String(16), nullable=True)  # Buy|Sell|Hold
    confidence: Mapped[Optional[float]]   = mapped_column(Float, nullable=True)
    predicted_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    current_price: Mapped[Optional[float]]   = mapped_column(Float, nullable=True)
    actual_price: Mapped[Optional[float]]    = mapped_column(Float, nullable=True)    # can be filled later

    # raw payload (optional, safe subset/summary)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow, index=True)
PY

# ---------------------------
# services/feedback/client.py
# ---------------------------
cat > "$ROOT/services/feedback/client.py" <<'PY'
from __future__ import annotations
from typing import Optional, Dict, Any
from contextlib import contextmanager

from services.db.session import SessionLocal
from services.db.models import FeedbackEvent


@contextmanager
def _session_scope():
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def log_feedback_event(
    *,
    user_id: Optional[str],
    symbol: str,
    model: str,
    source: str,
    horizon_days: Optional[int],
    action: Optional[str],
    confidence: Optional[float],
    predicted_price: Optional[float],
    current_price: Optional[float],
    actual_price: Optional[float] = None,
    notes: Optional[str] = None,
) -> int:
    """
    Persist a single feedback/prediction event. Returns the new row id.
    """
    with _session_scope() as s:
        row = FeedbackEvent(
            user_id=user_id,
            symbol=symbol,
            model=model,
            source=source,
            horizon_days=horizon_days,
            action=action,
            confidence=confidence,
            predicted_price=predicted_price,
            current_price=current_price,
            actual_price=actual_price,
            notes=notes,
        )
        s.add(row)
        s.flush()
        return row.id
PY

# ---------------------------
# scripts/init_sqlite.py
# ---------------------------
cat > "$ROOT/scripts/init_sqlite.py" <<'PY'
from __future__ import annotations
import os
from services.db.session import engine
from services.db.models import Base

# Ensure storage dir exists when using default SQLite path
os.makedirs("storage", exist_ok=True)

Base.metadata.create_all(bind=engine)
print("✅ SQLite schema initialized.")
PY

# ---------------------------
# Patch: stocks/backtesting/backtest_stocks.py
# (Replace file with a version that adds autologging; we try to reuse structure.)
# ---------------------------

BT_PATH="$ROOT/stocks/backtesting/backtest_stocks.py"
if [ -f "$BT_PATH" ]; then
  cp "$BT_PATH" "$BT_PATH.bak"
fi

cat > "$BT_PATH" <<'PY'
#!/usr/bin/env python3
# File: stocks/backtesting/backtest_stocks.py

import os
import pandas as pd
from typing import Tuple

from stocks.models.predict_xgboost import predict_xgboost
from stocks.models.predict_lstm    import predict_lstm

from stocks.backtesting.backtest_utils import summarize_financial_metrics, monitor_drift
from core.config import load_stocks_config
from core.logging_utils import setup_logging
from core.data_utils import load_parquet_with_sentiment

# NEW: autologging
from services.feedback.client import log_feedback_event

logger = setup_logging("stocks.backtest")


def _autolog_prediction_row(symbol: str, model: str, row: dict, source: str = "backtest") -> None:
    """
    Log one prediction row into feedback DB for quick analysis.
    We record t+1 horizon by default; if multi-horizon fields exist, we also log them.
    """
    try:
        # base (t+1)
        log_feedback_event(
            user_id=None,
            symbol=symbol,
            model=model,
            source=source,
            horizon_days=1,
            action=("Buy" if row.get("pred_direction", 0) == 1 else "Sell") if row.get("pred_direction") is not None else None,
            confidence=float(row["confidence_score"]) if row.get("confidence_score") is not None else None,
            predicted_price=float(row["pred_close"]) if row.get("pred_close") is not None else None,
            current_price=float(row["current_price"]) if row.get("current_price") is not None else None,
            actual_price=float(row["actual_close"]) if row.get("actual_close") is not None else None,
            notes="auto:backtest_row"
        )

        # multi-horizon (optional if present in DF)
        for key in list(row.keys()):
            if key.startswith("pred_") and key.endswith("d"):
                try:
                    days = int(key.split("_")[1].replace("d", ""))
                except Exception:
                    continue
                log_feedback_event(
                    user_id=None,
                    symbol=symbol,
                    model=model,
                    source=source,
                    horizon_days=days,
                    action=None,  # decision taken by API layer typically; backtest may log later once implemented
                    confidence=float(row["confidence_score"]) if row.get("confidence_score") is not None else None,
                    predicted_price=float(row[key]) if row.get(key) is not None else None,
                    current_price=float(row["current_price"]) if row.get("current_price") is not None else None,
                    actual_price=None,  # can be joined later by reconciliation job
                    notes=f"auto:backtest_row:{key}"
                )
    except Exception as e:
        logger.warning(f"Autologging failed for {symbol}/{model}: {e}")


def backtest_stock(
    symbol: str,
    features_path: str,
    results_dir: str,
    cfg: dict
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Backtest XGBoost and LSTM models for a single stock.
    Returns raw prediction DataFrames: (xgb_df, lstm_df).
    """
    # Load feature data
    if not os.path.exists(features_path):
        logger.warning(f"No feature file for {symbol}: {features_path}")
        return pd.DataFrame(), pd.DataFrame()

    df = pd.read_parquet(features_path).dropna().sort_values(cfg["date_column"])
    test_rows = cfg.get("test_rows", 200)
    seq_len   = cfg.get("lstm_window_length", cfg.get('window_length', 60))

    if df.shape[0] < max(test_rows, seq_len + 1):
        logger.warning(f"Not enough rows for backtest {symbol}: have {df.shape[0]}, need at least {max(test_rows, seq_len+1)}")
        return pd.DataFrame(), pd.DataFrame()

    test_df = df.tail(test_rows).copy()
    xgb_results, lstm_results = [], []

    # XGBoost predictions on each row
    for _, row in test_df.iterrows():
        row_df = row.to_frame().T
        preds = predict_xgboost(symbol, row_df)
        rec = {
            'date': row[cfg['date_column']],
            'symbol': symbol,
            'current_price': row.get(cfg['price_column'], None),
            'actual_close': row.get(f"{cfg['price_column']}_t+1", None),
            'actual_direction': row.get(cfg['direction_column'], None),
            'pred_close': preds.get('next_day_close'),
            'pred_direction': 1 if preds.get('direction') == 'UP' else 0 if preds.get('direction') is not None else None,
            'confidence_score': preds.get('confidence_score')
        }
        xgb_results.append(rec)
        # autolog (t+1 + multi if later added to dataframe)
        _autolog_prediction_row(symbol, "xgb", rec, source="backtest")

    # LSTM predictions using sliding window
    for i in range(seq_len, len(test_df)):
        window_df = test_df.iloc[i-seq_len:i]
        preds = predict_lstm(symbol, window_df)
        row = test_df.iloc[i]
        rec = {
            'date': row[cfg['date_column']],
            'symbol': symbol,
            'current_price': row.get(cfg['price_column'], None),
            'actual_close': row.get(f"{cfg['price_column']}_t+1", None),
            'actual_direction': row.get(cfg['direction_column'], None),
            'pred_close': preds.get('next_day_close') if preds else None,
            'pred_direction': 1 if preds and preds.get('direction') == 'UP' else 0 if preds and preds.get('direction') is not None else None,
            'confidence_score': preds.get('confidence_score') if preds else None
        }
        lstm_results.append(rec)
        _autolog_prediction_row(symbol, "lstm", rec, source="backtest")

    # Convert to DataFrames
    xgb_df  = pd.DataFrame(xgb_results)
    lstm_df = pd.DataFrame(lstm_results)

    # Ensure results directory
    os.makedirs(results_dir, exist_ok=True)

    # Save raw predictions
    xgb_path  = os.path.join(results_dir, f"{symbol}_xgb_predictions.csv")
    lstm_path = os.path.join(results_dir, f"{symbol}_lstm_predictions.csv")
    xgb_df.to_csv(xgb_path, index=False)
    lstm_df.to_csv(lstm_path, index=False)
    logger.info(f"Saved prediction CSVs for {symbol}")

    # Compute metrics
    metrics_xgb   = summarize_financial_metrics(xgb_df, model_name="XGBoost")
    metrics_lstm  = summarize_financial_metrics(lstm_df, model_name="LSTM")
    metrics_df    = pd.concat([metrics_xgb, metrics_lstm], ignore_index=True)
    metrics_path  = os.path.join(results_dir, f"{symbol}_metrics_report.csv")
    metrics_df.to_csv(metrics_path, index=False)
    logger.info(f"Saved metrics report for {symbol} → {metrics_path}")

    # Drift monitoring
    drift_window    = cfg.get('drift_window', 50)
    drift_threshold = cfg.get('drift_threshold', 0.1)
    drift_xgb       = monitor_drift(xgb_df, metric='RMSE', window=drift_window, threshold=drift_threshold)
    drift_acc       = monitor_drift(xgb_df, metric='Accuracy', window=drift_window, threshold=drift_threshold)

    drift_log = os.path.join(results_dir, f"{symbol}_drift_log.txt")
    with open(drift_log, 'w') as f:
        for dt, val in drift_xgb:
            f.write(f"RMSE drift at {dt}: {val:.4f}\n")
        for dt, val in drift_acc:
            f.write(f"Accuracy drift at {dt}: {val:.4f}\n")
    logger.info(f"Saved drift log for {symbol} → {drift_log}")

    return xgb_df, lstm_df


def batch_backtest():
    cfg         = load_stocks_config()
    base_dir    = cfg['output_dir']
    feat_dir    = os.path.join(base_dir, 'features')
    results_dir = os.path.join(base_dir, 'backtests', 'results')

    # Pick the proper feature filename (with sentiment fallback)
    for symbol in cfg.get('underlyings', []):
        try:
            df = load_parquet_with_sentiment(cfg, symbol)
            feat_path = os.path.join(feat_dir, os.path.basename(df.attrs.get('filepath', f"{symbol}_features.parquet")))
        except Exception:
            feat_path = os.path.join(
                feat_dir,
                f"{symbol}_features.parquet"
            )

        backtest_stock(symbol, feat_path, results_dir, cfg)


if __name__ == '__main__':
    batch_backtest()
PY

echo "ADD/MOD: stocks/backtesting/backtest_stocks.py (autologging enabled)"
echo ""
echo "Next:"
echo "  1) Create DB schema:"
echo "       python3 scripts/init_sqlite.py"
echo "  2) Run your backtests as usual; events will be written to storage/stoxy.sqlite3"
echo "  3) (Optional) Set STOXY_DB_URL to a Postgres URL later to scale up."
