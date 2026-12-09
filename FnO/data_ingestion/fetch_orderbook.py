import os
import json
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.logging_utils import setup_logging
from core.zerodha_client import get_kite_client
from core.config import load_fno_config
from core.instruments import load_fo_instruments, contracts_for_underlying

logger = setup_logging("fno.fetch_orderbook")

def fetch_orderbook(symbol: str, token: int):
    try:
        kite = get_kite_client()
        ltp_data = kite.ltp([token])
        ltp = ltp_data[str(token)]['last_price'] if str(token) in ltp_data else None
        # Kite's `quote` includes market depth (orderbook)
        quote_data = kite.quote([token])
        depth = quote_data[str(token)]['depth'] if str(token) in quote_data else None
        logger.info(f"Fetched orderbook for {symbol} ({token})")
        return {
            "symbol": symbol,
            "instrument_token": token,
            "ltp": ltp,
            "depth": depth,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"Failed to fetch orderbook for {symbol} ({token}): {e}")
        return {}

def batch_fetch_orderbooks():
    cfg = load_fno_config()
    output_dir = os.path.join(cfg.get("output_dir", "./fno_data"), "orderbooks")
    os.makedirs(output_dir, exist_ok=True)
    master_csv_path = cfg.get("master_csv_path", "NSE_FO.csv")
    df_fo = load_fo_instruments(master_csv_path)
    underlyings = cfg["underlyings"]

    results = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = []
        for underlying in underlyings:
            contracts = contracts_for_underlying(df_fo, underlying)
            # You may want to filter contracts further (e.g., only current expiry, or only futures, etc)
            for _, contract in contracts.iterrows():
                token = contract['instrument_token']
                symbol = contract['tradingsymbol']
                futures.append(executor.submit(fetch_orderbook, symbol, token))
        for f in as_completed(futures):
            result = f.result()
            if result:
                results.append(result)
                file_path = os.path.join(
                    output_dir, f"{result['symbol']}_{result['instrument_token']}_orderbook_{datetime.now().strftime('%Y%m%d%H%M%S')}.json"
                )
                with open(file_path, "w") as f_json:
                    json.dump(result, f_json)
                logger.info(f"Saved {file_path}")

if __name__ == "__main__":
    batch_fetch_orderbooks()
