import datetime
import pandas as pd
import os
from core.config import load_fno_config
from core.logging_utils import setup_logging
from core.zerodha_client import get_kite_client
from core.instruments import load_fo_instruments, contracts_for_underlying

logger = setup_logging("fno.fetch_ohlcv")

def fetch_fno_ohlcv(instrument_token: int, interval: str, from_date: datetime.date, to_date: datetime.date) -> pd.DataFrame:
    """Fetch historical OHLCV for a contract using Zerodha's API."""
    try:
        kite = get_kite_client()
        data = kite.historical_data(
            instrument_token=instrument_token,
            interval=interval,
            from_date=from_date,
            to_date=to_date,
            continuous=False
        )
        df = pd.DataFrame(data)
        if df.empty:
            logger.warning(f"No data for instrument_token={instrument_token} in {from_date}–{to_date}")
        else:
            logger.info(f"Fetched {len(df)} rows for instrument_token={instrument_token}")
        return df
    except Exception as e:
        logger.error(f"Failed to fetch OHLCV for instrument_token={instrument_token}: {e}")
        return pd.DataFrame()

def batch_fetch_all():
    cfg = load_fno_config()
    from_date = datetime.datetime.strptime(cfg['date_range']['from'], "%Y-%m-%d").date()
    to_date = datetime.datetime.strptime(cfg['date_range']['to'], "%Y-%m-%d").date()
    output_dir = os.path.join(cfg.get("output_dir", "./fno_data"), "ohlcv_raw")
    os.makedirs(output_dir, exist_ok=True)
    master_csv_path = cfg.get("master_csv_path", "NSE_FO.csv")
    df_fo = load_fo_instruments(master_csv_path)
    underlyings = cfg["underlyings"]
    intervals = cfg["intervals"] if "intervals" in cfg else [cfg["interval"]]

    for underlying in underlyings:
        contracts = contracts_for_underlying(df_fo, underlying)
        for _, row in contracts.iterrows():
            instrument_token = row["instrument_token"]
            contract_symbol = row["tradingsymbol"]
            expiry = str(row.get("expiry", ""))[:10]  # YYYY-MM-DD
            for interval in intervals:
                filename = f"{underlying}_{contract_symbol}_{expiry}_{interval}.parquet"
                file_path = os.path.join(output_dir, filename)
                if os.path.exists(file_path):
                    logger.info(f"Already exists, skipping: {file_path}")
                    continue
                df = fetch_fno_ohlcv(instrument_token, interval, from_date, to_date)
                if not df.empty:
                    df["underlying"] = underlying
                    df["contract"] = contract_symbol
                    df["expiry"] = expiry
                    df.to_parquet(file_path)
                    logger.info(f"Saved: {file_path}")

if __name__ == "__main__":
    batch_fetch_all()
