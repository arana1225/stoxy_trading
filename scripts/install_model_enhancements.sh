#!/usr/bin/env bash
set -euo pipefail

ROOT="$(pwd)"

new_file () {
  local path="$1"
  shift
  local content="$*"
  if [[ -f "$path" ]]; then
    echo "SKIP (exists): $path"
  else
    mkdir -p "$(dirname "$path")"
    printf "%s" "$content" > "$path"
    echo "ADD: $path"
  fi
}

# --- ECE / calibration helper ---
new_file "stocks/backtesting/ece_calibration.py" "$(cat <<'PY'
from typing import Tuple
import numpy as np

def expected_calibration_error(probs: np.ndarray, labels: np.ndarray, n_bins: int = 10) -> Tuple[float, np.ndarray]:
    """
    ECE for binary classification. probs = P(UP), labels in {0,1}.
    Returns: (ece, per_bin_stats) where per_bin_stats is array of (bin_conf, bin_acc, bin_frac).
    """
    probs = np.asarray(probs).reshape(-1)
    labels = np.asarray(labels).reshape(-1)
    assert probs.shape == labels.shape
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    bin_ids = np.digitize(probs, bins) - 1
    ece = 0.0
    stats = []
    n = len(probs)
    for b in range(n_bins):
        mask = bin_ids == b
        if not np.any(mask):
            stats.append((np.nan, np.nan, 0.0))
            continue
        bin_conf = probs[mask].mean()
        bin_acc = labels[mask].mean()
        bin_frac = mask.mean()
        ece += np.abs(bin_acc - bin_conf) * bin_frac
        stats.append((float(bin_conf), float(bin_acc), float(bin_frac)))
    return float(ece), np.array(stats, dtype=float)
PY
)"

# --- Recommendation metrics (actual labels, accuracy, Brier/ECE, etc.) ---
new_file "stocks/backtesting/recommendation_metrics.py" "$(cat <<'PY'
from typing import Dict, List, Optional
import numpy as np
import pandas as pd
from .ece_calibration import expected_calibration_error

def get_actual_recommendation(past_price: float, future_price: float, threshold: float = 0.02) -> str:
    """
    Turn realized price move into Buy/Hold/Sell using % change thresholds.
    +threshold => Buy, -threshold => Sell, else Hold.
    """
    if past_price is None or future_price is None or past_price <= 0:
        return None
    pct = (future_price - past_price) / past_price
    if pct >= threshold:
        return "Buy"
    if pct <= -threshold:
        return "Sell"
    return "Hold"

def generate_actual_recommendation_labels(
    df: pd.DataFrame,
    price_col: str = "current_price",
    horizons: List[int] = [1,5,21,63],
    threshold: float = 0.02
) -> pd.DataFrame:
    """
    For each row i and horizon h, compares price at i vs i+h to create actual_recommendation_t+h.
    Assumes df is sorted by date ascending and has 'date' + price_col columns.
    """
    if "date" not in df.columns:
        raise ValueError("DataFrame must include 'date' column for temporal alignment")
    df = df.copy()
    df = df.reset_index(drop=True)
    for h in horizons:
        rec_col = f"actual_recommendation_t+{h}"
        df[rec_col] = None
        # shift(-h) to align future price with current row
        future = df[price_col].shift(-h)
        for i in range(len(df)):
            past = df.at[i, price_col]
            fut = future.iat[i] if i < len(df) else None
            df.at[i, rec_col] = get_actual_recommendation(past, fut, threshold)
    return df

def compute_recommendation_accuracy(
    df: pd.DataFrame,
    horizons: Optional[List[int]] = None,
    model_prefix: str = "model_recommendation_t+"
) -> Dict[int, float]:
    """
    Compares model_recommendation_t+h vs actual_recommendation_t+h. Returns {h: accuracy}.
    """
    horizons = horizons or [1,5,21,63]
    out = {}
    for h in horizons:
        pred = f"{model_prefix}{h}"
        act  = f"actual_recommendation_t+{h}"
        if pred not in df.columns or act not in df.columns:
            out[h] = None
            continue
        mask = df[pred].notna() & df[act].notna()
        total = mask.sum()
        if total == 0:
            out[h] = None
        else:
            out[h] = float((df.loc[mask, pred] == df.loc[mask, act]).mean())
    return out

