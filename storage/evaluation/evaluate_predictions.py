from datetime import date
import pandas as pd

from storage.db import fetchall, execute
from core.config import load_stocks_config

cfg = load_stocks_config()
base_dir = cfg["output_dir"]
price_col = cfg["price_column"]

# -----------------------------------
# CACHE
# -----------------------------------
ohlcv_cache = {}


def load_ohlcv(symbol):
    if symbol not in ohlcv_cache:
        path = f"{base_dir}/ohlcv_raw/{symbol}_ohlcv.parquet"
        df = pd.read_parquet(path)
        df["Date"] = pd.to_datetime(df["Date"]).dt.date
        df = df.sort_values("Date")
        ohlcv_cache[symbol] = df
    return ohlcv_cache[symbol]


# -----------------------------------
# CORE FIXED FUNCTION
# -----------------------------------
def get_eod_close(symbol: str, target_date: date):

    # normalize
    if isinstance(target_date, str):
        target_date = pd.to_datetime(target_date).date()

    df = load_ohlcv(symbol)

    future_rows = df[df["Date"] >= target_date]

    if future_rows.empty:
        return None  # not matured yet

    row = future_rows.iloc[0]

    if row["Date"] != target_date:
        print(f"[EVAL] {symbol}: shifted to {row['Date']}")

    return float(row[price_col])


# -----------------------------------
# MARKET DATE (CRITICAL FIX)
# -----------------------------------
def get_global_latest_available_date():
    latest_dates = []
    for symbol in cfg["underlyings"]:
        df = load_ohlcv(symbol)
        latest_dates.append(df["Date"].max())
    return min(latest_dates)


market_date = get_global_latest_available_date()
print(f"[EVAL] market_date = {market_date}")


# -----------------------------------
# FETCH MATURED PREDICTIONS
# -----------------------------------
rows = fetchall("""
    SELECT
        ps.id,
        ps.symbol,
        ps.base_price,
        ps.expected_price,
        ps.predicted_direction,
        ps.horizon_days,
        ps.target_date,
        ps.confidence_pct,
        ps.prob_up,
        ps.feature_snapshot,
        ps.volatility,
        ps.trend_strength,
        ps.regime
    FROM prediction_snapshot ps
    WHERE ps.target_date <= ?
      AND ps.evaluated = 0
""", (market_date,))


if not rows:
    print("[EVAL] No matured predictions")
    exit(0)


# -----------------------------------
# EVALUATION LOOP
# -----------------------------------
for (
    pid,
    symbol,
    base_price,
    expected_price,
    direction,
    horizon_days,
    target_date,
    confidence_pct,
    prob_up,
    feature_snapshot,
    volatility,
    trend_strength,
    regime
) in rows:

    try:
        actual_price = get_eod_close(symbol, target_date)

        # 🔥 GUARD (CRITICAL)
        if actual_price is None or base_price is None or expected_price is None:
            print(
                f"[EVAL_SKIP] {symbol} t+{horizon_days} | "
                f"actual={actual_price}, base={base_price}, expected={expected_price}"
            )
            continue

        # -----------------------------------
        # METRICS
        # -----------------------------------
        realized_return_pct = ((actual_price - base_price) / base_price) * 100

        abs_error_pct = abs(
            (actual_price - expected_price) / expected_price) * 100

        naive_error_pct = abs(
            (actual_price - base_price) / base_price) * 100

        # direction correctness
        if realized_return_pct == 0:
            direction_correct = None
        else:
            direction_correct = (
                (direction == "UP" and realized_return_pct > 0) or
                (direction == "DOWN" and realized_return_pct < 0)
            )

        # -----------------------------------
        # STORE
        # -----------------------------------
        execute("""
            INSERT INTO prediction_evaluation (
                prediction_id,
                evaluated_at,
                actual_price,
                realized_return_pct,
                direction_correct,
                abs_error_pct,
                naive_error_pct,
                confidence_pct,
                prob_up,
                volatility,
                trend_strength,
                regime,
                feature_snapshot
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            pid,
            market_date,  # 🔥 FIXED
            actual_price,
            realized_return_pct,
            direction_correct,
            abs_error_pct,
            naive_error_pct,
            confidence_pct,
            prob_up,
            volatility,
            trend_strength,
            regime,
            feature_snapshot
        ))

        execute("""
            UPDATE prediction_snapshot
            SET evaluated = 1
            WHERE id = ?
        """, (pid,))

        print(f"[EVAL] {symbol} t+{horizon_days} ✔")

    except Exception as e:
        print(f"[EVAL] {symbol} t+{horizon_days} FAILED: {e}")
