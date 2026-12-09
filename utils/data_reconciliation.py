
import logging

def reconcile_ohlcv(yahoo_df, finnhub_price):
    if yahoo_df.empty or 'c' not in finnhub_price:
        logging.warning("Missing data from either Yahoo or Finnhub")
        return yahoo_df

    latest_date = yahoo_df['Date'].max()
    finnhub_close = finnhub_price['c']

    yahoo_close = yahoo_df.loc[yahoo_df['Date'] == latest_date, 'Close'].values[0]
    diff_percent = abs(finnhub_close - yahoo_close) / yahoo_close * 100

    if diff_percent < 1:
        yahoo_df.loc[yahoo_df['Date'] == latest_date, 'Close'] = (finnhub_close + yahoo_close) / 2
        logging.info(f"Data reconciled: diff {diff_percent:.2f}%")
    else:
        logging.warning(f"Discrepancy too high ({diff_percent:.2f}%), using Yahoo data")

    return yahoo_df
