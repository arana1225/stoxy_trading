import pandas as pd
import yaml

instruments_path = 'data/instruments.csv'
output_yaml = 'stocks/config/stocks_config.yaml'

# Your preferred tickers
desired_tickers = [
    'RELIANCE', 'HDFCBANK', 'ICICIBANK', 'INFY', 'TCS', 'SBIN',
    'AXISBANK', 'KOTAKBANK', 'LT', 'ITC', 'BHARTIARTL', 'HINDUNILVR',
    'BAJFINANCE', 'ASIANPAINT', 'HCLTECH', 'MARUTI', 'TITAN',
    'SUNPHARMA', 'ONGC', 'POWERGRID', 'ULTRACEMCO', 'NTPC', 'NESTLEIND',
    'WIPRO', 'BAJAJFINSV', 'TATASTEEL', 'ADANIGREEN', 'M&M',
    'DIVISLAB', 'JSWSTEEL', 'EICHERMOT', 'TECHM', 'BRITANNIA',
    'COALINDIA', 'GRASIM', 'HDFCLIFE', 'INDUSINDBK', 'DRREDDY',
    'CIPLA', 'HEROMOTOCO', 'SBILIFE', 'BAJAJ_AUTO', 'SHREECEM',
    'APOLLOHOSP', 'UPL', 'BPCL', 'HINDALCO', 'DLF'
]

inst_df = pd.read_csv(instruments_path)
inst_df['norm'] = inst_df['tradingsymbol'].str.replace("-", "").str.upper()

valid_symbols, instrument_tokens, missing = [], {}, []

for ticker in desired_tickers:
    match = inst_df[inst_df['norm'] == ticker.replace("-", "").upper()]
    if not match.empty:
        zerodha_symbol = match.iloc[0]['tradingsymbol']
        token = int(match.iloc[0]['instrument_token'])
        valid_symbols.append(zerodha_symbol)
        instrument_tokens[zerodha_symbol] = token
    else:
        missing.append(ticker)

config = {
    'underlyings': valid_symbols,
    'instrument_tokens': instrument_tokens,
    'history_days': 365*5,
    'interval': 'day',
    'output_dir': 'stocks/outputs',
    'date_range': {'from': '2021-01-01', 'to': '2025-07-18'},
    'fetch_max_workers': 10,
    'news': {'from': '2021-01-01', 'to': '2025-07-18'}
}

with open(output_yaml, 'w') as f:
    yaml.dump(config, f, sort_keys=False)

print("✅ Config generated:", output_yaml)
print("⚠️ Missing symbols:", missing)
