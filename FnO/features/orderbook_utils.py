# stoxy-model-training/fno/features/orderbook_utils.py
import numpy as np

def extract_orderbook_features(orderbook):
    buy_depth  = orderbook.get('depth', {}).get('buy', [])
    sell_depth = orderbook.get('depth', {}).get('sell', [])
    buy_qty    = sum(e.get('quantity', 0) for e in buy_depth)
    sell_qty   = sum(e.get('quantity', 0) for e in sell_depth)
    best_bid   = buy_depth[0].get('price')  if buy_depth  else np.nan
    best_ask   = sell_depth[0].get('price') if sell_depth else np.nan
    spread     = (best_ask - best_bid)     if not (np.isnan(best_ask) or np.isnan(best_bid)) else np.nan
    return {
        'buy_qty': buy_qty,
        'sell_qty': sell_qty,
        'best_bid': best_bid,
        'best_ask': best_ask,
        'spread':   spread
    }
