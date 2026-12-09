#!/usr/bin/env python3
"""
Example: Using Hyperparameter Tuning & Feature Selection

This script demonstrates how to use the new hyperparameter tuning
and feature selection capabilities in the Stoxy training pipeline.
"""

from core.logging_utils import setup_logging
from core.config import load_stocks_config
from stocks.models.hyperparameter_tuning import (
    three_way_time_split,
    HyperparameterTuner,
    FeatureSelector,
    train_with_hyperparameter_tuning,
)
import os
import sys
from pathlib import Path
import pandas as pd
import numpy as np

# Setup paths
PROJECT_ROOT = Path(__file__).resolve().parents[0]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


logger = setup_logging("example.hyperparameter_tuning")


# =====================================================================
# EXAMPLE 1: Understanding 70/15/15 Data Split
# =====================================================================

def example_data_split():
    """Show how 70/15/15 data split works with time-series data."""

    logger.info("=" * 70)
    logger.info("EXAMPLE 1: 70/15/15 Time-Based Data Split")
    logger.info("=" * 70)

    # Create sample time-series data (100 days of data)
    dates = pd.date_range("2024-01-01", periods=100, freq="D")
    data = pd.DataFrame({
        "Date": dates,
        "Close": np.random.randn(100).cumsum() + 100,
        "Volume": np.random.randint(1000000, 10000000, 100),
        "RSI": np.random.rand(100) * 100,
    })

    # Split data
    train_df, val_df, test_df = three_way_time_split(data, date_col="Date")

    logger.info(f"Total rows: {len(data)}")
    logger.info(
        f"✓ Training set: {len(train_df)} rows (70%) → {train_df['Date'].min()} to {train_df['Date'].max()}")
    logger.info(
        f"✓ Validation set: {len(val_df)} rows (15%) → {val_df['Date'].min()} to {val_df['Date'].max()}")
    logger.info(
        f"✓ Test set: {len(test_df)} rows (15%) → {test_df['Date'].min()} to {test_df['Date'].max()}")
    logger.info("")


# =====================================================================
# EXAMPLE 2: Hyperparameter Tuning for Different Horizons
# =====================================================================

def example_hyperparameter_tuning():
    """Show how hyperparameter grids adapt to different horizons."""

    logger.info("=" * 70)
    logger.info("EXAMPLE 2: Adaptive Hyperparameter Grids by Horizon")
    logger.info("=" * 70)

    horizons = [1, 5, 21, 63]

    for horizon in horizons:
        tuner = HyperparameterTuner(horizon=horizon, model_type="classifier")
        param_grid = tuner.get_param_grid()

        logger.info(f"\n📊 Horizon t+{horizon}:")
        logger.info(f"  max_depth: {param_grid['max_depth']}")
        logger.info(f"  learning_rate: {param_grid['learning_rate']}")
        logger.info(f"  n_estimators: {param_grid['n_estimators']}")
        logger.info(
            f"  Total combinations to try: {np.prod([len(v) for v in param_grid.values()])}")

    logger.info("")


# =====================================================================
# EXAMPLE 3: Feature Importance Analysis
# =====================================================================

def example_feature_selection():
    """Show how feature selection identifies most important features."""

    logger.info("=" * 70)
    logger.info("EXAMPLE 3: Feature Selection & Importance Analysis")
    logger.info("=" * 70)

    # Create mock training data
    np.random.seed(42)
    n_samples = 200

    # Create features with different importances
    X_data = pd.DataFrame({
        'important_feature_1': np.random.randn(n_samples) * 2,
        'important_feature_2': np.random.randn(n_samples) * 1.5,
        'moderate_feature': np.random.randn(n_samples),
        'low_feature_1': np.random.randn(n_samples) * 0.1,
        'low_feature_2': np.random.randn(n_samples) * 0.1,
        'noise_feature_1': np.random.randn(n_samples) * 0.01,
        'noise_feature_2': np.random.randn(n_samples) * 0.01,
    })

    # Create target (heavily influenced by first two features)
    y = (X_data['important_feature_1'] + X_data['important_feature_2'] +
         0.5 * X_data['moderate_feature'] > 0).astype(int)

    # Train a model (mock - just for demonstration)
    from xgboost import XGBClassifier

    model = XGBClassifier(max_depth=3, n_estimators=50, random_state=42)
    model.fit(X_data, y)

    # Feature selection
    selector = FeatureSelector(importance_threshold=0.01)
    selected = selector.select_from_model(
        model,
        feature_names=X_data.columns.tolist(),
        X_val=X_data,
        y_val=y,
        model_type="classifier"
    )

    logger.info(f"\nFeature Selection Report:")
    logger.info(f"  Original features: {len(X_data.columns)}")
    logger.info(f"  Selected features: {len(selected)}")
    logger.info(
        f"  Reduction: {100 * (1 - len(selected) / len(X_data.columns)):.1f}%")
    logger.info(f"\nSelected: {selected}")
    logger.info(f"Dropped: {[f for f in X_data.columns if f not in selected]}")
    logger.info("")


