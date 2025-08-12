# core/market_data.py

import pandas as pd

def get_actual_prices(
    symbol: str,
    date: pd.Timestamp,
    horizon_days: int,
    price_col: str,
    data_source: pd.DataFrame
) -> float:
    """
    Returns the actual future price for the given stock, date, and horizon.
    data_source: DataFrame containing at least 'date' and price_col columns.
    """
    idx = data_source.index[data_source['date'] == date]
    if not idx.any():
        return None  # or raise Exception if strict
    target_idx = idx[0] + horizon_days
    if target_idx >= len(data_source):
        return None
    return data_source.iloc[target_idx][price_col]
