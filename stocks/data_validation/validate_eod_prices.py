import os
from pathlib import Path

import numpy as np
import pandas as pd

from core.config import load_stocks_config, get_universe
from core.logging_utils import setup_logging

logger = setup_logging("stocks.validate_eod_prices")


def _column_map(df: pd.DataFrame) -> dict[str, str]:
    return {column.lower(): column for column in df.columns}


def _zerodha_ohlcv_quality(path: str, cfg: dict) -> dict:
    try:
        df = pd.read_parquet(path)
    except Exception as exc:
        return {
            "rows": 0,
            "date": None,
            "close": None,
            "issues": f"read_error:{exc}",
        }

    if df.empty:
        return {"rows": 0, "date": None, "close": None, "issues": "empty_file"}

    columns = _column_map(df)
    required = ["date", "open", "high", "low", "close", "volume"]
    missing = [column for column in required if column not in columns]
    if missing:
        return {
            "rows": int(len(df)),
            "date": None,
            "close": None,
            "issues": "missing_columns:" + ",".join(missing),
        }

    date_col = columns["date"]
    open_col = columns["open"]
    high_col = columns["high"]
    low_col = columns["low"]
    close_col = columns["close"]
    volume_col = columns["volume"]

    clean = df.copy()
    clean[date_col] = pd.to_datetime(clean[date_col], errors="coerce").dt.tz_localize(None)
    for column in [open_col, high_col, low_col, close_col, volume_col]:
        clean[column] = pd.to_numeric(clean[column], errors="coerce")

    issues: list[str] = []
    if clean[date_col].isna().any():
        issues.append("invalid_dates")
    if clean[date_col].duplicated().any():
        issues.append("duplicate_dates")

    ohlc = clean[[open_col, high_col, low_col, close_col]]
    if ohlc.isna().any().any() or clean[volume_col].isna().any():
        issues.append("missing_ohlcv_values")
    if not np.isfinite(ohlc.to_numpy(dtype=float, copy=False)).all():
        issues.append("nonfinite_ohlc")
    if not np.isfinite(clean[volume_col].to_numpy(dtype=float, copy=False)).all():
        issues.append("nonfinite_volume")
    if (ohlc <= 0).any().any():
        issues.append("nonpositive_ohlc")
    if (clean[volume_col] < 0).any():
        issues.append("negative_volume")
    if (clean[high_col] < clean[[open_col, low_col, close_col]].max(axis=1)).any():
        issues.append("high_below_ohlc")
    if (clean[low_col] > clean[[open_col, high_col, close_col]].min(axis=1)).any():
        issues.append("low_above_ohlc")

    max_jump_pct = float(cfg.get("price_validation", {}).get("max_abs_close_return_pct", 50.0))
    close_returns = clean.sort_values(date_col)[close_col].pct_change().abs() * 100.0
    if (close_returns > max_jump_pct).any():
        issues.append("suspicious_close_jump")

    valid_latest = clean.dropna(subset=[date_col]).sort_values(date_col)
    if valid_latest.empty:
        latest_date = None
        latest_close = None
    else:
        latest = valid_latest.iloc[-1]
        latest_date = pd.Timestamp(latest[date_col]).normalize()
        latest_close = float(latest[close_col]) if pd.notna(latest[close_col]) else None

    return {
        "rows": int(len(clean)),
        "date": latest_date,
        "close": latest_close,
        "issues": ",".join(issues),
    }


def _resolve_report_dir(cfg: dict, validation_cfg: dict) -> Path:
    output_dir = Path(cfg["output_dir"])
    configured = validation_cfg.get("report_dir")
    if not configured:
        return output_dir / "validation"

    report_dir = Path(os.path.expandvars(os.path.expanduser(str(configured))))
    if report_dir.is_absolute():
        return report_dir

    # Backward compatibility for older configs copied into temp smoke runs.
    # Treat price_validation.report_dir as output_dir-relative unless absolute.
    if report_dir.parts[:2] == ("stocks", "outputs"):
        tail = Path(*report_dir.parts[2:]) if len(report_dir.parts) > 2 else Path("validation")
        return output_dir / tail

    return output_dir / report_dir


def validate_eod_prices(cfg: dict | None = None) -> pd.DataFrame:
    if cfg is None:
        cfg = load_stocks_config()
    validation_cfg = cfg.get("price_validation", {})
    if not validation_cfg.get("enabled", True):
        logger.info("Price validation disabled in config.")
        return pd.DataFrame()

    ohlcv_dir = os.path.join(cfg["output_dir"], "ohlcv_raw")
    report_dir = _resolve_report_dir(cfg, validation_cfg)
    os.makedirs(report_dir, exist_ok=True)

    rows = []
    for ticker in get_universe(cfg):
        path = os.path.join(ohlcv_dir, f"{ticker}_ohlcv.parquet")
        if not os.path.exists(path):
            rows.append({
                "ticker": ticker,
                "date": None,
                "source": "zerodha",
                "close": None,
                "rows": 0,
                "issues": "missing_file",
                "flagged": True,
                "status": "flagged",
            })
            continue
        quality = _zerodha_ohlcv_quality(path, cfg)
        issues = quality["issues"]
        flagged = bool(issues)
        rows.append({
            "ticker": ticker,
            "date": quality["date"],
            "source": "zerodha",
            "close": quality["close"],
            "rows": quality["rows"],
            "issues": issues,
            "flagged": flagged,
            "status": "flagged" if flagged else "ok",
        })

    report = pd.DataFrame(rows)
    timestamp = pd.Timestamp.utcnow().strftime("%Y%m%dT%H%M%SZ")
    report_path = os.path.join(
        report_dir, f"eod_price_validation_{timestamp}.csv")
    report.to_csv(report_path, index=False)
    report.attrs["report_path"] = str(report_path)
    report.attrs["report_dir"] = str(report_dir)
    logger.info("EOD price validation saved to %s", report_path)
    return report


def enforce_eod_price_validation(report: pd.DataFrame, cfg: dict) -> None:
    validation_cfg = cfg.get("price_validation", {})
    if not validation_cfg.get("enabled", True):
        return

    if report.empty:
        if validation_cfg.get("fail_on_empty_report", True):
            raise RuntimeError("EOD price validation produced no rows")
        return

    fail_on_flagged = validation_cfg.get("fail_on_flagged", True)
    flagged = report.get("flagged", pd.Series(False, index=report.index)).fillna(False).astype(bool)
    flagged_count = int(flagged.sum())
    if fail_on_flagged and flagged_count:
        tickers = ", ".join(report.loc[flagged, "ticker"].astype(str).head(10))
        raise RuntimeError(
            f"EOD price validation found {flagged_count} flagged EOD price validation issues: {tickers}"
        )


if __name__ == "__main__":
    validate_eod_prices()
