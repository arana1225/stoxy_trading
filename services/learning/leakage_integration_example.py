#!/usr/bin/env python3
"""
Integration Example: Adding Leakage Detection to Training Pipeline
===================================================================

This script demonstrates how to integrate comprehensive leakage detection
into the Stoxy training pipeline.

Usage:
    python services/learning/leakage_integration_example.py

This can be copy-pasted into training_stocks_pipeline.py for full integration.
"""

import os
import pandas as pd
import numpy as np
from pathlib import Path
from typing import Dict, Tuple
import logging

from core.config import load_stocks_config
from core.logging_utils import setup_logging

# Leakage detection imports
from services.learning.leakage_detection import (
    LeakageDetector,
    generate_leakage_report,
)
from services.learning.corporate_action_validator import (
    CorporateActionTimingValidator,
    CorporateActionLeakageReport,
)

logger = setup_logging("leakage.integration")


# =====================================================================
# PART 1: PRE-FEATURE-ENGINEERING CHECKS
# =====================================================================

def check_raw_data_leakage(cfg: Dict) -> bool:
    """
    Verify raw OHLCV and corporate action data don't contain future references.
    Run this after data fetching, before feature engineering.
    """
    logger.info("=" * 80)
    logger.info("PRE-FEATURE LEAKAGE CHECK")
    logger.info("=" * 80)
    
    base_dir = cfg["output_dir"]
    ohlcv_dir = os.path.join(base_dir, "ohlcv_raw")
    
    if not os.path.exists(ohlcv_dir):
        logger.warning(f"OHLCV directory not found: {ohlcv_dir}")
        return True
    
    issues = []
    
    # Check 1: Verify OHLCV files don't have future-looking columns
    for file in os.listdir(ohlcv_dir):
        if not file.endswith(".parquet"):
            continue
        
        try:
            df = pd.read_parquet(os.path.join(ohlcv_dir, file))
            
            # Look for suspicious column names
            suspicious_cols = [col for col in df.columns if 
                             any(x in col.lower() for x in ['_t+', 'future', 'forward', 'next'])]
            
            if suspicious_cols:
                issues.append(f"{file}: Has suspicious columns: {suspicious_cols}")
                logger.error(f"❌ {file}: Future references in raw data: {suspicious_cols}")
            else:
                logger.info(f"✅ {file}: Raw OHLCV looks clean")
        
        except Exception as e:
            logger.error(f"⚠️  {file}: Could not check: {e}")
    
    if issues:
        logger.error(f"❌ PRE-FEATURE CHECK FAILED: {issues}")
        return False
    
    logger.info("✅ PRE-FEATURE CHECK PASSED")
    return True


# =====================================================================
# PART 2: POST-FEATURE-ENGINEERING CHECKS
# =====================================================================

def check_feature_engineering_leakage(cfg: Dict, ticker: str, features_df: pd.DataFrame) -> bool:
    """
    Verify features don't contain future references or target-like columns.
    Run this after build_stock_features() completes.
    
    Args:
        cfg: Configuration dict
        ticker: Stock ticker symbol
        features_df: Feature dataframe to check
    
    Returns:
        bool: True if checks pass, False if leakage detected
    """
    logger.info("=" * 80)
    logger.info(f"POST-FEATURE LEAKAGE CHECK: {ticker}")
    logger.info("=" * 80)
    
    checks_passed = True
    
    # Check 1: Future feature references
    logger.info(f"[1/3] Checking for future references...")
    detector = LeakageDetector(
        df=features_df,
        date_col='date',
        target_col='direction',
        horizon=1,
        logger=logger
    )
    
    future_check = detector.temporal_detector.check_feature_future_references(
        features_df,
        features_df.columns.tolist(),
        horizon=1
    )
    
    if not future_check['passed']:
        logger.error(f"❌ Future references found: {future_check['leakage_features']}")
        checks_passed = False
    else:
        logger.info("✅ No future feature references")
    
    # Check 2: Indicator lookback consistency
    logger.info(f"[2/3] Checking technical indicator lookback...")
    
    indicator_cols = [col for col in features_df.columns if 
                     any(x in col for x in ['rsi', 'macd', 'bb_', 'stoch', 'cci', 'mfi', 'atr'])]
    
    lookback_check = detector.feature_detector.check_indicator_lookback_consistency(
        features_df,
        indicator_cols,
        min_lookback_rows=20
    )
    
    if not lookback_check['passed']:
        logger.warning(f"⚠️  Indicator lookback issues: {lookback_check['issues']}")
        # Note: This is a warning, not a critical failure
    else:
        logger.info("✅ Indicator lookback looks correct")
    
    # Check 3: Corporate action timing
    logger.info(f"[3/3] Checking corporate action timing...")
    
    corp_validator = CorporateActionTimingValidator(logger=logger)
    
    dividend_cols = [col for col in features_df.columns if 'dividend' in col]
    split_cols = [col for col in features_df.columns if 'split' in col]
    
    if 'dividend' in features_df.columns or dividend_cols:
        div_check = corp_validator.validate_dividend_timing(
            features_df,
            date_col='date',
            dividend_col='dividend' if 'dividend' in features_df.columns else dividend_cols[0],
            ex_date_col='ex_date' if 'ex_date' in features_df.columns else None
        )
        
        if not div_check['passed']:
            logger.error(f"❌ Dividend timing issues: {div_check['issues']}")
            checks_passed = False
        else:
            logger.info("✅ Dividend timing looks correct")
    
    if split_cols or 'split_ratio' in features_df.columns:
        split_check = corp_validator.validate_split_timing(
            features_df,
            date_col='date',
            split_col='split_ratio' if 'split_ratio' in features_df.columns else split_cols[0],
        )
        
        if not split_check['passed']:
            logger.error(f"❌ Split timing issues: {split_check['issues']}")
            checks_passed = False
        else:
            logger.info("✅ Split timing looks correct")
    
    # Summary
    if checks_passed:
        logger.info(f"✅ POST-FEATURE CHECK PASSED: {ticker}")
    else:
        logger.error(f"❌ POST-FEATURE CHECK FAILED: {ticker}")
    
    return checks_passed


