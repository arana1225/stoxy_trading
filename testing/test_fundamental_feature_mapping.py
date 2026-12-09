import unittest

import pandas as pd

from stocks.features.build_fundamental_features import _prepare_fundamentals_frame


class FundamentalFeatureMappingTest(unittest.TestCase):
    def test_prepare_fundamentals_frame_maps_yfinance_title_case_columns(self):
        raw = pd.DataFrame(
            {
                "date": ["2024-09-30", "2024-12-31"],
                "ticker": ["RELIANCE", "RELIANCE"],
                "Total Revenue": [1000.0, 1200.0],
                "Net Income": [100.0, 150.0],
                "EBIT": [160.0, 210.0],
                "EBITDA": [190.0, 240.0],
                "Depreciation And Amortization": [30.0, 30.0],
                "Operating Cash Flow": [130.0, 180.0],
                "Current Assets": [500.0, 550.0],
                "Current Liabilities": [250.0, 275.0],
                "Total Assets": [2000.0, 2200.0],
                "Stockholders Equity": [1000.0, 1100.0],
                "Total Debt": [400.0, 420.0],
                "Cash And Cash Equivalents": [80.0, 90.0],
                "Basic EPS": [10.0, 12.0],
            }
        )

        prepared = _prepare_fundamentals_frame(raw)

        self.assertEqual(prepared.loc[0, "fund_revenue"], 1000.0)
        self.assertEqual(prepared.loc[0, "fund_net_income"], 100.0)
        self.assertEqual(prepared.loc[0, "fund_ebit"], 160.0)
        self.assertEqual(prepared.loc[0, "fund_ebitda"], 190.0)
        self.assertEqual(prepared.loc[0, "fund_current_ratio"], 2.0)
        self.assertEqual(prepared.loc[0, "fund_debt_to_equity"], 0.4)
        self.assertAlmostEqual(prepared.loc[1, "fund_revenue_qoq"], 0.2)


if __name__ == "__main__":
    unittest.main()
