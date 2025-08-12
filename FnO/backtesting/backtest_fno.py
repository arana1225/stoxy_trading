# stoxy/fno/backtesting/backtest_fno.py

import pandas as pd
import os
from FnO.models.predict import predict_direction, predict_volatility
from FnO.models.train_strategy import pick_strategy
from core.logging_utils import setup_logging
from core.config import load_fno_config

logger = setup_logging("fno.backtest")

def backtest_fno(underlying, features_path, output_dir, report_path=None):
    """
    Run backtest for a given underlying's features.
    - Saves a summary report to report_path if provided.
    - Logs detailed trade-by-trade results.
    """
    try:
        df = pd.read_parquet(features_path)
        pnl = []
        trades = []

        for idx, row in df.iterrows():
            features = row.drop(labels=["direction", "volatility"], errors="ignore").to_frame().T
            direction_prob = predict_direction(underlying, features, output_dir)
            vol = predict_volatility(underlying, features, output_dir)
            strat = pick_strategy(float(direction_prob[0]), "high" if vol[0] > 0.3 else "low")
            # Example: Improve with realistic PnL calculation
            if strat == "Long Call" and row.get("direction", 0) == 1:
                result = 1
            elif strat == "Long Put" and row.get("direction", 0) == -1:
                result = 1
            else:
                result = -1
            pnl.append(result)
            trades.append({
                "idx": idx,
                "date": row.get("date"),
                "strategy": strat,
                "result": result,
                "direction": row.get("direction"),
                "volatility": row.get("volatility"),
                "direction_prob": float(direction_prob[0]),
                "vol_pred": float(vol[0]),
            })
            logger.debug(f"{underlying} Row {idx}: strat={strat}, result={result}")

        total = sum(pnl)
        logger.info(f"{underlying} Total backtest result: {total}")

        # Save trade-by-trade results
        trades_df = pd.DataFrame(trades)
        trades_file = os.path.join(output_dir, "backtests", f"{underlying}_trades.csv")
        trades_df.to_csv(trades_file, index=False)

        # Save summary report
        if report_path:
            with open(report_path, "w") as f:
                f.write(f"Underlying: {underlying}\n")
                f.write(f"Total backtest result: {total}\n")
                f.write(f"Number of trades: {len(pnl)}\n")
                f.write(f"Win rate: {trades_df['result'].gt(0).mean():.2%}\n")

        return total

    except Exception as e:
        logger.error(f"Backtest failed for {underlying}: {e}")
        return None

def batch_backtest():
    cfg = load_fno_config()
    output_dir = cfg.get("output_dir", "./fno_data")
    backtests_dir = os.path.join(output_dir, "backtests")
    os.makedirs(backtests_dir, exist_ok=True)

    for underlying in cfg["underlyings"]:
        features_path = os.path.join(output_dir, "features", f"{underlying}_features.parquet")
        report_path = os.path.join(backtests_dir, f"{underlying}_backtest_report.txt")
        backtest_fno(underlying, features_path, output_dir, report_path)

if __name__ == "__main__":
    batch_backtest()
