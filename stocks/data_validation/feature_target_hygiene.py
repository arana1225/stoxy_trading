import datetime as dt
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


CORE_COLUMNS = {
    "date",
    "Date",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "Ticker",
    "ticker",
}


def _normalize_date_series(series: pd.Series) -> pd.Series:
    dates = pd.to_datetime(series, errors="coerce")
    tz = getattr(dates.dt, "tz", None)
    if tz is not None:
        dates = dates.dt.tz_convert(None)
    return dates.dt.normalize().astype("datetime64[ns]")


def _is_core_column(column: str, date_col: str, price_col: str, ticker_columns: list[str]) -> bool:
    return column in CORE_COLUMNS or column in {date_col, price_col, *ticker_columns}


def _neutral_fill_value(column: str) -> float | None:
    lower = column.lower()
    if lower == "split_ratio":
        return 1.0
    if any(token in lower for token in ["flag", "count", "event", "days_since"]):
        return 0.0
    if any(token in lower for token in ["score", "confidence", "spread", "ratio", "coverage"]):
        return 0.0
    if lower == "fundamentals_age_days":
        return 0.0
    return None


def sanitize_feature_file(
    feature_path: str | Path,
    *,
    date_col: str,
    price_col: str,
    ticker_columns: list[str] | None = None,
) -> dict[str, Any]:
    """Repair safe feature issues in one feature parquet file before training."""
    ticker_columns = ticker_columns or ["Ticker", "ticker"]
    path = Path(feature_path)
    df = pd.read_parquet(path)
    original_columns = list(df.columns)

    if date_col not in df.columns:
        raise ValueError(f"{path.name}: missing required date column '{date_col}'")
    if price_col not in df.columns:
        raise ValueError(f"{path.name}: missing required price column '{price_col}'")

    df[date_col] = _normalize_date_series(df[date_col])
    df = df.dropna(subset=[date_col]).sort_values(date_col).reset_index(drop=True)

    price = pd.to_numeric(df[price_col], errors="coerce")
    if not np.isfinite(price.to_numpy(dtype=float)).all():
        raise ValueError(f"{path.name}: non-finite core price column '{price_col}'")

    numeric_columns = df.select_dtypes(include=["number"]).columns.tolist()
    nonfinite_before = 0
    for column in numeric_columns:
        values = pd.to_numeric(df[column], errors="coerce")
        nonfinite_before += int((~np.isfinite(values.to_numpy(dtype=float))).sum())
        df[column] = values.replace([np.inf, -np.inf], np.nan)

    if "fundamentals_age_days" in df.columns:
        age = pd.to_numeric(df["fundamentals_age_days"], errors="coerce")
        df["fundamentals_age_days"] = age.mask(age < 0, np.nan)

    dropped_all_null: list[str] = []
    for column in list(df.select_dtypes(include=["number"]).columns):
        if _is_core_column(column, date_col, price_col, ticker_columns):
            continue
        if df[column].isna().all():
            dropped_all_null.append(column)
            df = df.drop(columns=[column])

    filled_columns: dict[str, int] = {}
    for column in list(df.select_dtypes(include=["number"]).columns):
        if _is_core_column(column, date_col, price_col, ticker_columns):
            continue
        before = int(df[column].isna().sum())
        if before == 0:
            continue
        fill_value = _neutral_fill_value(column)
        if fill_value is not None:
            df[column] = df[column].fillna(fill_value)
        else:
            rolling_median = df[column].expanding(min_periods=1).median().shift(1)
            fallback = df[column].median()
            if pd.isna(fallback):
                fallback = 0.0
            df[column] = df[column].fillna(rolling_median).fillna(fallback)
        filled_columns[column] = before

    dropped_constant: list[str] = []
    for column in list(df.select_dtypes(include=["number"]).columns):
        if _is_core_column(column, date_col, price_col, ticker_columns):
            continue
        if df[column].nunique(dropna=False) <= 1:
            dropped_constant.append(column)
            df = df.drop(columns=[column])

    numeric_after = df.drop(
        columns=[date_col, price_col, *ticker_columns],
        errors="ignore",
    ).select_dtypes(include=["number"])
    if not numeric_after.empty:
        arr = numeric_after.to_numpy(dtype=float, copy=False)
        if not np.isfinite(arr).all():
            raise ValueError(f"{path.name}: non-finite training features remain after hygiene")

    df.to_parquet(path, index=False)
    return {
        "path": str(path),
        "symbol": path.name.replace("_features.parquet", ""),
        "rows": int(len(df)),
        "columns_before": len(original_columns),
        "columns_after": int(len(df.columns)),
        "nonfinite_cells_before": int(nonfinite_before),
        "filled_columns": filled_columns,
        "dropped_all_null_columns": dropped_all_null,
        "dropped_constant_columns": dropped_constant,
        "training_feature_columns": numeric_after.columns.tolist(),
    }


