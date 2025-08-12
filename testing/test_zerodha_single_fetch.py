import os
import datetime
from dotenv import load_dotenv
from kiteconnect import KiteConnect

# Load env vars
load_dotenv()
api_key = os.getenv("ZERODHA_API_KEY")
api_secret = os.getenv("ZERODHA_API_SECRET")
access_token = os.getenv("ZERODHA_ACCESS_TOKEN")

kite = KiteConnect(api_key=api_key)
kite.set_access_token(access_token)

# You must know the instrument_token for your symbol (here: RELIANCE)
# Let's fetch it (for NSE): 
def get_instrument_token(symbol):
    instruments = kite.instruments("NSE")
    for ins in instruments:
        if ins["tradingsymbol"] == symbol:
            return ins["instrument_token"]
    raise Exception(f"Instrument token for {symbol} not found!")

symbol = "RELIANCE"
instrument_token = get_instrument_token(symbol)
print(f"Instrument token for {symbol}: {instrument_token}")

# Set a single day (as datetime.date objects)
date = datetime.date(2025, 7, 17)
from_date = to_date = date

try:
    candles = kite.historical_data(
        instrument_token,
        from_date,
        to_date + datetime.timedelta(days=1),  # Kite API is [from, to)
        interval="day"
    )
    print(f"\nOHLCV for {symbol} on {date}:\n{candles}")
except Exception as e:
    print(f"Error fetching data: {e}")
