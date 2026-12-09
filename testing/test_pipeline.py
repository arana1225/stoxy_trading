import os
import unittest
from datetime import datetime, timedelta

from dotenv import load_dotenv
from kiteconnect import KiteConnect


@unittest.skipUnless(
    os.getenv("RUN_LIVE_ZERODHA_TEST") == "1",
    "live Zerodha pipeline smoke test disabled; set RUN_LIVE_ZERODHA_TEST=1 to run",
)
class PipelineLiveEnvSmokeTest(unittest.TestCase):
    def test_fetch_recent_reliance_candles(self):
        load_dotenv()
        api_key = os.getenv("ZERODHA_API_KEY")
        access_token = os.getenv("ZERODHA_ACCESS_TOKEN")
        self.assertTrue(api_key)
        self.assertTrue(access_token)

        kite = KiteConnect(api_key=api_key)
        kite.set_access_token(access_token)

        instrument_token = 738561
        to_date = datetime.now()
        from_date = to_date - timedelta(days=2)
        data = kite.historical_data(
            instrument_token,
            from_date.strftime("%Y-%m-%d"),
            to_date.strftime("%Y-%m-%d"),
            "day",
        )
        self.assertIsInstance(data, list)


if __name__ == "__main__":
    unittest.main()