def brier_score(prob_up: np.ndarray, label_up: np.ndarray) -> float:
    """
    Brier score for binary probs: mean((p - y)^2)
    """
    prob_up = np.asarray(prob_up).reshape(-1)
    label_up = np.asarray(label_up).reshape(-1)
    return float(np.mean((prob_up - label_up)**2))

def build_calibration_report(df: pd.DataFrame, prob_col: str, label_col: str, n_bins: int = 10) -> Dict:
    """
    Build Brier + ECE calibration stats given probability and binary label columns.
    """
    mask = df[prob_col].notna() & df[label_col].notna()
    if mask.sum() == 0:
        return {"brier": None, "ece": None, "bins": []}
    probs = df.loc[mask, prob_col].values.astype(float)
    labels = df.loc[mask, label_col].values.astype(int)
    brier = brier_score(probs, labels)
    ece, bins = expected_calibration_error(probs, labels, n_bins=n_bins)
    bins_list = [
        {"bin": i+1, "mean_confidence": float(b[0]) if not np.isnan(b[0]) else None,
         "mean_accuracy": float(b[1]) if not np.isnan(b[1]) else None,
         "fraction": float(b[2])}
        for i,b in enumerate(bins)
    ]
    return {"brier": brier, "ece": ece, "bins": bins_list}
PY
)"

# --- Backtest report generator (reads prediction CSVs and outputs metrics) ---
new_file "stocks/backtesting/generate_backtest_report.py" "$(cat <<'PY'
#!/usr/bin/env python3
import os
import json
import argparse
import pandas as pd
from typing import List
from core.config import load_stocks_config
from stocks.backtesting.recommendation_metrics import (
    generate_actual_recommendation_labels,
    compute_recommendation_accuracy,
    build_calibration_report,
)

def load_preds(results_dir: str, symbol: str) -> pd.DataFrame:
    paths = []
    for model in ["xgb", "lstm", "transformer"]:
        p = os.path.join(results_dir, f"{symbol}_{model}_predictions.csv")
        if os.path.exists(p):
            paths.append((model, p))
    if not paths:
        raise FileNotFoundError(f"No prediction CSVs found in {results_dir} for {symbol}")
    frames = []
    for model, path in paths:
        df = pd.read_csv(path)
        df["model"] = model
        # standardize column names if needed
        # expect: date, symbol, actual_close, actual_direction, pred_close, pred_direction, confidence_score
        frames.append(df)
    return pd.concat(frames, ignore_index=True).sort_values("date")

def add_model_recommendations(df: pd.DataFrame, horizons: List[int], threshold: float) -> pd.DataFrame:
    """
    Derive model_recommendation_t+h from predicted future prices (if available), fallback to 1d + direction.
    Assumes df has 'current_price' or we derive from actual_close as proxy.
    """
    df = df.copy()
    # If current_price not present, use actual_close - one day shift back so it's "current"
    if "current_price" not in df.columns:
        df["current_price"] = df["actual_close"].shift(1)
    for h in horizons:
        pred_col = f"pred_{h}d"
        if pred_col not in df.columns and h == 1 and "pred_close" in df.columns:
            df[pred_col] = df["pred_close"]
        rec_col = f"model_recommendation_t+{h}"
        df[rec_col] = None
        # simple rec from predicted % move
        mask = df["current_price"].notna() & df[pred_col].notna()
        pct = (df.loc[mask, pred_col] - df.loc[mask, "current_price"]) / df.loc[mask, "current_price"]
        df.loc[mask & (pct >= threshold), rec_col] = "Buy"
        df.loc[mask & (pct <= -threshold), rec_col] = "Sell"
        df.loc[mask & (df[rec_col].isna()), rec_col] = "Hold"
    return df

