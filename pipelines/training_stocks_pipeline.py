#!/usr/bin/env python3
# File: stoxy-model-training/pipelines/training_stocks_pipeline.py

"""
Stoxy Training Pipeline
-----------------------

Purpose:
- Rebuild the stock training feature set from stored OHLCV
- Merge the non-price enrichment layers
- Train ML models from the rebuilt dataset

Important:
- This pipeline is NOT used for daily inference
- Features are rebuilt from scratch for training integrity
"""

import os
import sys
import json
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# -------------------------------------------------
# Helpers
# -------------------------------------------------

def ensure_dirs(base_dir: str):
    for sub in [
        "ohlcv_raw",
        "fundamentals",
        "corporate_actions/dividends",
        "corporate_actions/splits",
        "insider_transactions",
        "news_sentiment",
        "fno",
        "features",
        "models",
        "backtests",
        "logs",
        "validation",
    ]:
        os.makedirs(os.path.join(base_dir, sub), exist_ok=True)


def clear_feature_store(features_dir: str, logger):
    if not os.path.exists(features_dir):
        return

    if "features" not in features_dir:
        raise RuntimeError("Safety check failed: invalid feature directory")

    files = os.listdir(features_dir)

    if not files:
        return

    logger.info("Clearing existing feature files")

    for f in files:
        path = os.path.join(features_dir, f)
        if os.path.isfile(path):
            os.remove(path)

    logger.info("Feature store cleared")


def clear_models(models_dir: str, logger):
    if not os.path.exists(models_dir):
        return

    files = os.listdir(models_dir)

    if not files:
        return

    logger.info("Clearing old models")

    for f in files:
        path = os.path.join(models_dir, f)
        if os.path.isfile(path):
            os.remove(path)

    logger.info("Model directory cleared")


def assert_nonempty(path, kind, logger):
    files = [f for f in os.listdir(path) if f.endswith(kind)]

    if not files:
        logger.error(f"No {kind} files found in {path}")
        sys.exit(1)

    logger.info(f"Found {len(files)} {kind} files in {path}")


def enforce_training_readiness(cfg: dict, readiness_report: dict, logger):
    domains = readiness_report.get("domains", {})
    required_domains = cfg.get("training_guardrails", {}).get(
        "required_ready_domains"
    )
    if not required_domains:
        required_domains = list(domains.keys())

    blockers = []
    for domain in required_domains:
        status = domains.get(domain)
        if status is None:
            blockers.append(f"{domain}: readiness report missing")
            continue
        if not status.get("ready_for_weekend_training", False):
            blockers.append(
                f"{domain}: latest_age_days={status.get('latest_age_days')} max_age_days={status.get('max_age_days')}"
            )

    if blockers:
        raise RuntimeError(
            "Training readiness failed: " + "; ".join(blockers)
        )

    logger.info(
        "Training readiness passed for domains: %s",
        ", ".join(required_domains),
    )


