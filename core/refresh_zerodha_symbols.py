import requests
import os

ZERODHA_INSTRUMENTS_URL = 'https://api.kite.trade/instruments'
ZERODHA_INSTRUMENTS_PATH = 'data/instruments.csv'

def download_instruments():
    response = requests.get(ZERODHA_INSTRUMENTS_URL)
    response.raise_for_status()
    with open(ZERODHA_INSTRUMENTS_PATH, 'wb') as f:
        f.write(response.content)
    print("✅ instruments.csv refreshed successfully.")

if __name__ == "__main__":
    os.makedirs('data', exist_ok=True)
    download_instruments()