def _split_class_counts(y: pd.Series) -> dict[str, int]:
    return {"zeros": int((y == 0).sum()), "ones": int((y == 1).sum())}


def _time_split_indices(n_rows: int) -> tuple[slice, slice, slice]:
    train_end = int(0.70 * n_rows)
    val_end = train_end + int(0.15 * n_rows)
    return slice(0, train_end), slice(train_end, val_end), slice(val_end, n_rows)


def diagnose_targets(
    df: pd.DataFrame,
    *,
    horizons: list[int],
    date_col: str,
    price_col: str,
    min_samples: int = 100,
    imbalance_warn_ratio: float = 0.8,
) -> dict[str, dict[str, Any]]:
    clean = df.copy()
    clean[date_col] = _normalize_date_series(clean[date_col])
    clean = clean.dropna(subset=[date_col]).sort_values(date_col).reset_index(drop=True)
    close = pd.to_numeric(clean[price_col], errors="coerce")
    report: dict[str, dict[str, Any]] = {}

    for horizon in horizons:
        future = close.shift(-int(horizon))
        valid = close.notna() & future.notna()
        if not np.isfinite(close[valid].to_numpy(dtype=float)).all():
            report[str(horizon)] = {"status": "skip", "reason": "target_nonfinite"}
            continue

        target = (future[valid] > close[valid]).astype(int).reset_index(drop=True)
        n_samples = int(len(target))
        if n_samples < min_samples:
            report[str(horizon)] = {
                "status": "skip",
                "reason": "insufficient_target_samples",
                "n_samples": n_samples,
            }
            continue

        train_slice, val_slice, test_slice = _time_split_indices(n_samples)
        split_targets = {
            "train": target.iloc[train_slice],
            "validation": target.iloc[val_slice],
            "test": target.iloc[test_slice],
        }
        split_counts = {name: _split_class_counts(values) for name, values in split_targets.items()}
        one_class_split = [
            name for name, values in split_targets.items()
            if values.nunique(dropna=False) < 2
        ]
        if one_class_split:
            report[str(horizon)] = {
                "status": "skip",
                "reason": "target_one_class_split",
                "n_samples": n_samples,
                "split_counts": split_counts,
                "one_class_splits": one_class_split,
            }
            continue

        up_ratio = float(target.mean())
        majority_ratio = max(up_ratio, 1.0 - up_ratio)
        train_counts = split_counts["train"]
        train_scale_pos_weight = (
            train_counts["zeros"] / train_counts["ones"]
            if train_counts["ones"] > 0 and train_counts["zeros"] > 0
            else 1.0
        )
        status = "warn" if majority_ratio >= imbalance_warn_ratio else "trainable"
        report[str(horizon)] = {
            "status": status,
            "reason": "class_imbalance" if status == "warn" else "ok",
            "n_samples": n_samples,
            "up_ratio": up_ratio,
            "majority_ratio": majority_ratio,
            "baseline_up_acc": up_ratio,
            "baseline_down_acc": 1.0 - up_ratio,
            "split_counts": split_counts,
            "train_scale_pos_weight": float(train_scale_pos_weight),
        }

    return report


def run_feature_target_hygiene(features_dir: str | Path, cfg: dict) -> dict[str, Any]:
    features_path = Path(features_dir)
    horizons = [int(h) for h in cfg["multi_horizon"]]
    date_col = cfg["date_column"]
    price_col = cfg["price_column"]
    ticker_columns = [cfg.get("ticker_column", "Ticker"), "ticker"]
    files = sorted(features_path.glob("*_features.parquet"))
    report = {
        "generated_at": dt.datetime.now().isoformat(),
        "checked_files": 0,
        "files": [],
    }

    for path in files:
        feature_report = sanitize_feature_file(
            path,
            date_col=date_col,
            price_col=price_col,
            ticker_columns=ticker_columns,
        )
        df = pd.read_parquet(path)
        feature_report["targets"] = diagnose_targets(
            df,
            horizons=horizons,
            date_col=date_col,
            price_col=price_col,
        )
        report["checked_files"] += 1
        report["files"].append(feature_report)

    logs_dir = Path(cfg["output_dir"]) / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    timestamp = dt.datetime.now().strftime("%Y%m%dT%H%M%S")
    latest_path = logs_dir / "feature_target_health_latest.json"
    timestamp_path = logs_dir / f"feature_target_health_{timestamp}.json"
    for output_path in [latest_path, timestamp_path]:
        with open(output_path, "w") as handle:
            json.dump(report, handle, indent=2, default=str)
    return report


def load_feature_target_health(cfg: dict) -> dict[str, Any]:
    path = Path(cfg["output_dir"]) / "logs" / "feature_target_health_latest.json"
    if not path.exists():
        return {}
    with open(path) as handle:
        return json.load(handle)