def pre_train_sanity_check(cfg: dict, logger):
    from stocks.data_ingestion.refresh_policy import build_weekly_readiness_report
    from stocks.data_ingestion.source_readiness import ensure_source_readiness
    from stocks.data_ingestion.fetch_stocks_ohlcv import batch_fetch_ohlcv
    from stocks.data_ingestion.fetch_corporate_actions import batch_fetch_corp_actions
    from stocks.data_ingestion.fetch_fundamentals import batch_fetch_fundamentals
    from stocks.data_ingestion.fetch_insider_transactions import batch_fetch_insider_transactions
    from stocks.data_ingestion.fetch_news_sentiment import batch_fetch_news_sentiment
    from stocks.data_validation.validate_eod_prices import (
        enforce_eod_price_validation,
        validate_eod_prices,
    )

    base_dir = cfg["output_dir"]
    ensure_dirs(base_dir)

    logger.info("Pre-training sanity check: verifying data source readiness")
    source_report = ensure_source_readiness(cfg, logger)

    def log_readiness_report(report: dict):
        for domain, status in report.get("domains", {}).items():
            logger.info(
                "Ready check | %s | file_count=%s | latest_age_days=%s | ready=%s",
                domain,
                status.get("file_count"),
                f"{status.get('latest_age_days'):.2f}" if status.get(
                    "latest_age_days") is not None else "n/a",
                status.get("ready_for_weekend_training"),
            )

    logger.info(
        "Pre-training sanity check: verifying raw data freshness and file counts")
    readiness_report = build_weekly_readiness_report(cfg)
    log_readiness_report(readiness_report)

    stale_domains = [
        domain for domain, status in readiness_report.get("domains", {}).items()
        if not status.get("ready_for_weekend_training", False)
    ]
    if stale_domains:
        logger.info(
            "Found stale domains, refreshing data as needed: %s",
            ", ".join(stale_domains),
        )
    for domain in stale_domains:
        if domain == "ohlcv_raw":
            logger.info("Refreshing OHLCV raw data")
            batch_fetch_ohlcv(cfg)
        elif domain == "corporate_actions":
            logger.info("Refreshing corporate actions data")
            batch_fetch_corp_actions(cfg)
        elif domain == "fundamentals":
            logger.info("Refreshing fundamentals data")
            batch_fetch_fundamentals(cfg)
        elif domain == "insider_transactions":
            logger.info("Refreshing insider transaction data")
            batch_fetch_insider_transactions(cfg)
        elif domain == "news_sentiment":
            logger.info("Refreshing news sentiment data")
            batch_fetch_news_sentiment(cfg)
        else:
            logger.warning(
                "No refresh hook available for stale domain: %s", domain)

    # Always fetch FII/DII on training run (daily data, quick call)
    logger.info("Fetching FII/DII flows from NSE")
    try:
        from stocks.data_ingestion.fetch_fii_dii import batch_fetch_fii_dii
        batch_fetch_fii_dii(cfg)
    except Exception as exc:
        logger.warning("FII/DII fetch failed (non-blocking): %s", exc)

    # Fetch global macro: USD/INR + NASDAQ (important for IT sector signal quality)
    logger.info("Fetching global macro data (USD/INR, NASDAQ)")
    try:
        from stocks.data_ingestion.fetch_global_macro import batch_fetch_global_macro
        batch_fetch_global_macro(cfg)
    except Exception as exc:
        logger.warning("Global macro fetch failed (non-blocking): %s", exc)

    # Step 1b — Fetch NIFTY sectoral indices (needed for sector-relative features)
    logger.info("Step 1b: Fetching NIFTY sectoral index OHLCV")
    try:
        from stocks.data_ingestion.fetch_sector_indices import batch_fetch_sector_indices
        batch_fetch_sector_indices(cfg)
    except Exception as exc:
        logger.warning("Sector index fetch failed (non-blocking): %s", exc)

    # Fetch M&A events: mergers, demergers, amalgamations for all underlyings.
    # Structural break flags are mandatory features — must run before feature build.
    logger.info("Fetching M&A / structural corporate events")
    try:
        from stocks.data_ingestion.fetch_ma_events import batch_fetch_ma_events
        batch_fetch_ma_events(cfg)
    except Exception as exc:
        logger.warning("M&A events fetch failed (non-blocking): %s", exc)

    # Refresh Screener.in fundamentals on every training run
    logger.info("Refreshing Screener.in fundamentals (scrn_* features)")
    try:
        from stocks.data_ingestion.fetch_screener_fundamentals import batch_fetch_screener_fundamentals
        batch_fetch_screener_fundamentals(cfg)
    except Exception as exc:
        logger.warning("Screener.in fetch failed (non-blocking): %s", exc)

    if stale_domains:
        logger.info("Re-checking freshness after refresh")
        readiness_report = build_weekly_readiness_report(cfg)
        log_readiness_report(readiness_report)

    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")
    assert_nonempty(ohlcv_dir, ".parquet", logger)
    price_validation_report = validate_eod_prices(cfg)
    enforce_eod_price_validation(price_validation_report, cfg)
    enforce_training_readiness(cfg, readiness_report, logger)

    logger.info("Pre-training sanity check passed")
    return {
        "source_report": source_report,
        "weekly_readiness_report": readiness_report,
    }


