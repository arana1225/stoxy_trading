# scripts/quick_shadow_canary.py
import os
import pandas as pd
import json
import logging
from core.config import load_stocks_config
from scripts.monthly_walkforward_eval import (
    _prep_targets, _load_df,
    _xgb_cv_and_fit, _xgb_cv_and_fit_specialized,  # new specialized
    _xgb_eval,
)

logger = logging.getLogger("quick_shadow")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def monthly_walkforward_windows(all_dates, from_date, to_date, short_train_months=36):
    """
    Generate (train_start, train_end, test_start, test_end, regime) windows.
    Simplified version for shadow canary runs.
    """
    from_date = pd.Timestamp(from_date)
    to_date = pd.Timestamp(to_date)
    all_dates = pd.to_datetime(all_dates)

    windows = []
    # Example: sliding_short regime
    step = pd.offsets.MonthBegin(1)
    tr_start = from_date
    while tr_start < to_date:
        tr_end = tr_start + pd.DateOffset(months=short_train_months) - pd.Timedelta(days=1)
        te_start = tr_end + pd.Timedelta(days=1)
        te_end = te_start + pd.offsets.MonthEnd(1)
        if te_start > to_date:
            break
        windows.append((tr_start, tr_end, te_start, te_end, "sliding_short"))
        tr_start = tr_start + step

    # Anchored long regime
    windows.append((from_date, to_date - pd.Timedelta(days=30), 
                    to_date - pd.Timedelta(days=29), to_date, "anchored_long"))

    return windows


def normalize_naive_dates(series):
    """Convert pandas datetime series to naive (no timezone)."""
    return pd.to_datetime(series).dt.tz_localize(None)


def run_one(symbol: str, mode: str, FROM: str, TO: str, SHORT: int, EMB: int, KF: int):
    cfg = load_stocks_config()
    date_col = cfg["date_column"]
    features_dir = os.path.join(cfg["output_dir"], "features")

    df = _prep_targets(_load_df(features_dir, symbol, cfg), cfg)
    all_dates = normalize_naive_dates(df[date_col])
    wins = monthly_walkforward_windows(all_dates, FROM, TO, short_train_months=SHORT)

    rows = []
    for (tr_start_short, tr_end, te_start, te_end, regime) in wins:
        tr_start_nominal = tr_start_short if regime == "sliding_short" else pd.Timestamp(FROM)
        tr_start, tr_end_eff = max(df[date_col].min(), tr_start_nominal), min(df[date_col].max(), tr_end)
        te_start_emb, te_end_eff = max(tr_end_eff + pd.Timedelta(days=1 + EMB), df[date_col].min()), min(df[date_col].max(), te_end)

        tr = df[(df[date_col] >= tr_start) & (df[date_col] <= tr_end_eff)]
        te = df[(df[date_col] >= te_start_emb) & (df[date_col] <= te_end_eff)]
        if len(tr) < 200 or len(te) < 20:
            continue

        logger.info(f"[{mode}] {symbol} | {regime} | train {tr_start.date()}→{tr_end_eff.date()} | "
                    f"test {te_start_emb.date()}→{te_end_eff.date()} (n_tr={len(tr)}, n_te={len(te)})")

        if mode == "specialized":
            pack = _xgb_cv_and_fit_specialized(tr, cfg, embargo_days=EMB, n_splits=KF)
        else:
            pack = _xgb_cv_and_fit(tr, cfg, embargo_days=EMB, n_splits=KF)

        if not pack:
            continue
        metrics = _xgb_eval(pack, te, cfg)
        if metrics:
            rows.append({
                "symbol": symbol, "model": "xgb", "variant": mode, "regime": regime,
                "train_start": str(tr_start.date()), "train_end": str(tr_end_eff.date()),
                "test_start": str(te_start_emb.date()), "test_end": str(te_end_eff.date()),
                **metrics,
            })
    return rows


def main():
    cfg = load_stocks_config()
    FROM, TO = os.environ.get("FROM", "2021-01-01"), os.environ.get("TO", "2024-06-01")
    SHORT, EMB, KF = int(os.environ.get("SHORT_TRAIN_MONTHS", "36")), int(os.environ.get("EMBARGO_DAYS", "5")), int(os.environ.get("N_SPLITS", "5"))
    SYM = os.environ.get("SYMBOL", cfg["underlyings"][0])  # pick one symbol

    results = []
    for mode in ["multi", "specialized"]:
        rows = run_one(SYM, mode, FROM, TO, SHORT, EMB, KF)
        results.extend(rows)

    out_dir = os.path.join("output", "shadow_canary")
    os.makedirs(out_dir, exist_ok=True)
    pd.DataFrame(results).to_csv(os.path.join(out_dir, "metrics.csv"), index=False)
    with open(os.path.join(out_dir, "metrics.json"), "w") as f:
        json.dump(results, f, indent=2)

    logger.info(f"✅ Canary run complete for {SYM}: {len(results)} rows logged.")


if __name__ == "__main__":
    main()
