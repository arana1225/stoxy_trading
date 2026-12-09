import datetime
import os
import unittest

from dotenv import load_dotenv
from kiteconnect import KiteConnect


@unittest.skipUnless(
    os.getenv("RUN_LIVE_ZERODHA_TEST") == "1",
    "live Zerodha smoke test disabled; set RUN_LIVE_ZERODHA_TEST=1 to run",
)
class ZerodhaSingleFetchLiveTest(unittest.TestCase):
    def test_fetch_single_reliance_candle(self):
        load_dotenv()
        api_key = os.getenv("ZERODHA_API_KEY")
        access_token = os.getenv("ZERODHA_ACCESS_TOKEN")
        self.assertTrue(api_key)
        self.assertTrue(access_token)

        kite = KiteConnect(api_key=api_key)
        kite.set_access_token(access_token)

        instruments = kite.instruments("NSE")
        instrument_token = next(
            ins["instrument_token"]
            for ins in instruments
            if ins["tradingsymbol"] == "RELIANCE"
        )

        date = datetime.date(2025, 7, 17)
        candles = kite.historical_data(
            instrument_token,
            date,
            date + datetime.timedelta(days=1),
            interval="day",
        )
        self.assertIsInstance(candles, list)


if __name__ == "__main__":
    unittest.main()