def main():
    ap = argparse.ArgumentParser(description="Generate backtest metrics & calibration reports")
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--results-dir", default=None, help="defaults to <output_dir>/backtests/results")
    ap.add_argument("--horizons", default="1,5,21,63")
    ap.add_argument("--rec-threshold", type=float, default=0.02)
    ap.add_argument("--calib-bins", type=int, default=10)
    args = ap.parse_args()

    cfg = load_stocks_config()
    results_dir = args.results_dir or os.path.join(cfg["output_dir"], "backtests", "results")
    horizons = [int(x) for x in args.horizons.split(",")]

    df = load_preds(results_dir, args.symbol)
    df = add_model_recommendations(df, horizons, threshold=args.rec_threshold)

    # Ground-truth labels from realized prices (uses current_price column)
    df = generate_actual_recommendation_labels(df, price_col="current_price", horizons=horizons, threshold=args.rec_threshold)

    # Per-horizon recommendation accuracy
    acc = compute_recommendation_accuracy(df, horizons=horizons)

    # Calibration on 1-day direction
    calib = {}
    if "confidence_score" in df.columns and "actual_direction" in df.columns:
        calib = build_calibration_report(df, prob_col="confidence_score", label_col="actual_direction", n_bins=args.calib_bins)

    # Save reports
    out_dir = os.path.join(results_dir, "reports")
    os.makedirs(out_dir, exist_ok=True)
    acc_path = os.path.join(out_dir, f"{args.symbol}_recommendation_accuracy.json")
    calib_path = os.path.join(out_dir, f"{args.symbol}_calibration.json")
    df_path = os.path.join(out_dir, f"{args.symbol}_backtest_enriched.csv")

    with open(acc_path, "w") as f:
        json.dump(acc, f, indent=2)
    with open(calib_path, "w") as f:
        json.dump(calib, f, indent=2)
    df.to_csv(df_path, index=False)

    print(f"Saved:\n  {acc_path}\n  {calib_path}\n  {df_path}")

if __name__ == "__main__":
    main()
PY
)"

# --- Runner script (convenience) ---
new_file "scripts/run_backtests.sh" "$(cat <<'SH'
#!/usr/bin/env bash
set -euo pipefail

# Usage:
#   ./scripts/run_backtests.sh SYMBOL
#   ./scripts/run_backtests.sh all
#
# Assumes your pipeline already generated prediction CSVs under
#   stocks/outputs/backtests/results/
# Then this script will generate per-symbol reports using the new evaluator.

SYMBOL="${1:-all}"
HORIZONS="${HORIZONS:-1,5,21,63}"
REC_THR="${REC_THR:-0.02}"
CALIB_BINS="${CALIB_BINS:-10}"

PYBIN="${PYBIN:-python3}"

OUTDIR="$(python3 - <<'PY'
from core.config import load_stocks_config
import os
cfg=load_stocks_config()
print(os.path.join(cfg["output_dir"], "backtests", "results"))
PY
)"

if [[ "$SYMBOL" == "all" ]]; then
  # naive discovery: any *_xgb_predictions.csv present
  SYMBOLS=($(ls "$OUTDIR"/*_xgb_predictions.csv 2>/dev/null | sed -E 's!.*/(.+)_xgb_predictions\.csv!\1!' | sort -u))
else
  SYMBOLS=("$SYMBOL")
fi

if [[ "${#SYMBOLS[@]}" -eq 0 ]]; then
  echo "No symbols found in $OUTDIR. Run your backtests first."
  exit 1
fi

for S in "${SYMBOLS[@]}"; do
  echo "==> Generating report for ${S}"
  $PYBIN stocks/backtesting/generate_backtest_report.py \
    --symbol "$S" \
    --results-dir "$OUTDIR" \
    --horizons "$HORIZONS" \
    --rec-threshold "$REC_THR" \
    --calib-bins "$CALIB_BINS"
done

echo "Done."
SH
)"

echo "Done. New scripts & modules added (no overwrites)."
