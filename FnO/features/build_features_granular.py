import pandas as pd
import numpy as np
import os
import json
from core.logging_utils import setup_logging
from core.config import load_fno_config
from FnO.features.orderbook_utils import extract_orderbook_features

logger = setup_logging("fno.build_features_granular")

def select_strikes(option_chain_df, underlying_price, num_otm=5):
    """
    Returns a dict mapping:
      "ATM_call", "ATM_put",
      "OTM_call_1" .. "OTM_call_n",
      "OTM_put_1" .. "OTM_put_n"
    to the corresponding 'tradingsymbol'.
    """
    # 1. Filter only one expiry (if multiple expiries, decide which one; often front‐month)
    expiry = option_chain_df['expiry'].min()
    oc = option_chain_df[option_chain_df['expiry'] == expiry]

    # 2. Split CE vs PE
    calls = oc[oc['option_type'].str.upper().str.endswith('CE')]
    puts = oc[oc['option_type'].str.upper().str.endswith('PE')]

    # 3. Compute distance from ATM strike
    calls['dist'] = (calls['strike'] - underlying_price).abs()
    puts['dist'] = (puts['strike'] - underlying_price).abs()

    # 4. Find ATM (minimum absolute distance)
    atm_call = calls.loc[calls['dist'].idxmin()]
    atm_put = puts.loc[puts['dist'].idxmin()]

    # 5. For OTM calls: strikes > underlying_price, sort ascending
    otm_calls = calls[calls['strike'] > underlying_price].sort_values('strike')
    # 6. For OTM puts: strikes < underlying_price, sort descending
    otm_puts = puts[puts['strike'] < underlying_price].sort_values('strike', ascending=False)

    result = {
        "ATM_call": atm_call['tradingsymbol'],
        "ATM_put": atm_put['tradingsymbol']
    }
    # 7. Pick top N OTM
    for i in range(num_otm):
        key_c = f"OTM_call_{i+1}"
        key_p = f"OTM_put_{i+1}"
        result[key_c] = otm_calls.iloc[i]['tradingsymbol'] if i < len(otm_calls) else None
        result[key_p] = otm_puts.iloc[i]['tradingsymbol'] if i < len(otm_puts) else None

    return result

def build_fno_features_granular(symbol, ohlcv_path, option_chain_path, orderbook_path, output_dir):
    try:
        # Load OHLCV (EOD/15min) with a timestamp column
        ohlcv_df = pd.read_parquet(ohlcv_path)  
        # Expect ohlcv_df has 'timestamp' and 'close' at least
        ohlcv_df = ohlcv_df.set_index('timestamp', drop=False)

        # Load full option chain with per-strike/timestamp fields
        option_chain_df = pd.read_parquet(option_chain_path)
        # Ensure chain has 'timestamp', 'tradingsymbol', 'strike', 'option_type', 'expiry', 'iv', 'delta', etc.
        option_chain_df['timestamp'] = pd.to_datetime(option_chain_df['timestamp'])

        # Load orderbook (can provide a single snapshot or time-aligned data)
        with open(orderbook_path) as f:
            orderbook = json.load(f)
        orderbook_feats = extract_orderbook_features(orderbook)  # same as previous example

        # Create an empty list to collect per-timestamp rows
        rows = []

        # Iterate over each timestamp in ohlcv_df
        for ts, ohlcv_row in ohlcv_df.iterrows():
            underlying_price = ohlcv_row['close']
            # Filter option chain to the same timestamp (or nearest prior timestamp)
            # E.g., use last available snapshot <= ts
            oc_snap = option_chain_df[option_chain_df['timestamp'] == ts]
            if oc_snap.empty:
                # If no exact match, try to find the last snapshot before ts
                oc_snap = option_chain_df[option_chain_df['timestamp'] <= ts]
                if oc_snap.empty:
                    logger.warning(f"No option chain data for {symbol} at {ts}")
                    continue
                oc_snap = oc_snap.iloc[-1:].copy()

            # Select strike-level symbols for features
            strike_map = select_strikes(oc_snap, underlying_price, num_otm=3)  # pick top 3 OTM for demo

            # Build feature dict starting from OHLCV row
            feat = {
                "timestamp": ts,
                "open": ohlcv_row["open"],
                "high": ohlcv_row["high"],
                "low": ohlcv_row["low"],
                "close": ohlcv_row["close"],
                "volume": ohlcv_row["volume"],
                **orderbook_feats
            }

            # For each selected strike, fetch its greeks/IV from oc_snap
            for key, tsym in strike_map.items():
                if tsym:
                    sub = oc_snap[oc_snap['tradingsymbol'] == tsym]
                    if not sub.empty:
                        sub = sub.iloc[0]
                        feat[f"{key}_iv"] = sub.get("iv", np.nan)
                        feat[f"{key}_delta"] = sub.get("delta", np.nan)
                        feat[f"{key}_gamma"] = sub.get("gamma", np.nan)
                        feat[f"{key}_vega"] = sub.get("vega", np.nan)
                        feat[f"{key}_theta"] = sub.get("theta", np.nan)
                    else:
                        # If strike not found (rare), fill NaN
                        feat.update({
                            f"{key}_iv": np.nan,
                            f"{key}_delta": np.nan,
                            f"{key}_gamma": np.nan,
                            f"{key}_vega": np.nan,
                            f"{key}_theta": np.nan,
                        })
                else:
                    # If no contract (e.g., fewer OTM strikes exist), fill NaN
                    feat.update({
                        f"{key}_iv": np.nan,
                        f"{key}_delta": np.nan,
                        f"{key}_gamma": np.nan,
                        f"{key}_vega": np.nan,
                        f"{key}_theta": np.nan,
                    })

            rows.append(feat)

        # Convert to DataFrame
        features_df = pd.DataFrame(rows).set_index("timestamp")
        # Forward‐fill or drop NaNs as needed
        features_df.fillna(method="ffill", inplace=True)

        file_path = os.path.join(output_dir, f"{symbol}_features_granular.parquet")
        features_df.to_parquet(file_path)
        logger.info(f"Granular features built and saved for {symbol}")
        return features_df

    except Exception as e:
        logger.error(f"Granular feature building failed for {symbol}: {e}")
        return pd.DataFrame()

def batch_build_features_granular():
    cfg = load_fno_config()
    output_dir = cfg.get("output_dir", "./fno_data")
    os.makedirs(output_dir, exist_ok=True)
    for symbol in cfg["underlyings"]:
        ohlcv_path = os.path.join(output_dir, "continuous", f"{symbol}_15minute.parquet")
        option_chain_path = os.path.join(output_dir, "option_chains", f"{symbol}_option_chain_{cfg['date_range']['to'].replace('-', '')}.parquet")
        orderbook_path = os.path.join(output_dir, "orderbooks", f"{symbol}_orderbook_latest.json")
        if not os.path.exists(ohlcv_path) or not os.path.exists(option_chain_path) or not os.path.exists(orderbook_path):
            logger.warning(f"Missing data files for {symbol}, skipping granular features.")
            continue
        build_fno_features_granular(symbol, ohlcv_path, option_chain_path, orderbook_path, output_dir)

if __name__ == "__main__":
    batch_build_features_granular()