# =====================================================================
# PART 3: PRE-TRAINING DATA SPLIT CHECKS
# =====================================================================

def check_train_val_test_split(
    cfg: Dict,
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    test_df: pd.DataFrame,
) -> bool:
    """
    Verify train/val/test splits are temporally separated.
    Run this after creating time-based splits, before training.
    
    Returns:
        bool: True if no overlap, False if leakage detected
    """
    logger.info("=" * 80)
    logger.info("DATA SPLIT TEMPORAL CHECK")
    logger.info("=" * 80)
    
    detector = LeakageDetector(
        df=pd.concat([train_df, val_df, test_df]),
        date_col='date',
        target_col='direction',
        horizon=1,
        logger=logger
    )
    
    split_check = detector.temporal_detector.check_split_overlap(
        train_df, val_df, test_df
    )
    
    logger.info(f"Train date range: {split_check['train_date_range']}")
    logger.info(f"Val date range:   {split_check['val_date_range']}")
    logger.info(f"Test date range:  {split_check['test_date_range']}")
    
    if split_check['passed']:
        logger.info("✅ DATA SPLIT CHECK PASSED - No temporal overlap")
        return True
    else:
        logger.error(f"❌ DATA SPLIT CHECK FAILED - Temporal overlap detected:")
        for finding in split_check['findings']:
            logger.error(f"   {finding}")
        return False


# =====================================================================
# PART 4: POST-TRAINING MODEL VALIDATION
# =====================================================================

def check_model_accuracy_sanity(
    cfg: Dict,
    ticker: str,
    horizon: int,
    train_acc: float,
    val_acc: float,
    test_acc: float,
) -> bool:
    """
    Check if model accuracy is suspiciously high (indicates leakage).
    Run this after model training.
    
    Returns:
        bool: True if accuracy is realistic, False if suspicious
    """
    logger.info("=" * 80)
    logger.info(f"ACCURACY SANITY CHECK: {ticker} ({horizon}d)")
    logger.info("=" * 80)
    
    detector = LeakageDetector(
        df=pd.DataFrame(),
        date_col='date',
        target_col='direction',
        horizon=horizon,
        logger=logger
    )
    
    acc_check = detector.accuracy_checker.check_accuracy_too_high(
        train_acc=train_acc,
        val_acc=val_acc,
        test_acc=test_acc,
        critical_threshold=0.99,
        warning_threshold=0.95
    )
    
    logger.info(f"Train accuracy: {train_acc:.4f}")
    logger.info(f"Val accuracy:   {val_acc:.4f}")
    logger.info(f"Test accuracy:  {test_acc:.4f}")
    
    for finding in acc_check['findings']:
        logger.warning(f"⚠️  {finding}")
    
    if acc_check['suspicious']:
        logger.error(f"❌ ACCURACY SANITY CHECK FAILED - Suspicious accuracy detected")
        return False
    else:
        logger.info(f"✅ ACCURACY SANITY CHECK PASSED")
        return True