def _validate_feature_time_semantics(df: pd.DataFrame, logger) -> tuple[list[str], list[str]]:
    critical: list[str] = []
    warnings: list[str] = []

    if "date" not in df.columns:
        critical.append("Feature file is missing required 'date' column")
        return critical, warnings

    date_series = pd.to_datetime(df["date"], errors="coerce")
    if date_series.isna().any():
        critical.append("Feature file contains invalid values in 'date'")
        return critical, warnings

    if "fund_report_date" in df.columns:
        report_dates = pd.to_datetime(df["fund_report_date"], errors="coerce")
        future_reports = report_dates.notna() & (report_dates > date_series)
        if future_reports.any():
            critical.append(
                f"fund_report_date is in the future for {int(future_reports.sum())} rows"
            )

        if "fundamentals_age_days" in df.columns:
            age = pd.to_numeric(df["fundamentals_age_days"], errors="coerce")
            negative_age = age.notna() & (age < 0) & report_dates.notna()
            if negative_age.any():
                critical.append(
                    f"fundamentals_age_days is negative for {int(negative_age.sum())} rows"
                )

            missing_report_sentinel = age.notna() & (age < 0) & report_dates.isna()
            if missing_report_sentinel.any():
                warnings.append(
                    f"fundamentals_age_days uses negative sentinel with missing fund_report_date for {int(missing_report_sentinel.sum())} rows"
                )

            expected_age = (date_series - report_dates).dt.days
            comparable = age.notna() & expected_age.notna()
            large_mismatch = comparable & ((age - expected_age).abs() > 3)
            if large_mismatch.any():
                warnings.append(
                    f"fundamentals_age_days differs from date-report_date by >3 days for {int(large_mismatch.sum())} rows"
                )

    for col in ["days_since_dividend", "days_since_split"]:
        if col in df.columns:
            values = pd.to_numeric(df[col], errors="coerce")
            negative = values.notna() & (values < 0)
            if negative.any():
                critical.append(f"{col} is negative for {int(negative.sum())} rows")

    if "split_ratio" in df.columns:
        split_ratio = pd.to_numeric(df["split_ratio"], errors="coerce")
        invalid = split_ratio.notna() & (split_ratio <= 0)
        if invalid.any():
            critical.append(f"split_ratio <= 0 for {int(invalid.sum())} rows")

    if "dividend_amount" in df.columns:
        dividend_amount = pd.to_numeric(df["dividend_amount"], errors="coerce")
        invalid = dividend_amount.notna() & (dividend_amount < 0)
        if invalid.any():
            critical.append(f"dividend_amount < 0 for {int(invalid.sum())} rows")

    return critical, warnings