# =====================================================================
# EXAMPLE 4: Complete Training Pipeline
# =====================================================================

def example_complete_pipeline():
    """Show the complete hyperparameter tuning & feature selection pipeline."""

    logger.info("=" * 70)
    logger.info("EXAMPLE 4: Complete Training Pipeline")
    logger.info("=" * 70)

    # Load config
    cfg = load_stocks_config()

    # Create sample data
    np.random.seed(42)
    dates = pd.date_range("2024-01-01", periods=500, freq="D")
    n_features = 50

    df = pd.DataFrame({
        "Date": dates,
        "Close": np.random.randn(500).cumsum() + 100,
    })

    # Add 50 random features
    X_features = pd.DataFrame(
        np.random.randn(500, n_features),
        columns=[f"feature_{i}" for i in range(n_features)]
    )

    # Create target (t+1)
    target_price = df["Close"].shift(-1)
    df["target_price_t+1"] = target_price

    logger.info(f"Dataset size: {len(df)} days")
    logger.info(f"Number of features: {len(X_features.columns)}")
    logger.info(f"Prediction horizon: t+1")
    logger.info("")

    # Run training with tuning
    logger.info("Starting hyperparameter tuning & feature selection...")
    logger.info("(This is a demonstration with synthetic data)")
    logger.info("")

    try:
        result = train_with_hyperparameter_tuning(
            df=df,
            horizon=1,
            price_col="Close",
            date_col="Date",
            target_col="target_price_t+1",
            X_features=X_features,
            model_type="regressor",
            cfg=cfg,
        )

        logger.info("\n✅ Training Complete!")
        logger.info(f"Original features: {result['n_features_original']}")
        logger.info(f"Selected features: {result['n_features_selected']}")
        logger.info(
            f"Feature reduction: {100 * (1 - result['n_features_selected'] / result['n_features_original']):.1f}%")
        logger.info(f"Test metric (RMSE): {result['test_metric']:.4f}")
        logger.info(f"Best hyperparameters: {result['best_hyperparams']}")

    except Exception as e:
        logger.warning(f"Note: Pipeline requires real data. Error: {e}")
        logger.info("In production, this would train a complete model.")

    logger.info("")


# =====================================================================
# EXAMPLE 5: Analyzing Promotion Report
# =====================================================================

def example_promotion_analysis():
    """Show how to analyze the promotion report from training."""

    logger.info("=" * 70)
    logger.info("EXAMPLE 5: Analyzing Promotion Report")
    logger.info("=" * 70)

    # Check if promotion report exists
    cfg = load_stocks_config()
    logs_dir = Path(cfg["output_dir"]) / "logs"
    report_file = logs_dir / "xgb_promotion_report_latest.csv"

    if report_file.exists():
        report_df = pd.read_csv(report_file)

        logger.info(f"\nPromotion Report Analysis:")
        logger.info(f"  Total models: {len(report_df)}")
        logger.info(f"  Promoted: {report_df['promoted'].sum()}")
        logger.info(f"  Rejected: {(~report_df['promoted']).sum()}")

        if 'n_features_original' in report_df.columns:
            logger.info(f"\nFeature Selection Impact:")
            logger.info(
                f"  Avg features original: {report_df['n_features_original'].mean():.0f}")
            logger.info(
                f"  Avg features selected: {report_df['n_features_selected'].mean():.0f}")
            avg_reduction = 100 * \
                (1 - (report_df['n_features_selected'] /
                 report_df['n_features_original']).mean())
            logger.info(f"  Avg reduction: {avg_reduction:.1f}%")

        # Analyze by horizon
        if 'horizon' in report_df.columns:
            logger.info(f"\nPromotion Rate by Horizon:")
            for h in sorted(report_df['horizon'].dropna().unique()):
                h_df = report_df[report_df['horizon'] == h]
                promo_rate = 100 * h_df['promoted'].mean()
                logger.info(
                    f"  t+{int(h)}: {promo_rate:.1f}% ({h_df['promoted'].sum()}/{len(h_df)})")
    else:
        logger.info(f"No promotion report found at {report_file}")
        logger.info(
            "Run training first: python -m pipelines.training_stocks_pipeline")

    logger.info("")


# =====================================================================
# MAIN
# =====================================================================

if __name__ == "__main__":
    logger.info("\n" + "=" * 70)
    logger.info("STOXY HYPERPARAMETER TUNING & FEATURE SELECTION EXAMPLES")
    logger.info("=" * 70 + "\n")

    # Run examples
    example_data_split()
    example_hyperparameter_tuning()
    example_feature_selection()
    example_complete_pipeline()
    example_promotion_analysis()

    logger.info("=" * 70)
    logger.info("All examples completed!")
    logger.info("=" * 70)
