import os
import requests
import pandas as pd
from core.config import load_stocks_config, get_universe
from dotenv import load_dotenv
from core.logging_utils import setup_logging

load_dotenv()
logger = setup_logging("stocks.fetch_insider_transactions")

FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY")
FINNHUB_UNAVAILABLE = False
DEFAULT_INSIDER_LOOKBACK_YEARS = 5
NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-insider-trading",
}
INSIDER_OUTPUT_COLUMNS = [
    "symbol",
    "company",
    "personName",
    "personCategory",
    "transactionDate",
    "change",
    "rawChange",
    "transactionPrice",
    "transactionValue",
    "transactionType",
    "acquisitionMode",
    "securityType",
    "exchange",
    "befAcqSharesNo",
    "afterAcqSharesNo",
    "befAcqSharesPer",
    "afterAcqSharesPer",
    "intimationDate",
    "publishedAt",
    "annexure",
    "disclosureId",
    "filingId",
    "xbrl",
    "remarks",
    "source",
    "source_symbol",
]


def _ticker_candidates(ticker: str) -> list[str]:
    return [f"{ticker}.NS", f"{ticker}.BO", ticker]


def _finnhub_symbol_candidates(ticker: str) -> list[str]:
    return [f"NSE:{ticker}", ticker]


def _clean_scalar(value, default=None):
    if value is None:
        return default
    if isinstance(value, str):
        stripped = value.strip()
        if stripped in {"", "-", "NA", "Nil", "null", "None"}:
            return default
        return stripped
    return value


def _to_float(value, default=0.0) -> float:
    cleaned = _clean_scalar(value, None)
    if cleaned is None:
        return float(default)
    try:
        return float(str(cleaned).replace(",", ""))
    except Exception:
        return float(default)


def _signed_quantity(transaction_type: str, quantity: float) -> float:
    tx = (transaction_type or "").strip().lower()
    if tx in {"sell", "market sale", "pledge", "pledge creation", "pledge invoke", "invocation of pledge"}:
        return -abs(quantity)
    if tx in {"buy", "pledge revoke", "revokation of pledge", "release of pledge"}:
        return abs(quantity)
    return abs(quantity)


def _normalize_nse_row(row: dict) -> dict | None:
    symbol = _clean_scalar(row.get("symbol"))
    transaction_date = _clean_scalar(
        row.get("acqtoDt")) or _clean_scalar(row.get("acqfromDt"))
    if not symbol or not transaction_date:
        return None

    quantity = _to_float(row.get("secAcq"), 0.0)
    transaction_type = _clean_scalar(row.get("tdpTransactionType"), "UNKNOWN")
    signed_change = _signed_quantity(transaction_type, quantity)

    sec_value = _to_float(row.get("secVal"), 0.0)
    buy_value = _to_float(row.get("buyValue"), 0.0)
    sell_value = _to_float(row.get("sellValue"), 0.0)
    transaction_value = sec_value or buy_value or sell_value
    transaction_price = transaction_value / \
        quantity if quantity > 0 and transaction_value > 0 else 0.0

    return {
        "symbol": symbol,
        "company": _clean_scalar(row.get("company")),
        "personName": _clean_scalar(row.get("acqName")),
        "personCategory": _clean_scalar(row.get("personCategory")),
        "transactionDate": transaction_date,
        "change": signed_change,
        "rawChange": quantity,
        "transactionPrice": transaction_price,
        "transactionValue": transaction_value,
        "transactionType": transaction_type,
        "acquisitionMode": _clean_scalar(row.get("acqMode")),
        "securityType": _clean_scalar(row.get("secType")),
        "exchange": _clean_scalar(row.get("exchange")),
        "befAcqSharesNo": _clean_scalar(row.get("befAcqSharesNo")),
        "afterAcqSharesNo": _clean_scalar(row.get("afterAcqSharesNo")),
        "befAcqSharesPer": _to_float(row.get("befAcqSharesPer"), 0.0),
        "afterAcqSharesPer": _to_float(row.get("afterAcqSharesPer"), 0.0),
        "intimationDate": _clean_scalar(row.get("intimDt")),
        "publishedAt": _clean_scalar(row.get("date")),
        "annexure": _clean_scalar(row.get("anex")),
        "disclosureId": _clean_scalar(row.get("did")),
        "filingId": _clean_scalar(row.get("pid")),
        "xbrl": _clean_scalar(row.get("xbrl")),
        "remarks": _clean_scalar(row.get("remarks")),
        "source": "nse_official",
        "source_symbol": symbol,
    }


