# test_pipeline_env_check.py

from dotenv import load_dotenv, find_dotenv
import os

print("Loading .env from:", find_dotenv())
load_dotenv()
print("ZERODHA_API_KEY =", os.getenv("ZERODHA_API_KEY"))
print("ZERODHA_ACCESS_TOKEN =", os.getenv("ZERODHA_ACCESS_TOKEN"))

from kiteconnect import KiteConnect

api_key = os.getenv("ZERODHA_API_KEY")
access_token = os.getenv("ZERODHA_ACCESS_TOKEN")

kite = KiteConnect(api_key=api_key)
kite.set_access_token(access_token)

instrument_token = 738561  # RELIANCE, as in your example

from datetime import datetime, timedelta
to_date = datetime.now()
from_date = to_date - timedelta(days=2)

try:
    data = kite.historical_data(
        instrument_token,
        from_date.strftime('%Y-%m-%d'),
        to_date.strftime('%Y-%m-%d'),
        "day"
    )
    print("Data for RELIANCE:", data)
except Exception as e:
    print("❌ Error fetching data in pipeline context:", e)
