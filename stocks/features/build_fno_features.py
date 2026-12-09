import os
from pathlib import Path

import numpy as np
import pandas as pd

from core.config import load_stocks_config
from core.logging_utils import setup_logging

logger = setup_logging("stocks.features.fno")


def _normalize_date_series(series: pd.Series) -> pd.Series:
    series = pd.to_datetime(series, errors="coerce")
    tz = getattr(series.dt, "tz", None)
    if tz is not None:
        series = series.dt.tz_convert(None)
    return series.dt.normalize().astype("datetime64[ns]")


def _option_side(series: pd.Series) -> pd.Series:
    text = series.astype(str).str.upper()
    result = pd.Series("UNKNOWN", index=series.index, dtype="object")
    result[text.str.endswith("CE") | text.str.contains(" CALL")] = "CALL"
    result[text.str.endswith("PE") | text.str.contains(" PUT")] = "PUT"
    return result


def _snapshot_date(path: Path) -> pd.Timestamp:
    return pd.Timestamp(path.stat().st_mtime, unit="s").normalize()


def _build_underlying_snapshot(path: Path, underlying: str) -> dict | None:
    try:
        df = pd.read_parquet(path)
    except Exception as exc:
        logger.warning("%s: failed to read FnO chain %s: %s",
                       underlying, path.name, exc)
        return None
    if df.empty:
        return None

    if "tradingsymbol" in df.columns:
        side = _option_side(df["tradingsymbol"])
    else:
        side = _option_side(df.get("option_type", pd.Series(dtype="object")))
    df = df.copy()
    df["side"] = side
    df["oi"] = pd.to_numeric(df.get("oi"), errors="coerce")
    df["iv"] = pd.to_numeric(df.get("iv"), errors="coerce")
    df["delta"] = pd.to_numeric(df.get("delta"), errors="coerce")
    df["vega"] = pd.to_numeric(df.get("vega"), errors="coerce")
    df["theta"] = pd.to_numeric(df.get("theta"), errors="coerce")

    calls = df[df["side"] == "CALL"]
    puts = df[df["side"] == "PUT"]
    total_call_oi = float(calls["oi"].sum()) if not calls.empty else 0.0
    total_put_oi = float(puts["oi"].sum()) if not puts.empty else 0.0
    pcr = total_put_oi / total_call_oi if total_call_oi > 0 else np.nan
    call_iv = float(calls["iv"].mean()) if not calls.empty else np.nan
    put_iv = float(puts["iv"].mean()) if not puts.empty else np.nan

    return {
        "date": _snapshot_date(path),
        "ticker": underlying,
        "fno_total_call_oi": total_call_oi,
        "fno_total_put_oi": total_put_oi,
        "fno_put_call_ratio": pcr,
        "fno_call_iv_mean": call_iv,
        "fno_put_iv_mean": put_iv,
        "fno_iv_skew": put_iv - call_iv if not np.isnan(put_iv) and not np.isnan(call_iv) else np.nan,
        "fno_delta_mean": float(df["delta"].mean()) if "delta" in df.columns else np.nan,
        "fno_vega_mean": float(df["vega"].mean()) if "vega" in df.columns else np.nan,
        "fno_theta_mean": float(df["theta"].mean()) if "theta" in df.columns else np.nan,
        "fno_contract_count": float(len(df)),
    }


def build_fno_features():
    cfg = load_stocks_config()
    fno_cfg = cfg.get("fno_features", {})
    if not fno_cfg.get("enabled", True):
        logger.info("FnO-derived stock features disabled in config.")
        return

    base_dir = cfg["output_dir"]
    features_dir = os.path.join(base_dir, "features")
    out_dir = os.path.join(base_dir, "fno")
    os.makedirs(out_dir, exist_ok=True)

    input_candidates = [
        Path(fno_cfg.get("input_dir", "FnO/outputs/option_chains")),
        Path("fno/outputs/option_chains"),
        Path("FnO/outputs/option_chains"),
    ]
    input_dir = next(
        (path for path in input_candidates if path.exists()), input_candidates[0])
    tolerance_days = int(fno_cfg.get("merge_tolerance_days", 7))
    if not input_dir.exists():
        logger.warning("FnO option-chain directory missing: %s", input_dir)
        return

    for ticker in cfg.get("underlyings", []):
        feature_path = os.path.join(features_dir, f"{ticker}_features.parquet")
        if not os.path.exists(feature_path):
            continue

        chain_paths = sorted(input_dir.glob(
            f"{ticker}_option_chain_*.parquet"))
        snapshots = [row for path in chain_paths if (
            row := _build_underlying_snapshot(path, ticker)) is not None]
        if not snapshots:
            logger.info(
                "%s: no FnO snapshots found for stock feature merge.", ticker)
            continue

        fno_df = pd.DataFrame(snapshots).sort_values("date")
        fno_df.to_parquet(os.path.join(
            out_dir, f"{ticker}_fno_features.parquet"), index=False)

        features_df = pd.read_parquet(feature_path)
        features_df["date"] = _normalize_date_series(features_df["date"])
        features_df = features_df.sort_values("date")
        merged_df = pd.merge_asof(
            features_df,
            fno_df.sort_values("date"),
            on="date",
            direction="backward",
            tolerance=pd.Timedelta(days=tolerance_days),
        )

        fno_columns = [
            column for column in merged_df.columns if column.startswith("fno_")]
        for column in fno_columns:
            merged_df[column] = merged_df[column].fillna(0.0)
        merged_df["fno_feature_coverage"] = merged_df[fno_columns].notna().mean(
            axis=1) if fno_columns else 0.0
        merged_df.to_parquet(feature_path, index=False)
        logger.info(
            "%s: FnO-derived features merged into stock features.", ticker)


if __name__ == "__main__":
    build_fno_features()