def run_feature_store_leakage_guard(features_dir: str, cfg: dict, logger):
    from services.learning.leakage_guard import run_training_leakage_audit

    feature_paths = sorted(
        [
            os.path.join(features_dir, name)
            for name in os.listdir(features_dir)
            if name.endswith(".parquet")
        ]
    )
    if not feature_paths:
        raise RuntimeError("No feature parquet files found for leakage audit")

    report = {
        "checked_files": 0,
        "critical_findings": [],
        "warnings": [],
        "files": [],
    }

    for feature_path in feature_paths:
        df = pd.read_parquet(feature_path).sort_values(cfg["date_column"]).reset_index(drop=True)
        numeric_X = df.drop(
            columns=[
                cfg["date_column"],
                cfg["price_column"],
                cfg.get("ticker_column", "Ticker"),
                "ticker",
            ],
            errors="ignore",
        ).select_dtypes(include=["number"])

        file_report = run_training_leakage_audit(
            df=df,
            X=numeric_X,
            date_col=cfg["date_column"],
            target_col=cfg["direction_column"],
            horizon=min(cfg["multi_horizon"]),
            raise_on_critical=False,
        )
        extra_critical, extra_warnings = _validate_feature_time_semantics(df, logger)
        file_report.setdefault("critical_findings", []).extend(extra_critical)
        file_report.setdefault("warnings", []).extend(extra_warnings)
        if file_report.get("critical_findings"):
            file_report["has_leakage"] = True

        report["checked_files"] += 1
        report["critical_findings"].extend(
            [f"{os.path.basename(feature_path)}: {msg}" for msg in file_report.get("critical_findings", [])]
        )
        report["warnings"].extend(
            [f"{os.path.basename(feature_path)}: {msg}" for msg in file_report.get("warnings", [])]
        )
        report["files"].append(
            {
                "path": feature_path,
                "has_leakage": bool(file_report.get("critical_findings")),
                "critical_findings": file_report.get("critical_findings", []),
                "warnings": file_report.get("warnings", []),
            }
        )

    logs_dir = os.path.join(cfg["output_dir"], "logs")
    os.makedirs(logs_dir, exist_ok=True)
    latest_report_path = os.path.join(logs_dir, "feature_leakage_audit_latest.json")
    with open(latest_report_path, "w") as f:
        json.dump(report, f, indent=2, default=str)

    logger.info(
        "Feature leakage audit complete | files=%s critical=%s warnings=%s report=%s",
        report["checked_files"],
        len(report["critical_findings"]),
        len(report["warnings"]),
        latest_report_path,
    )

    if report["warnings"]:
        for warning in report["warnings"][:10]:
            logger.warning("[LEAKAGE AUDIT] %s", warning)

    if report["critical_findings"]:
        raise RuntimeError(
            "Feature leakage audit failed: "
            + " | ".join(report["critical_findings"][:20])
        )

    return report


# -------------------------------------------------
# Main Pipeline
# -------------------------------------------------

