#!/usr/bin/env python3
"""
Quarterly walk-forward evaluation:
Train <= quarter end -> Test next quarter (future-only).
Outputs: output/rolling_eval/metrics.csv|json
"""
import os, json, math
import pandas as pd, numpy as np
from typing import List, Tuple, Dict, Any
from core.config import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("offline.quarterly_eval")

try:
    from services.learning.performance_tracker import log_performance
except Exception:
    def log_performance(*args, **kwargs): pass

try:
    import xgboost as xgb
    from sklearn.metrics import accuracy_score, mean_squared_error
    XGB_OK = True
except Exception:
    XGB_OK = False

def _quarters(from_date: str, to_date: str) -> List[pd.Timestamp]:
    # quarter ends
    return list(pd.date_range(from_date, to_date, freq="Q"))

def _windows(from_date: str, to_date: str) -> List[Tuple[str, str, str, str]]:
    qends = _quarters(from_date, to_date)
    wins = []
    for i in range(len(qends)-1):
        train_to = qends[i]
        test_start = train_to + pd.Timedelta(days=1)
        test_end   = qends[i+1]
        wins.append((from_date, str(train_to.date()), str(test_start.date()), str(test_end.date())))
    return wins

def _load_symbol(features_dir: str, sym: str, cfg: dict) -> pd.DataFrame:
    for fn in (f"{sym}_with_sentiment.parquet", f"{sym}_features.parquet"):
        p = os.path.join(features_dir, fn)
        if os.path.exists(p):
            try: return pd.read_parquet(p)
            except: return pd.read_csv(p)
    raise FileNotFoundError(sym)

def _prep(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    price = cfg["price_column"]; dirc = cfg["direction_column"]
    for h in cfg["multi_horizon"]:
        df[f"{price}_t+{h}"] = df[price].shift(-h)
    df[dirc] = (df[f"{price}_t+1"] > df[price]).astype(int)
    return df.dropna().sort_values(cfg["date_column"]).copy()

def _eval_xgb(tr: pd.DataFrame, te: pd.DataFrame, cfg: dict) -> Dict[str, float]:
    if not XGB_OK or len(tr)<50 or len(te)<10: return {}
    price, dirc, date = cfg["price_column"], cfg["direction_column"], cfg["date_column"]
    horizons = cfg["multi_horizon"]
    targets = [f"{price}_t+{h}" for h in horizons]
    Xtr = tr.drop(columns=[date, price, dirc]+targets, errors="ignore"); ytr=tr[dirc]
    Xte = te.drop(columns=[date, price, dirc]+targets, errors="ignore"); yte=te[dirc]
    clf = xgb.XGBClassifier(**cfg.get("xgb_cls_params", {})); clf.fit(Xtr, ytr)
    acc = float(accuracy_score(yte, clf.predict(Xte)))
    out = {"direction_acc": acc}
    for h in horizons:
        y_tr = tr[f"{price}_t+{h}"]; y_te = te[f"{price}_t+{h}"]
        reg = xgb.XGBRegressor(**cfg.get("xgb_reg_params", {})); reg.fit(Xtr, y_tr)
        rmse = math.sqrt(mean_squared_error(y_te, reg.predict(Xte)))
        out[f"{h}d_rmse"] = float(rmse)
    return out

def main():
    cfg = load_stocks_config()
    base = cfg["output_dir"]; feats = os.path.join(base, "features")
    date_col = cfg["date_column"]
    FROM = os.environ.get("ROLL_FROM", "2021-01-01")
    TO   = os.environ.get("ROLL_TO",   "2024-06-01")
    wins = _windows(FROM, TO)
    rows=[]
    for sym in cfg["underlyings"]:
        try:
            df = _prep(_load_symbol(feats, sym, cfg), cfg)
            for (train_start, train_end, test_start, test_end) in wins:
                tr = df[(df[date_col] >= train_start) & (df[date_col] <= train_end)]
                te = df[(df[date_col] >= test_start) & (df[date_col] <= test_end)]
                mt = _eval_xgb(tr, te, cfg)
                if mt:
                    rows.append({"symbol": sym, "model":"xgb",
                                 "train_start": train_start, "train_end": train_end,
                                 "test_start": test_start, "test_end": test_end, **mt})
                    try: log_performance(f"xgb_offline_q_{sym}", 0, {"1d": mt["direction_acc"]})
                    except: pass
        except Exception as e:
            logger.error(f"{sym}: {e}")

    out_csv = os.path.join("output","rolling_eval","metrics.csv")
    out_json= os.path.join("output","rolling_eval","metrics.json")
    pd.DataFrame(rows).to_csv(out_csv, index=False)
    with open(out_json,"w") as f: json.dump(rows,f,indent=2)
    logger.info(f"Wrote quarterly metrics → {out_csv} & {out_json}")

if __name__ == "__main__":
    main()
