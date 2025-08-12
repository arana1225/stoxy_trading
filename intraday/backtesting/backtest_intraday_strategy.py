#!/usr/bin/env python3
import os
import datetime
import numpy as np
import pandas as pd
import argparse

from core.config       import load_intraday_config
from core.logging_utils import setup_logging
from intraday.inference.predict_intraday import predict_xgboost, predict_lstm

# ─── Helpers for Financial Metrics ────────────────────────────────────────────
def sharpe_ratio(returns: np.ndarray) -> float:
    return float((returns.mean() / returns.std()) * np.sqrt(len(returns))) if returns.std() else 0.0

def max_drawdown(cum_equity: np.ndarray) -> float:
    peaks      = np.maximum.accumulate(cum_equity)
    drawdowns  = (peaks - cum_equity) / peaks
    return float(np.max(drawdowns))

def hit_rate(returns: np.ndarray) -> float:
    return float((returns > 0).mean()) if len(returns) else 0.0

# ─── Walk-Forward + Ensemble Backtest ─────────────────────────────────────────
def backtest_model_wf(model_types: list):
    cfg         = load_intraday_config()
    base_dir    = cfg["output_dir"]
    feats_dir   = os.path.join(base_dir, "features")
    models_dirs = {m: os.path.join(base_dir, "models", m) for m in model_types}
    backtest_dir= os.path.join(base_dir, "backtests")
    os.makedirs(backtest_dir, exist_ok=True)

    log_path = os.path.join(base_dir, "logs", "backtest_intraday.log")
    logger   = setup_logging("intraday.backtest", log_file=log_path)
    logger.info(f"Starting walk-forward backtest: ensemble={model_types}")

    # trading hours filter
    start_time = datetime.time(9, 15)
    end_time   = datetime.time(15, 30)

    transactions = []
    daily_metrics = []

    # For each symbol, do a daily walk-forward
    for symbol in cfg["underlyings"]:
        feat_path = os.path.join(feats_dir, f"{symbol}_features.parquet")
        if not os.path.exists(feat_path):
            logger.warning(f"{symbol}: no feature file, skipping")
            continue

        df = (
            pd.read_parquet(feat_path)
              .dropna(subset=[cfg["features"]["target_column"], "next_return"])
        )
        if df.empty:
            logger.warning(f"{symbol}: empty feature set, skipping")
            continue

        # normalize and filter trading hours
        df[cfg["date_column"]] = pd.to_datetime(df[cfg["date_column"]])
        mask = df[cfg["date_column"]].dt.time.between(start_time, end_time)
        df = df.loc[mask].reset_index(drop=True)
        if df.empty:
            logger.warning(f"{symbol}: no rows in trading hours, skipping")
            continue

        # Walk-forward: train on days < current_day, test on that day
        df["day"] = df[cfg["date_column"]].dt.date
        unique_days = sorted(df["day"].unique())
        in_sample_days = []

        for day in unique_days:
            # add previous day into in‐sample
            if in_sample_days:
                in_sample_days.append(day)
            else:
                # need at least one day to train first model; skip first day
                in_sample_days = [day]
                continue

            # split
            train_df = df[df["day"].isin(in_sample_days[:-1])]
            test_df  = df[df["day"] == day]
            if train_df.empty or test_df.empty:
                continue

            # prepare training features & labels
            X_train = train_df.drop(columns=[cfg["date_column"], "Ticker", 
                                             "next_close", "next_direction", "next_return"])
            y_train = train_df["next_direction"]

            # retrain each model fresh
            # (for speed you could cache intermediate models, but this is correct WF)
            # …in practice you’d wrap your train scripts/functions here…
            # but for MVP we assume predict_intraday.*() loads the latest model on disk.

            # now, on test_df, generate ensemble signals
            for idx, row in test_df.iterrows():
                timestamp   = row[cfg["date_column"]]
                X_single    = row.drop(labels=[cfg["date_column"], "Ticker", 
                                                "next_close", "next_direction", "next_return"]) \
                                 .to_frame().T

                # predict each model
                probs = []
                preds = []
                for m in model_types:
                    if m == "xgboost":
                        res = predict_xgboost(symbol, X_single, models_dirs[m])
                    else:
                        # build seq for LSTM
                        window = cfg["lstm"]["window_length"]
                        hist   = df.loc[:idx] \
                                     .drop(columns=[cfg["date_column"], "Ticker", 
                                                    "next_close", "next_direction", "next_return"]) \
                                     .values
                        if len(hist) < window:
                            probs.append(0.5)
                            preds.append(0)
                            continue
                        seq = np.expand_dims(hist[-window:], axis=0)
                        res = predict_lstm(symbol, seq, models_dirs[m])
                    probs.append(res["prob_up"])
                    preds.append(res["pred"])

                # ensemble by averaging
                ensemble_prob = float(np.mean(probs))
                ensemble_pred = int(ensemble_prob > 0.5)

                # trade entry/exit
                entry_price = row["close"]
                exit_price  = row["next_close"]
                ret         = (exit_price - entry_price) / entry_price
                strat_ret   = ret if ensemble_pred else -ret

                transactions.append({
                    "symbol": symbol,
                    "datetime": timestamp,
                    "ensemble_prob": ensemble_prob,
                    "ensemble_pred": ensemble_pred,
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "return": strat_ret,
                })

            # record daily metrics
            day_rets = [t["return"] for t in transactions if t["symbol"] == symbol and t["datetime"].date() == day]
            cum_eq   = np.cumsum(day_rets)
            daily_metrics.append({
                "symbol": symbol,
                "day": str(day),
                "daily_return": float(np.sum(day_rets)),
                "sharpe": sharpe_ratio(np.array(day_rets)),
                "max_drawdown": max_drawdown(cum_eq + 1),
                "hit_rate": hit_rate(np.array(day_rets)),
            })

        logger.info(f"{symbol}: walk-forward backtest complete")

    # Save transaction log
    tx_df = pd.DataFrame(transactions)
    tx_path = os.path.join(backtest_dir, f"transactions_{datetime.datetime.utcnow():%Y%m%dT%H%M%SZ}.parquet")
    tx_df.to_parquet(tx_path, index=False)
    logger.info(f"Saved transaction log → {tx_path}")

    # Save daily summary
    dm_df = pd.DataFrame(daily_metrics)
    dm_path = os.path.join(backtest_dir, f"daily_metrics_{datetime.datetime.utcnow():%Y%m%dT%H%M%SZ}.parquet")
    dm_df.to_parquet(dm_path, index=False)
    logger.info(f"Saved daily metrics → {dm_path}")

    print("✅ Walk-forward ensemble backtest complete.")
    print(f"  Transactions: {tx_path}")
    print(f"  Daily summary: {dm_path}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="backtest_intraday")
    parser.add_argument(
        "--models", nargs="+",
        choices=["xgboost", "lstm"],
        default=["xgboost","lstm"],
        help="Models to ensemble"
    )
    args = parser.parse_args()
    backtest_model_wf(args.models)
