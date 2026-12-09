import os
import pandas as pd
import numpy as np
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.logging_utils import setup_logging
from core.zerodha_client import get_kite_client
from core.config import load_fno_config
from core.instruments import load_fo_instruments, contracts_for_underlying
from py_vollib.black_scholes.implied_volatility import implied_volatility
from py_vollib.black_scholes.greeks.analytical import delta, gamma, vega, theta

logger = setup_logging("fno.fetch_option_chain_aggregated")

def calc_greeks(row, spot_price, risk_free_rate=0.06):
    try:
        price = float(row['ltp']) if not pd.isnull(row['ltp']) else None
        strike = float(row['strike'])
        expiry = row['expiry']
        option_type = row['option_type'][-1].lower()  # 'c' or 'p'
        today = datetime.now()
        expiry_date = pd.to_datetime(expiry)
        t = (expiry_date - today).days / 365.0
        if t <= 0 or not price:
            return pd.Series([np.nan]*5, index=['iv','delta','gamma','vega','theta'])

        # Calculate Implied Volatility (IV)
        try:
            iv = implied_volatility(price, spot_price, strike, t, risk_free_rate, option_type)
        except Exception:
            iv = np.nan

        # Calculate Greeks (using BS formula)
        if not np.isnan(iv):
            d = delta(option_type, spot_price, strike, t, risk_free_rate, iv)
            g = gamma(option_type, spot_price, strike, t, risk_free_rate, iv)
            v = vega(option_type, spot_price, strike, t, risk_free_rate, iv)
            th = theta(option_type, spot_price, strike, t, risk_free_rate, iv)
        else:
            d, g, v, th = [np.nan]*4

        return pd.Series([iv, d, g, v, th], index=['iv','delta','gamma','vega','theta'])
    except Exception as e:
        logger.warning(f"Error in Greek calculation: {e}")
        return pd.Series([np.nan]*5, index=['iv','delta','gamma','vega','theta'])

def fetch_single_option(kite, contract, spot):
    token = contract['instrument_token']
    tradingsymbol = contract['tradingsymbol']
    strike = contract['strike']
    option_type = contract.get('instrument_type', contract.get('segment', ''))  # OPTIDX/OPTSTK
    expiry = contract['expiry']
    ltp = None
    oi = None
    try:
        ltp_data = kite.ltp([token])
        ltp = ltp_data[str(token)]['last_price']
    except Exception as e:
        logger.warning(f"Failed to fetch LTP for {tradingsymbol}: {e}")
    try:
        depth = kite.quote(token)
        oi = depth[str(token)]['oi'] if 'oi' in depth[str(token)] else None
    except Exception as e:
        logger.warning(f"Could not fetch OI for {tradingsymbol}: {e}")
    return {
        "tradingsymbol": tradingsymbol,
        "strike": strike,
        "option_type": option_type,
        "expiry": expiry,
        "instrument_token": token,
        "ltp": ltp,
        "oi": oi
    }

def aggregate_option_chain(kite, contracts_df, spot, max_workers=8):
    """Aggregate LTP, OI, etc., for each option contract into a chain. Uses ThreadPoolExecutor."""
    rows = []
    contracts = [row for _, row in contracts_df.iterrows()]
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(fetch_single_option, kite, contract, spot) for contract in contracts]
        for f in as_completed(futures):
            try:
                rows.append(f.result())
            except Exception as e:
                logger.warning(f"Option contract fetch failed: {e}")
    chain_df = pd.DataFrame(rows)
    if not chain_df.empty:
        greeks_df = chain_df.apply(lambda row: calc_greeks(row, spot), axis=1)
        chain_df = pd.concat([chain_df, greeks_df], axis=1)
    return chain_df

def batch_fetch_option_chains():
    cfg = load_fno_config()
    output_dir = os.path.join(cfg.get("output_dir", "./fno_data"), "option_chains")
    os.makedirs(output_dir, exist_ok=True)
    master_csv_path = cfg.get("master_csv_path", "NSE_FO.csv")
    df_fo = load_fo_instruments(master_csv_path)
    underlyings = cfg["underlyings"]

    kite = get_kite_client()
    for underlying in underlyings:
        try:
            spot_symbol = f"NSE:{underlying}"
            spot = kite.ltp(spot_symbol)[spot_symbol]["last_price"]
        except Exception as e:
            logger.error(f"Could not fetch spot price for {underlying}: {e}")
            continue

        contracts = contracts_for_underlying(df_fo, underlying)
        expiries = contracts['expiry'].drop_duplicates().sort_values()
        for expiry in expiries:
            contracts_expiry = contracts[contracts['expiry'] == expiry]
            oc_contracts = contracts_expiry[
                contracts_expiry['segment'].str.contains('OPT', na=False)
            ]
            if oc_contracts.empty:
                logger.info(f"No option contracts for {underlying} expiry {expiry}")
                continue
            file_path = os.path.join(
                output_dir, f"{underlying}_option_chain_{expiry.strftime('%Y%m%d')}.parquet"
            )
            if os.path.exists(file_path):
                logger.info(f"Already exists, skipping: {file_path}")
                continue
            chain_df = aggregate_option_chain(kite, oc_contracts, spot, max_workers=8)
            if not chain_df.empty:
                chain_df["underlying"] = underlying
                chain_df["expiry"] = expiry
                chain_df.to_parquet(file_path)
                logger.info(f"Saved {file_path}")

if __name__ == "__main__":
    batch_fetch_option_chains()
