import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from stocks.data_validation.feature_target_hygiene import (
    diagnose_targets,
    sanitize_feature_file,
)


class FeatureTargetHygieneTest(unittest.TestCase):
    def test_sanitize_feature_file_repairs_nonfinite_and_drops_unusable_columns(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "RELIANCE_features.parquet"
            pd.DataFrame(
                {
                    "date": pd.date_range("2024-01-01", periods=6, freq="D"),
                    "Ticker": ["RELIANCE"] * 6,
                    "close": [100, 101, 102, 103, 104, 105],
                    "volume": [1000, 1100, 1200, 1300, 1400, 1500],
                    "momentum": [np.nan, 1.0, np.inf, 3.0, 4.0, 5.0],
                    "days_since_dividend": [np.nan] * 6,
                    "dividend_event_flag": [0.0] * 6,
                    "split_ratio": [np.nan] * 6,
                    "all_null_signal": [np.nan] * 6,
                    "constant_signal": [7.0] * 6,
                    "fundamentals_age_days": [-1.0, -1.0, 10.0, 11.0, 12.0, 13.0],
                    "fund_report_date": [pd.NaT, pd.NaT]
                    + list(pd.date_range("2023-12-22", periods=4, freq="D")),
                }
            ).to_parquet(path, index=False)

            report = sanitize_feature_file(
                path,
                date_col="date",
                price_col="close",
                ticker_columns=["Ticker", "ticker"],
            )

            repaired = pd.read_parquet(path)
            numeric = repaired.drop(
                columns=["date", "close", "Ticker", "ticker"],
                errors="ignore",
            ).select_dtypes(include=["number"])

            self.assertTrue(np.isfinite(numeric.to_numpy(dtype=float)).all())
            self.assertNotIn("all_null_signal", repaired.columns)
            self.assertNotIn("constant_signal", repaired.columns)
            self.assertNotIn("days_since_dividend", repaired.columns)
            self.assertNotIn("split_ratio", repaired.columns)
            self.assertEqual(repaired["fundamentals_age_days"].iloc[0], 0.0)
            self.assertIn("constant_signal", report["dropped_constant_columns"])
            self.assertIn("split_ratio", report["dropped_all_null_columns"])
            self.assertEqual(
                report["dropped_all_null_columns"],
                ["days_since_dividend", "split_ratio", "all_null_signal"],
            )

    def test_diagnose_targets_skips_one_class_and_warns_imbalanced_two_class(self):
        prices = [100.0]
        for i in range(1, 140):
            prices.append(prices[-1] + (-0.5 if i % 10 == 0 else 1.0))
        imbalanced_df = pd.DataFrame(
            {
                "date": pd.date_range("2024-01-01", periods=140, freq="D"),
                "close": prices,
            }
        )

        report = diagnose_targets(
            imbalanced_df,
            horizons=[1],
            date_col="date",
            price_col="close",
            min_samples=100,
            imbalance_warn_ratio=0.8,
        )

        one_day = report["1"]

        self.assertEqual(one_day["status"], "warn")
        self.assertEqual(one_day["reason"], "class_imbalance")
        self.assertGreater(one_day["train_scale_pos_weight"], 0)

        one_class_df = pd.DataFrame(
            {
                "date": pd.date_range("2024-01-01", periods=140, freq="D"),
                "close": range(100, 240),
            }
        )
        one_class_report = diagnose_targets(
            one_class_df,
            horizons=[5],
            date_col="date",
            price_col="close",
            min_samples=100,
            imbalance_warn_ratio=0.8,
        )
        five_day = one_class_report["5"]
        self.assertEqual(five_day["status"], "skip")
        self.assertEqual(five_day["reason"], "target_one_class_split")


if __name__ == "__main__":
    unittest.main()