def main():

    from core.config import load_stocks_config
    from core.dataset_versioning import create_dataset_version
    from core.logging_utils import setup_logging
    from stocks.features.build_corp_actions_features import build_corp_actions_features
    from stocks.features.build_fno_features import build_fno_features
    from stocks.features.build_fundamental_features import build_fundamental_features
    from stocks.features.build_macro_features import build_macro_features
    from stocks.features.build_news_sentiment_features import build_news_sentiment_features
    from stocks.features.build_insider_features import build_insider_features
    from stocks.features.build_sector_features import build_sector_features
    from stocks.features.build_stock_features import build_stock_features
    from stocks.data_validation.feature_target_hygiene import run_feature_target_hygiene
    from stocks.models.train_xgboost_model import batch_train_xgb
    from stocks.data_ingestion.fetch_fii_dii import batch_fetch_fii_dii
    from stocks.data_ingestion.fetch_screener_fundamentals import batch_fetch_screener_fundamentals

    cfg = load_stocks_config()
    base_dir = cfg["output_dir"]

    logger = setup_logging("stocks.training_pipeline")

    logger.info("======================================")
    logger.info("STOXY TRAINING PIPELINE STARTED")
    logger.info("======================================")

    ensure_dirs(base_dir)

    logger.info("Step 0: Auto-classifying any new symbols into sector taxonomy")
    try:
        from scripts.auto_classify_sectors import auto_classify_sectors
        cls_result = auto_classify_sectors()
        if cls_result["classified"] > 0:
            logger.info(
                "Sector auto-classification: %d new entries added to sector_map.yaml",
                cls_result["classified"],
            )
    except Exception as exc:
        logger.warning("Sector auto-classification failed (non-blocking): %s", exc)

    logger.info("Step 1: Running pre-training sanity check")
    sanity_report = pre_train_sanity_check(cfg, logger)
    source_report = sanity_report["source_report"]
    logger.info("Source readiness sample tickers: %s",
                ", ".join(source_report["sample_tickers"]))

    # -------------------------------------------------
    # STEP 2 — Clear Features
    # -------------------------------------------------

    features_dir = os.path.join(base_dir, "features")

    clear_feature_store(features_dir, logger)

    remaining = os.listdir(features_dir)
    logger.info(f"[DEBUG] Features after clearing: {remaining}")

    # -------------------------------------------------
    # STEP 3 — Feature Engineering
    # -------------------------------------------------

    splits_dir = os.path.join(base_dir, "corporate_actions", "splits")
    split_files = [
        os.path.join(splits_dir, f)
        for f in os.listdir(splits_dir)
        if f.endswith(".parquet")
    ]
    if split_files:
        splits_df = pd.concat(
            [pd.read_parquet(f) for f in split_files], ignore_index=True)
        logger.info("Loaded %d split files for OHLCV adjustment",
                    len(split_files))
    else:
        splits_df = pd.DataFrame()
        logger.info(
            "No split files found; building stock features without split adjustments")

    logger.info("Step 2a: Rebuilding base stock features from OHLCV")
    build_stock_features(splits_df=splits_df)

    # Step 2b — BLOCKING + integrity-gated: rebuild sector features from the
    # freshly-fetched indices and hard-stop if those indices are contaminated. A
    # silent failure here would let training run on stale/wrong sector features
    # (latent data-quality / leakage trap), so this must raise, not warn.
    logger.info("Step 2b: Rebuilding sector-relative features (blocking, integrity-gated)")
    from stocks.features.build_sector_features import ensure_sector_features_fresh
    ensure_sector_features_fresh(cfg, logger=logger, force=True)

    feat_file = os.path.join(base_dir, "features", "TCS_features.parquet")

    df_feat = pd.read_parquet(feat_file)

    logger.info(
        f"[FINAL CHECK] Features → last date={df_feat['date'].iloc[-1]} close={df_feat['close'].iloc[-1]}"
    )

    assert_nonempty(features_dir, ".parquet", logger)

    # -------------------------------------------------
    # STEP 4 — Hybrid Enrichment Builders
    # -------------------------------------------------

    logger.info("Step 2c: Merging fundamentals into features")
    build_fundamental_features()

    logger.info("Step 2d: Merging corporate actions into features")
    build_corp_actions_features()

    logger.info("Step 2e: Merging insider transactions into features")
    build_insider_features()

    logger.info("Step 2f: Merging news sentiment into features")
    build_news_sentiment_features()

    logger.info("Step 2g: Merging FnO-derived features into stock features")
    build_fno_features()

    logger.info("Step 2h-macro: Merging FII/DII macro flows into stock features")
    try:
        build_macro_features(cfg)
    except Exception as exc:
        logger.warning("build_macro_features failed (non-blocking): %s", exc)

    logger.info("Step 2i: Running post-build feature and target hygiene")
    hygiene_report = run_feature_target_hygiene(features_dir, cfg)
    logger.info(
        "Feature/target hygiene complete across %s feature files",
        hygiene_report["checked_files"],
    )

    logger.info("Step 2j: Running post-build feature leakage audit")
    leakage_report = run_feature_store_leakage_guard(features_dir, cfg, logger)
    logger.info(
        "Leakage audit passed across %s feature files",
        leakage_report["checked_files"],
    )

    # -------------------------------------------------
    # STEP 6 — Dataset Versioning
    # -------------------------------------------------

    logger.info("Step 3: Creating dataset version")

    dataset_version = create_dataset_version(features_dir, cfg)

    logger.info(f"Dataset version: {dataset_version}")

    # -------------------------------------------------
    # STEP 7 — Preserve Existing Models
    # -------------------------------------------------

    logger.info(
        "Step 4a: Preserving existing versioned model artifacts for promotion and rollback"
    )

    # -------------------------------------------------
    # STEP 8 — Train Models
    # -------------------------------------------------

    logger.info("Step 4: Training XGBoost models")

    batch_train_xgb(dataset_version=dataset_version)

    # -------------------------------------------------
    # STEP 9 — Feature Store Smoke Test
    # -------------------------------------------------

    try:
        from feature_store.feast_client import fetch_stock_features

        symbol = cfg["underlyings"][0]
        df = fetch_stock_features(symbol)

        logger.info(
            f"Feature store check ({symbol}): "
            f"{df.tail(1).to_dict(orient='records')}"
        )

    except Exception as e:
        logger.warning(f"Feature store check failed: {e}")

    logger.info("======================================")
    logger.info("STOXY TRAINING PIPELINE COMPLETE")
    logger.info("======================================")


if __name__ == "__main__":
    main()