def check_model_prediction_leakage(
    cfg: Dict,
    ticker: str,
    horizon: int,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    y_pred: np.ndarray,
    test_acc: float,
) -> bool:
    """
    Run comprehensive leakage checks on trained model predictions.
    Run this after model training and evaluation.
    
    Returns:
        bool: True if no leakage, False if leakage detected
    """
    logger.info("=" * 80)
    logger.info(f"COMPREHENSIVE MODEL VALIDATION: {ticker} ({horizon}d)")
    logger.info("=" * 80)
    
    detector = LeakageDetector(
        df=X_test,
        date_col='date',
        target_col='direction',
        horizon=horizon,
        logger=logger
    )
    
    # Run all checks
    report = detector.detect_all_leakage(
        feature_cols=X_test.columns.tolist(),
        X_test=X_test,
        y_test=y_test,
        y_pred=y_pred,
        test_acc=test_acc
    )
    
    # Generate report
    base_dir = cfg["output_dir"]
    report_path = Path(base_dir) / "logs" / f"leakage_report_{ticker}_{horizon}d.txt"
    report_text = generate_leakage_report(report, output_path=report_path)
    
    logger.info(report_text)
    
    # Block model if leakage detected
    if report['has_leakage']:
        logger.error(f"❌ DATA LEAKAGE DETECTED - MODEL REJECTED")
        logger.error(f"Critical findings:")
        for finding in report['critical_findings']:
            logger.error(f"   {finding}")
        return False
    else:
        logger.info(f"✅ COMPREHENSIVE VALIDATION PASSED")
        return True


# =====================================================================
# PART 5: INTEGRATION INTO PIPELINE
# =====================================================================

def integrate_into_pipeline():
    """
    Example of how to integrate leakage checks into training_stocks_pipeline.py
    """
    
    integration_code = """
    
    # In training_stocks_pipeline.py, add these checks:
    
    from services.learning.leakage_integration_example import (
        check_raw_data_leakage,
        check_feature_engineering_leakage,
        check_train_val_test_split,
        check_model_accuracy_sanity,
        check_model_prediction_leakage,
    )
    
    def main():
        cfg = load_stocks_config()
        base_dir = cfg["output_dir"]
        logger = setup_logging("stocks.training_pipeline")
        
        # ... existing code ...
        
        # AFTER DATA FETCHING
        logger.info("Checking for leakage in raw data...")
        if not check_raw_data_leakage(cfg):
            raise RuntimeError("Leakage detected in raw data")
        
        # ... existing code (feature engineering) ...
        
        # AFTER FEATURE ENGINEERING (in loop for each ticker)
        for ticker in cfg["underlyings"]:
            features_path = f"{base_dir}/features/{ticker}_features.parquet"
            features_df = pd.read_parquet(features_path)
            
            logger.info(f"Checking for leakage in features: {ticker}")
            if not check_feature_engineering_leakage(cfg, ticker, features_df):
                logger.warning(f"Features for {ticker} failed leakage checks - investigate before training")
                # Note: You can choose to continue or raise error depending on policy
        
        # BEFORE TRAINING
        logger.info("Checking train/val/test split integrity...")
        if not check_train_val_test_split(cfg, train_df, val_df, test_df):
            raise RuntimeError("Train/val/test split has temporal overlap")
        
        # ... existing training code ...
        
        # AFTER TRAINING
        logger.info("Checking model accuracy sanity...")
        if not check_model_accuracy_sanity(cfg, ticker, horizon, train_acc, val_acc, test_acc):
            logger.warning(f"Model accuracy suspiciously high - possible leakage")
        
        # AFTER MODEL EVALUATION
        logger.info("Running comprehensive leakage validation...")
        if not check_model_prediction_leakage(cfg, ticker, horizon, X_test, y_test, y_pred, test_acc):
            logger.error(f"Model {ticker} {horizon}d rejected due to leakage detection")
            # Block model promotion
            continue
        
        # If we get here, model passed all checks
        logger.info(f"✅ Model {ticker} {horizon}d passed all leakage checks - safe to promote")
    
    """
    
    print(integration_code)


# =====================================================================
# MAIN: RUN EXAMPLE CHECKS
# =====================================================================

def main():
    """Run example leakage checks on available data."""
    
    logging.basicConfig(
        level=logging.INFO,
        format='[%(asctime)s] %(levelname)s %(name)s: %(message)s'
    )
    
    cfg = load_stocks_config()
    
    # Example 1: Check raw data
    logger.info("\n" + "=" * 80)
    logger.info("EXAMPLE 1: Raw Data Leakage Check")
    logger.info("=" * 80 + "\n")
    check_raw_data_leakage(cfg)
    
    # Example 2: Check features if available
    base_dir = cfg["output_dir"]
    features_dir = os.path.join(base_dir, "features")
    
    if os.path.exists(features_dir):
        feature_files = [f for f in os.listdir(features_dir) if f.endswith(".parquet")]
        if feature_files:
            test_file = os.path.join(features_dir, feature_files[0])
            test_ticker = feature_files[0].split("_")[0]
            
            logger.info("\n" + "=" * 80)
            logger.info(f"EXAMPLE 2: Feature Engineering Leakage Check ({test_ticker})")
            logger.info("=" * 80 + "\n")
            
            test_df = pd.read_parquet(test_file)
            check_feature_engineering_leakage(cfg, test_ticker, test_df)
    
    # Example 3: Show integration code
    logger.info("\n" + "=" * 80)
    logger.info("EXAMPLE 3: Integration Code Template")
    logger.info("=" * 80 + "\n")
    integrate_into_pipeline()


if __name__ == "__main__":
    main()
