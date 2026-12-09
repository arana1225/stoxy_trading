#!/usr/bin/env python3
# File: stocks/data_validation/stoxy_data_quality.py

import os
import logging
import numpy as np
import pandas as pd
from scipy.stats import ks_2samp
from sklearn.ensemble import IsolationForest

from stocks.data_validation.observability_logger import log_data_quality
from services.db.crud import log_data_anomaly
from core.trading_calendar import get_trading_days_between

logger = logging.getLogger("stoxy.data_quality")


class DataValidationError(Exception):
    pass


class StoxyDataQualityEngine:

    ANOMALY_HARD_LIMIT = 15
    SANITY_HARD_LIMIT = 3

    def __init__(self, anomaly_contamination=0.002):
        self.anomaly_model = IsolationForest(
            contamination=anomaly_contamination,
            random_state=42
        )

    # ------------------------------------------------
    # STRUCTURAL VALIDATION
    # ------------------------------------------------

    def structural_checks(self, df):
        issues = []

        if not df["Date"].is_monotonic_increasing:
            issues.append("Dates not sorted")

        dup = df.duplicated(subset=["Date"]).sum()
        if dup > 0:
            issues.append(f"{dup} duplicate candles")

        if df.isna().sum().sum() > 0:
            issues.append("NaN values detected")

        if not df.empty:
            latest_date = df["Date"].max().date()
            if latest_date > pd.Timestamp.utcnow().date():
                issues.append("Future-dated candles detected")

            expected_days = get_trading_days_between(
                df["Date"].min().date(),
                latest_date,
            )
            actual_days = set(df["Date"].dt.date)
            missing_days = [
                day for day in expected_days if day not in actual_days]
            if missing_days:
                preview = ", ".join(str(day) for day in missing_days[:5])
                suffix = "..." if len(missing_days) > 5 else ""
                issues.append(
                    f"Missing trading sessions ({len(missing_days)}): {preview}{suffix}"
                )

        return issues

    # ------------------------------------------------
    # MARKET SANITY CHECKS
    # ------------------------------------------------

    def market_sanity_checks(self, df):
        issues = []

        if (df["high"] < df["low"]).sum() > 0:
            issues.append("High < Low anomaly")

        if ((df["close"] > df["high"]) |
                (df["close"] < df["low"])).sum() > 0:
            issues.append("Close outside candle")

        for col in ["open", "high", "low", "close"]:
            if (df[col] <= 0).sum() > 0:
                issues.append(f"Invalid {col} prices")

        returns = df["close"].pct_change()
        extreme = int((np.abs(returns) > 0.5).sum())

        if extreme > 0:
            issues.append(f"{extreme} extreme price jumps")

        return issues, extreme

    # ------------------------------------------------
    # ANOMALY DETECTION
    # ------------------------------------------------

    def anomaly_detection(self, df):

        if len(df) < 50:
            return 0

        features = df[["close", "volume"]].fillna(0)

        preds = self.anomaly_model.fit_predict(features)

        return int(np.sum(preds == -1))

    # ------------------------------------------------
    # DRIFT DETECTION
    # ------------------------------------------------

    def drift_detection(self, df):

        if len(df) < 120:
            return False

        hist = df["close"][:-60]
        recent = df["close"][-60:]

        _, p = ks_2samp(hist, recent)

        return p < 0.01

    # ------------------------------------------------
    # FEATURE VALIDATION
    # ------------------------------------------------

    def feature_validation(self, df):

        issues = []

        for col in ["rsi", "macd", "macd_signal", "momentum", "volatility"]:

            if col not in df.columns:
                continue

            if df[col].isna().sum() > 0:
                issues.append(f"{col} contains NaNs")

            if df[col].std() == 0:
                issues.append(f"{col} zero variance")

        return issues

    # ------------------------------------------------
    # DATASET SCORING
    # ------------------------------------------------

    def dataset_score(self, structural, sanity_count, anomalies, drift):

        score = 100
        score -= len(structural) * 15
        score -= sanity_count * 5
        score -= anomalies * 1

        if drift:
            score -= 5

        return max(score, 0)

    # ------------------------------------------------
    # VALIDATE ONE DATASET
    # ------------------------------------------------

    def validate_dataset(self, symbol, df):

        structural = self.structural_checks(df)
        sanity_issues, sanity_count = self.market_sanity_checks(df)
        anomalies = self.anomaly_detection(df)
        drift = self.drift_detection(df)
        feature_issues = self.feature_validation(df)

        score = self.dataset_score(
            structural,
            sanity_count,
            anomalies,
            drift
        )

        logger.info(
            f"{symbol} quality score={score} "
            f"sanity={sanity_count} anomalies={anomalies} drift={drift}"
        )

        # -------------------------------
        # HARD FAIL
        # -------------------------------

        if structural:
            raise DataValidationError(
                f"{symbol} structural errors: {structural}"
            )

        if sanity_count >= self.SANITY_HARD_LIMIT:
            raise DataValidationError(
                f"{symbol} severe market anomalies: {sanity_issues}"
            )

        if anomalies >= self.ANOMALY_HARD_LIMIT:
            raise DataValidationError(
                f"{symbol} too many anomalies ({anomalies})"
            )

        # -------------------------------
        # SOFT WARNINGS
        # -------------------------------

        if sanity_count > 0:
            logger.warning(f"{symbol} minor anomalies: {sanity_issues}")

        if feature_issues:
            logger.warning(f"{symbol} feature issues: {feature_issues}")

        # -------------------------------
        # LOG ANOMALIES (SAFE)
        # -------------------------------

        if sanity_count > 0 or anomalies > 0:
            try:
                log_data_anomaly({
                    "symbol": symbol,
                    "issues": str(sanity_issues),
                    "event_type": "DATA_ANOMALY"
                })
            except Exception as e:
                logger.warning(f"Anomaly log failed for {symbol}: {e}")

        # -------------------------------
        # OBSERVABILITY
        # -------------------------------

        log_data_quality(
            symbol=symbol,
            rows=len(df),
            last_candle=str(df["Date"].max()),
            anomalies=anomalies,
            drift=drift,
            score=score
        )

        return score


# ------------------------------------------------
# BATCH VALIDATION
# ------------------------------------------------

def validate_all_ohlcv(directory, symbols: set | None = None):
    """Validate OHLCV parquet files in `directory`.

    If `symbols` is provided, only files whose symbol (filename stem) is in
    the set are validated. This lets callers skip sector-index files that live
    in the same directory but are not stocks (e.g. CNXPSE, CNXREALTY).
    """
    engine = StoxyDataQualityEngine()
    scores = {}

    for file in os.listdir(directory):

        if not file.endswith("_ohlcv.parquet"):
            continue

        symbol = file.replace("_ohlcv.parquet", "")

        if symbols is not None and symbol not in symbols:
            continue  # skip non-stock files (sector indices, etc.)

        path = os.path.join(directory, file)

        df = pd.read_parquet(path)

        df["Date"] = pd.to_datetime(df["Date"])
        df = df.sort_values("Date")

        try:
            score = engine.validate_dataset(symbol, df)
            scores[symbol] = score
        except DataValidationError as e:
            logger.error(f"Validation failed: {e}")
            raise

    logger.info("All datasets validated successfully")

    return scores
