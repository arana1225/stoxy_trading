#!/usr/bin/env python3
"""
Stoxy Unified Aggregator
------------------------
Combines evaluation results from all model modes (multi, specialized, LSTM, Transformer, etc.)
into a single consistent long-format leaderboard and winner summary.

✅ Supports both wide-format (1d_rmse) and long-format (horizon=1) inputs.
✅ Automatically detects all model subfolders under output/monthly_walkforward/.
✅ Computes per-horizon leaderboards and multi-vs-specialized winners.
✅ Robust to NaNs/inf, missing columns, and partial modes.
"""

import os
import json
from pathlib import Path

import numpy as np
import pandas as pd

# Optional stats test; if SciPy isn't present, we gracefully skip significance tests
try:
    from scipy.stats import wilcoxon
    HAVE_SCIPY = True
except Exception:
    HAVE_SCIPY = False

# === Paths ===
OUT_DIR = Path("output/monthly_walkforward")
OUT_DIR.mkdir(parents=True, exist_ok=True)
OUT_METRICS = OUT_DIR / "all_metrics.csv"
OUT_JSON = OUT_DIR / "all_metrics.json"
OUT_LEADER = OUT_DIR / "leaderboard.csv"
OUT_LJSON = OUT_DIR / "leaderboard.json"
OUT_WINNER = OUT_DIR / "winner_summary.csv"


# === Helpers ===
def _safe_read_mode(base_dir: Path, mode: str) -> pd.DataFrame:
    path = base_dir / mode / "metrics.csv" if mode else base_dir / "metrics.csv"
    if not path.exists():
        print(f"[WARN] {mode or 'root'}: metrics.csv not found → skipping.")
        return pd.DataFrame()
    try:
        df = pd.read_csv(path)
        df["mode"] = mode or "unknown"
        print(f"[AGG] Loaded {len(df)} rows from {path}")
        return df
    except Exception as e:
        print(f"[WARN] Failed to read {path}: {e}")
        return pd.DataFrame()


def _normalize_wide_to_long(df: pd.DataFrame, mode_name: str) -> pd.DataFrame:
    """
    If dataframe has wide columns like 1d_rmse, flatten to long format.
    Also renames columns to the canonical set used by long mode.
    """
    if df.empty:
        return df

    # Harmonize common column names first
    rename_map = {
        "dir_bal_acc": "bal_acc",  # unify naming
    }
    df = df.rename(columns=rename_map)

    horizons = [1, 5, 21, 63]
    wide_rmse = [f"{h}d_rmse" for h in horizons]
    wide_mape = [f"{h}d_mape" for h in horizons]

    has_wide = any(col in df.columns for col in (wide_rmse + wide_mape))
    if not has_wide:
        # Already long format, ensure required columns exist
        for col in ["symbol", "model", "mode", "horizon", "dir_acc", "bal_acc", "rmse", "mape", "ece", "shuffle_acc"]:
            if col not in df.columns:
                df[col] = np.nan if col not in (
                    "symbol", "model", "mode") else df.get(col, None)
        return df

    long_rows = []
    for _, row in df.iterrows():
        for h in horizons:
            long_rows.append({
                "symbol": row.get("symbol"),
                "model": row.get("model", "xgb"),
                "mode": mode_name,
                "horizon": h,
                "dir_acc": row.get("dir_acc"),
                "bal_acc": row.get("bal_acc"),
                "rmse": row.get(f"{h}d_rmse"),
                "mape": row.get(f"{h}d_mape"),
                "ece": row.get("ece"),
                "shuffle_acc": row.get("shuffle_acc"),
            })
    print(f"[AGG] Converted {mode_name} → long format ({len(long_rows)} rows)")
    return pd.DataFrame(long_rows)


def _collect_all_modes(base_dir: Path) -> list:
    """Detect all subfolders with metrics.csv under output/monthly_walkforward."""
    candidates = []
    for sub in base_dir.iterdir():
        if sub.is_dir() and (sub / "metrics.csv").exists():
            candidates.append(sub.name)
    # Also allow root-level metrics.csv as "unknown"
    if (base_dir / "metrics.csv").exists():
        candidates.append("")
    return sorted(list(set(candidates)))  # unique & sorted for determinism