def _fetch_nse_insider_transactions(ticker: str, start: str, end: str) -> list[dict]:
    session = requests.Session()
    try:
        session.get("https://www.nseindia.com",
                    headers=NSE_HEADERS, timeout=20)
        response = session.get(
            "https://www.nseindia.com/api/corporates-pit",
            params={
                "symbol": ticker,
                "from_date": pd.to_datetime(start).strftime("%d-%m-%Y"),
                "to_date": pd.to_datetime(end).strftime("%d-%m-%Y"),
            },
            headers=NSE_HEADERS,
            timeout=30,
        )
    except Exception as exc:
        logger.warning(
            "%s: official NSE insider request failed: %s", ticker, exc)
        return []

    if response.status_code != 200:
        logger.warning(
            "%s: official NSE insider API returned status %s", ticker, response.status_code
        )
        return []

    try:
        payload = response.json()
    except Exception as exc:
        logger.warning(
            "%s: official NSE insider API did not return JSON: %s", ticker, exc)
        return []

    rows = payload.get("data", []) or []
    normalized = []
    for row in rows:
        normalized_row = _normalize_nse_row(row)
        if normalized_row is not None:
            normalized.append(normalized_row)

    if not normalized:
        return []

    df = pd.DataFrame(normalized)
    df["transactionDate"] = pd.to_datetime(
        df["transactionDate"], errors="coerce")
    df = df.dropna(subset=["transactionDate"])
    if df.empty:
        return []

    df = df.sort_values(["transactionDate", "disclosureId", "filingId"])
    df = df.drop_duplicates(
        subset=["disclosureId", "filingId", "personName", "transactionDate", "rawChange"])
    return df.to_dict("records")


def _insider_window(start, end) -> tuple[str, str]:
    end_ts = pd.to_datetime(end or pd.Timestamp.utcnow().date())
    backfill_start = end_ts - \
        pd.DateOffset(years=DEFAULT_INSIDER_LOOKBACK_YEARS)
    if start:
        start_ts = pd.to_datetime(start)
        start_ts = max(start_ts, backfill_start)
    else:
        start_ts = backfill_start
    return start_ts.strftime("%Y-%m-%d"), end_ts.strftime("%Y-%m-%d")


def _disable_finnhub(status_code: int) -> None:
    global FINNHUB_UNAVAILABLE
    if FINNHUB_UNAVAILABLE:
        return
    if status_code in {401, 403}:
        FINNHUB_UNAVAILABLE = True
        logger.warning(
            "Disabling Finnhub insider fallback for this run after HTTP %s. Falling back to official NSE only.",
            status_code,
        )


def fetch_insider_transactions(ticker, start, end):
    start, end = _insider_window(start, end)

    official_rows = _fetch_nse_insider_transactions(ticker, start, end)
    if official_rows:
        return official_rows

    if not FINNHUB_API_KEY or FINNHUB_UNAVAILABLE:
        logger.warning(
            "%s: FINNHUB_API_KEY missing, fallback insider source unavailable.", ticker)
        return []

    for symbol in _finnhub_symbol_candidates(ticker):
        url = f"https://finnhub.io/api/v1/stock/insider-transactions?symbol={symbol}&from={start}&to={end}&token={FINNHUB_API_KEY}"
        try:
            resp = requests.get(url, timeout=20)
        except Exception as exc:
            logger.warning("%s: request failed for %s: %s",
                           ticker, symbol, exc)
            continue
        if resp.status_code != 200:
            _disable_finnhub(resp.status_code)
            logger.warning(
                f"{ticker}: Finnhub fallback insider API returned status {resp.status_code} for {symbol}")
            if FINNHUB_UNAVAILABLE:
                break
            continue
        try:
            json_data = resp.json()
            data = json_data.get("data", [])
            if data:
                for row in data:
                    row.setdefault("symbol", ticker)
                    row.setdefault("source", "finnhub")
                    row.setdefault("source_symbol", symbol)
                return data
        except Exception as e:
            logger.warning(
                f"{ticker}: Finnhub insider API did not return JSON for {symbol}: {e}")
    return []


def batch_fetch_insider_transactions(cfg: dict | None = None):
    cfg = cfg or load_stocks_config()
    tickers = get_universe(cfg)
    start = cfg["date_range"]["from"]
    end = cfg["date_range"].get(
        "to") or pd.Timestamp.utcnow().strftime("%Y-%m-%d")

    out_dir = os.path.join(cfg["output_dir"], "insider_transactions")
    os.makedirs(out_dir, exist_ok=True)

    for ticker in tickers:
        insider_data = fetch_insider_transactions(ticker, start, end)
        if not insider_data:
            logger.warning(
                f"{ticker}: no insider transactions data from primary or fallback sources.")
        insider_df = pd.DataFrame(insider_data)
        if insider_df.empty:
            insider_df = pd.DataFrame(columns=INSIDER_OUTPUT_COLUMNS)
        else:
            insider_df = insider_df.reindex(columns=INSIDER_OUTPUT_COLUMNS)
        insider_df.to_parquet(
            f"{out_dir}/{ticker}_insiders.parquet", index=False)
        logger.info(f"{ticker}: insider transactions saved.")
