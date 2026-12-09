import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from stocks.data_validation.validate_eod_prices import (
    enforce_eod_price_validation,
    validate_eod_prices,
)

# The app universe is now NSE-500 (config-driven via core.config.get_universe).
# These tests scope validation to a single symbol, so they pin the universe
# explicitly rather than relying on cfg['underlyings'] (now the training set).
_UNIVERSE_PATCH = "stocks.data_validation.validate_eod_prices.get_universe"


class EodPriceValidationTest(unittest.TestCase):
    def _cfg(self, tmpdir: str) -> dict:
        return {
            "underlyings": ["RELIANCE"],
            "output_dir": str(Path(tmpdir) / "outputs"),
            "price_validation": {
                "enabled": True,
                "report_dir": "stocks/outputs/validation",
                "fail_on_flagged": True,
            },
        }

    def _write_ohlcv(self, cfg: dict, close: float = 100.0) -> None:
        ohlcv_dir = Path(cfg["output_dir"]) / "ohlcv_raw"
        ohlcv_dir.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(
            {
                "date": pd.date_range("2026-05-01", periods=2, freq="D"),
                "open": [close - 1.5, close - 0.5],
                "high": [close - 0.5, close + 1.0],
                "low": [close - 2.0, close - 1.0],
                "close": [close - 1.0, close],
                "volume": [1000, 1200],
            }
        ).to_parquet(ohlcv_dir / "RELIANCE_ohlcv.parquet", index=False)

    def test_validate_eod_prices_uses_active_cfg_output_dir_and_zerodha_only_checks(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = self._cfg(tmpdir)
            self._write_ohlcv(cfg, close=100.0)

            with patch(_UNIVERSE_PATCH, return_value=["RELIANCE"]):
                report = validate_eod_prices(cfg)

            expected_dir = Path(cfg["output_dir"]) / "validation"
            self.assertEqual(len(report), 1)
            self.assertEqual(report.attrs["report_dir"], str(expected_dir))
            self.assertTrue(list(expected_dir.glob("eod_price_validation_*.csv")))
            self.assertFalse((Path(tmpdir) / "stocks" / "outputs" / "validation").exists())
            self.assertEqual(report.loc[0, "source"], "zerodha")
            self.assertEqual(report.loc[0, "status"], "ok")
            self.assertFalse(bool(report.loc[0, "flagged"]))
            self.assertNotIn("secondary_source", report.columns)
            self.assertNotIn("secondary_close", report.columns)

    def test_validate_eod_prices_flags_internal_ohlcv_quality_issue(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = self._cfg(tmpdir)
            ohlcv_dir = Path(cfg["output_dir"]) / "ohlcv_raw"
            ohlcv_dir.mkdir(parents=True, exist_ok=True)
            pd.DataFrame(
                {
                    "date": pd.date_range("2026-05-01", periods=2, freq="D"),
                    "open": [100.0, 101.0],
                    "high": [101.0, 99.0],
                    "low": [99.0, 100.0],
                    "close": [100.5, 102.0],
                    "volume": [1000, 1200],
                }
            ).to_parquet(ohlcv_dir / "RELIANCE_ohlcv.parquet", index=False)

            with patch(_UNIVERSE_PATCH, return_value=["RELIANCE"]):
                report = validate_eod_prices(cfg)

            self.assertEqual(report.loc[0, "status"], "flagged")
            self.assertTrue(bool(report.loc[0, "flagged"]))
            self.assertIn("high_below_ohlc", report.loc[0, "issues"])

    def test_enforce_eod_price_validation_blocks_flagged_ohlcv_issue(self):
        cfg = {
            "price_validation": {
                "enabled": True,
                "fail_on_flagged": True,
            }
        }
        report = pd.DataFrame(
            {
                "ticker": ["RELIANCE"],
                "flagged": [True],
                "issues": ["high_below_ohlc"],
            }
        )

        with self.assertRaisesRegex(RuntimeError, "flagged EOD price validation issues"):
            enforce_eod_price_validation(report, cfg)


if __name__ == "__main__":
    unittest.main()