def _sanitize_metrics(df: pd.DataFrame) -> pd.DataFrame:
    """Replace +/-inf with NaN, then fill NaNs in critical metrics with per-group medians."""
    if df.empty:
        return df

    df = df.copy()
    for col in ["dir_acc", "bal_acc", "rmse", "mape", "ece", "shuffle_acc"]:
        if col in df.columns:
            df[col] = df[col].replace([np.inf, -np.inf], np.nan)

    # Fill NaNs cautiously with group medians by (symbol, mode, horizon)
    for col in ["dir_acc", "bal_acc", "rmse", "mape"]:
        if col in df.columns:
            df[col] = df.groupby(["symbol", "mode", "horizon"], dropna=False)[col] \
                .transform(lambda s: s.fillna(s.median()))
    return df


# === Leaderboard Builder ===
def build_leaderboard(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate metrics per (symbol, model, mode, horizon)."""
    if "horizon" not in df.columns:
        print("⚠️ Missing 'horizon' column — cannot build leaderboard.")
        return pd.DataFrame()
    group_cols = ["symbol", "model", "mode", "horizon"]
    # Ensure required metric columns exist
    metrics = ["dir_acc", "bal_acc", "rmse", "mape", "ece", "shuffle_acc"]
    for m in metrics:
        if m not in df.columns:
            df[m] = np.nan

    agg = df.groupby(group_cols, as_index=False).agg(
        dir_acc=("dir_acc", "mean"),
        bal_acc=("bal_acc", "mean"),
        rmse=("rmse", "mean"),
        mape=("mape", "mean"),
        ece=("ece", "mean"),
        shuffle_acc=("shuffle_acc", "mean"),
    )
    print(f"[AGG] Leaderboard built → {len(agg)} aggregated rows")
    return agg


# === Winner Computation ===
def compute_winners(lb: pd.DataFrame) -> pd.DataFrame:
    """
    Smart winner selection between multi and specialized modes.
    Produces BOTH % improvements and composite score (stability-aware).
    """

    if lb.empty:
        print("⚠️ No leaderboard data to compare.")
        return pd.DataFrame()

    results = []
    horizons = sorted(lb["horizon"].dropna().unique())

    for h in horizons:
        sub = lb[lb["horizon"] == h]
        for (symbol, model) in sub[["symbol", "model"]].drop_duplicates().itertuples(index=False):
            multi_rows = sub[(sub["symbol"] == symbol) &
                             (sub["model"] == model) &
                             (sub["mode"] == "multi")]
            spec_rows = sub[(sub["symbol"] == symbol) &
                            (sub["model"] == model) &
                            (sub["mode"] == "specialized")]

            if multi_rows.empty or spec_rows.empty:
                print(f"⚠️ Skipping {symbol}-{model}-t+{h}: one mode missing.")
                continue

            # --- Core means ---
            multi_rmse_mean = float(multi_rows["rmse"].mean())
            spec_rmse_mean = float(spec_rows["rmse"].mean())
            multi_acc_mean = float(multi_rows["dir_acc"].mean())
            spec_acc_mean = float(spec_rows["dir_acc"].mean())

            # --- Stability (1 - CV)
            def stability(series: pd.Series) -> float:
                arr = series.dropna().values
                if arr.size < 2:
                    return 1.0
                mu = np.mean(arr)
                sd = np.std(arr)
                return float(1 - (sd / (mu + 1e-6)))

            rmse_stab_multi = stability(multi_rows["rmse"])
            rmse_stab_spec = stability(spec_rows["rmse"])

            # --- Normalized composite score
            rmse_min = np.nanmin([multi_rmse_mean, spec_rmse_mean])
            rmse_max = np.nanmax([multi_rmse_mean, spec_rmse_mean])
            acc_min = np.nanmin([multi_acc_mean, spec_acc_mean])
            acc_max = np.nanmax([multi_acc_mean, spec_acc_mean])

            def norm(v, vmin, vmax):
                return float((v - vmin) / (vmax - vmin + 1e-9))

            multi_score = (
                0.5 * norm(multi_acc_mean, acc_min, acc_max)
                + 0.3 * (1 - norm(multi_rmse_mean, rmse_min, rmse_max))
                + 0.2 * rmse_stab_multi
            )
            spec_score = (
                0.5 * norm(spec_acc_mean, acc_min, acc_max)
                + 0.3 * (1 - norm(spec_rmse_mean, rmse_min, rmse_max))
                + 0.2 * rmse_stab_spec
            )
            score_diff = spec_score - multi_score

            # --- % improvements (positive is good for spec)
            rmse_impr = None
            if multi_rmse_mean > 0:
                rmse_impr = (multi_rmse_mean - spec_rmse_mean) / \
                    multi_rmse_mean * 100.0
            acc_diff = (spec_acc_mean - multi_acc_mean) * 100.0

            # --- Statistical validation (if SciPy available)
            p_rmse = p_acc = None
            if HAVE_SCIPY:
                try:
                    # We don't have per-fold paired samples in aggregated lb;
                    # so we skip Wilcoxon unless equal-length paired arrays exist (rare here).
                    pass
                except Exception:
                    p_rmse = p_acc = None

            # --- Decision
            if abs(score_diff) < 0.02:
                winner = "tie"
            else:
                winner = "specialized" if score_diff > 0 else "multi"

            results.append({
                "symbol": symbol,
                "model": model,
                "horizon": h,
                "multi_rmse": round(multi_rmse_mean, 6),
                "spec_rmse": round(spec_rmse_mean, 6),
                "multi_acc": round(multi_acc_mean, 6),
                "spec_acc": round(spec_acc_mean, 6),
                "multi_stability": round(rmse_stab_multi, 6),
                "spec_stability": round(rmse_stab_spec, 6),
                "multi_score": round(multi_score, 6),
                "spec_score": round(spec_score, 6),
                "winner": winner,
                "confidence_%": round(abs(score_diff) * 100.0, 2),
                # explicit % deltas for compatibility with downstream printers
                "rmse_improvement_%": None if rmse_impr is None else round(rmse_impr, 2),
                "acc_diff_%": round(acc_diff, 2),
                "p_rmse": p_rmse,
                "p_acc": p_acc,
            })

    df = pd.DataFrame(results)
    if not df.empty:
        df.to_csv(OUT_WINNER, index=False)
        print("🏁 Smart Winner Summary saved → winner_summary.csv")
    return df


# === Main ===
def main():
    print("\n=== 🚀 Stoxy Aggregator (Unified) ===")
    modes = _collect_all_modes(OUT_DIR)
    print(f"[AGG] Detected modes: {modes}")

    dfs = []
    for mode in modes:
        df = _safe_read_mode(OUT_DIR, mode)
        if df.empty:
            continue
        df_long = _normalize_wide_to_long(df, mode or "unknown")
        dfs.append(df_long)

    if not dfs:
        raise RuntimeError("❌ No valid metrics found in any mode.")

    df_all = pd.concat(dfs, ignore_index=True)

    # Coerce dtypes & sanitize
    if "horizon" in df_all.columns:
        df_all["horizon"] = pd.to_numeric(df_all["horizon"], errors="coerce")
    df_all = _sanitize_metrics(df_all)

    # Persist combined metrics
    df_all.to_csv(OUT_METRICS, index=False)
    try:
        df_all.to_json(OUT_JSON, orient="records", indent=2)
    except Exception:
        # Fallback if there are non-JSON-serializable types
        df_all.convert_dtypes().to_json(OUT_JSON, orient="records", indent=2)
    print(f"[SAVE] Combined metrics → {OUT_METRICS}")

    # Leaderboard
    lb = build_leaderboard(df_all)
    lb.to_csv(OUT_LEADER, index=False)
    try:
        lb.to_json(OUT_LJSON, orient="records", indent=2)
    except Exception:
        lb.convert_dtypes().to_json(OUT_LJSON, orient="records", indent=2)
    print(f"[SAVE] Leaderboard → {OUT_LEADER}")

    # Winner summary (multi vs specialized)
    winners = compute_winners(lb)

    print("\n=== 🧠 Mode Comparison Summary ===")
    if not winners.empty:
        safe_cols = [c for c in [
            "symbol", "model", "horizon", "winner",
            "rmse_improvement_%", "acc_diff_%",
            "multi_rmse", "spec_rmse", "multi_acc", "spec_acc",
            "multi_score", "spec_score", "confidence_%"
        ] if c in winners.columns]
        print(winners[safe_cols].to_string(
            index=False, float_format=lambda x: f"{x:.2f}"))
        print(f"[AGG] Displayed columns: {safe_cols}")
    else:
        print("⚠️ No winners computed (likely missing one mode).")


if __name__ == "__main__":
    main()
