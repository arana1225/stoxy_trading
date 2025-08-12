import pandas as pd
import numpy as np
import os
import json

from core.logging_utils import setup_logging
from core.config       import load_fno_config
from FnO.features.orderbook_utils import extract_orderbook_features


logger = setup_logging("fno.build_features")

def extract_orderbook_features(orderbook):
    """Extract simple features from Zerodha orderbook (market depth)."""
    try:
        # Zerodha's depth is a dict with 'buy' and 'sell' lists (usually top 5)
        buy_depth = orderbook.get('depth', {}).get('buy', [])
        sell_depth = orderbook.get('depth', {}).get('sell', [])
        # Compute aggregate features (total quantity, best price, spread)
        buy_qty = sum([entry.get('quantity', 0) for entry in buy_depth])
        sell_qty = sum([entry.get('quantity', 0) for entry in sell_depth])
        best_bid = buy_depth[0].get('price') if buy_depth else np.nan
        best_ask = sell_depth[0].get('price') if sell_depth else np.nan
        spread = best_ask - best_bid if not (np.isnan(best_ask) or np.isnan(best_bid)) else np.nan
        return {
            'buy_qty': buy_qty,
            'sell_qty': sell_qty,
            'best_bid': best_bid,
            'best_ask': best_ask,
            'spread': spread
        }
    except Exception as e:
        logger.error(f"Error extracting orderbook features: {e}")
        return {
            'buy_qty': np.nan, 'sell_qty': np.nan,
            'best_bid': np.nan, 'best_ask': np.nan,
            'spread': np.nan
        }

def build_FnO_features_aggregated(symbol, ohlcv_path, option_chain_path, orderbook_path, output_dir):
    try:
        ohlcv_df = pd.read_parquet(ohlcv_path)
        option_chain_df = pd.read_parquet(option_chain_path)
        with open(orderbook_path) as f:
            orderbook = json.load(f)
        orderbook_feats = extract_orderbook_features(orderbook)

        # Prefer real greeks/IV if present
        feature_fields = ['open_interest', 'iv', 'delta', 'gamma', 'vega', 'theta']
        feature_dict = {}
        for field in feature_fields:
            # Find a field in option_chain_df (usually per strike/expiry)
            if field in option_chain_df.columns:
                # For simplicity, take ATM (closest to spot) or aggregate as needed
                series = option_chain_df[field]
                # Here, you could do something more sophisticated, e.g., ATM, average, etc.
                feature_dict[field] = series.mean() if not series.empty else np.nan
            else:
                feature_dict[field] = np.nan

        # Combine all features into one DataFrame (add to each OHLCV row)
        # This is a simplification: for real models, align by timestamp/interval if needed!
        for k, v in orderbook_feats.items():
            ohlcv_df[k] = v
        for k, v in feature_dict.items():
            ohlcv_df[k] = v

        file_path = os.path.join(output_dir, f"{symbol}_features.parquet")
        ohlcv_df.to_parquet(file_path)
        logger.info(f"Features built and saved for {symbol}")
        return ohlcv_df
    except Exception as e:
        logger.error(f"Feature building failed for {symbol}: {e}")
        return pd.DataFrame()

def batch_build_features():
    cfg = load_fno_config()
    output_dir = cfg.get("output_dir", "./fno_data")
    os.makedirs(output_dir, exist_ok=True)
    for symbol in cfg["symbols"]:
        ohlcv_path = os.path.join(output_dir, f"{symbol}_15minute.parquet")
        # Find most recent option_chain and orderbook (supports per-expiry filenames)
        try:
            option_chain_files = [f for f in os.listdir(os.path.join(output_dir, "option_chains")) if f.startswith(symbol)]
            orderbook_files = [f for f in os.listdir(os.path.join(output_dir, "orderbooks")) if f.startswith(symbol)]
            option_chain_path = os.path.join(output_dir, "option_chains", sorted(option_chain_files)[-1]) if option_chain_files else None
            orderbook_path = os.path.join(output_dir, "orderbooks", sorted(orderbook_files)[-1]) if orderbook_files else None
            if not option_chain_path or not orderbook_path:
                logger.warning(f"Missing files for {symbol}, skipping.")
                continue
        except Exception as e:
            logger.error(f"Failed to locate option_chain/orderbook for {symbol}: {e}")
            continue
        build_FnO_features_aggregated(symbol, ohlcv_path, option_chain_path, orderbook_path, output_dir)

if __name__ == "__main__":
    batch_build_features()
