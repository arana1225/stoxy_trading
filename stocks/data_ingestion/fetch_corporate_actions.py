import os
import re
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd
import requests
import yfinance as yf
from core.config import load_stocks_config, get_universe
from dotenv import load_dotenv
from core.logging_utils import setup_logging
from stocks.data_ingestion.bse_adapter import fetch_bse_historical_actions

load_dotenv()
logger = setup_logging("stocks.fetch_corporate_actions")

DEFAULT_CORPORATE_ACTIONS_LOOKBACK_YEARS = 15
NSE_OFFICIAL_LOOKBACK_DAYS = 120
BSE_MAX_LOOKBACK_YEARS = 20
NSE_CORPORATE_ACTIONS_FEED_URL = "https://nsearchives.nseindia.com/content/RSS/Corporate_action.xml"
NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/xml,text/xml,application/rss+xml,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-actions",
}
COMPANY_SUFFIX_TOKENS = {"LIMITED", "LTD", "LIMITED.", "LTD.", "THE"}
BSE_DIVIDEND_TOKENS = ("DIVIDEND", "INTERIM DIVIDEND",
                       "FINAL DIVIDEND", "SPECIAL DIVIDEND")
BSE_SPLIT_TOKENS = ("STOCK SPLIT", "SPLIT", "SUB-DIVISION", "SUB DIVISION")
DIVIDEND_OUTPUT_COLUMNS = [
    "date",
    "amount",
    "purpose",
    "record_date",
    "face_value",
    "series",
    "company_name",
    "source",
    "source_symbol",
    "published_at",
]
SPLIT_OUTPUT_COLUMNS = [
    "date",
    "ratio",
    "purpose",
    "record_date",
    "face_value",
    "series",
    "company_name",
    "source",
    "source_symbol",
    "published_at",
]


def _to_naive_timestamp(value) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tzinfo is not None:
        ts = ts.tz_convert(None)
    return ts


def _to_naive_series(series: pd.Series) -> pd.Series:
    series = pd.to_datetime(series, errors="coerce")
    tz = getattr(series.dt, "tz", None)
    if tz is not None:
        series = series.dt.tz_convert(None)
    return series


def _actions_window(start, end) -> tuple[pd.Timestamp, pd.Timestamp]:
    end_ts = _to_naive_timestamp(end or pd.Timestamp.utcnow().date())
    backfill_start = end_ts - \
        pd.DateOffset(years=DEFAULT_CORPORATE_ACTIONS_LOOKBACK_YEARS)
    if start:
        start_ts = _to_naive_timestamp(start)
        return max(start_ts, backfill_start), end_ts
    return backfill_start, end_ts


def _ticker_candidates(ticker: str) -> list[str]:
    return [f"{ticker}.NS", f"{ticker}.BO", ticker]


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _normalize_company_name(name: str | None) -> str:
    cleaned = (name or "").upper().replace("&", " AND ")
    cleaned = re.sub(r"[^A-Z0-9 ]+", " ", cleaned)
    tokens = [token for token in cleaned.split(
    ) if token and token not in COMPANY_SUFFIX_TOKENS]
    return " ".join(tokens)


def _load_company_name_map(tickers: list[str]) -> dict[str, str]:
    instruments_path = _project_root() / "data" / "instruments.csv"
    if not instruments_path.exists():
        return {}

    try:
        instruments = pd.read_csv(instruments_path, usecols=[
                                  "tradingsymbol", "name", "exchange", "segment", "instrument_type"])
    except Exception as exc:
        logger.warning(
            "Failed to load instruments.csv for corporate-actions mapping: %s", exc)
        return {}

    subset = instruments[
        (instruments["exchange"] == "NSE")
        & (instruments["segment"] == "NSE")
        & (instruments["instrument_type"] == "EQ")
        & (instruments["tradingsymbol"].isin(tickers))
    ]

    mapping: dict[str, str] = {}
    for row in subset.itertuples(index=False):
        normalized = _normalize_company_name(getattr(row, "name", None))
        if normalized and normalized not in mapping:
            mapping[normalized] = row.tradingsymbol
    return mapping


def _match_company_to_ticker(company_name: str, name_map: dict[str, str]) -> str | None:
    normalized = _normalize_company_name(company_name)
    if not normalized:
        return None
    if normalized in name_map:
        return name_map[normalized]

    candidates = []
    for mapped_name, ticker in name_map.items():
        score = SequenceMatcher(None, normalized, mapped_name).ratio()
        if normalized in mapped_name or mapped_name in normalized:
            score += 0.05
        candidates.append((min(score, 1.0), ticker))

    if not candidates:
        return None

    candidates.sort(reverse=True)
    best_score, best_ticker = candidates[0]
    second_score = candidates[1][0] if len(candidates) > 1 else 0.0
    if best_score >= 0.9 and (best_score - second_score) >= 0.03:
        return best_ticker
    return None


def _parse_nse_date(value: str | None) -> pd.Timestamp:
    if not value:
        return pd.NaT
    return pd.to_datetime(value, format="%d-%b-%Y", errors="coerce")


def _parse_nse_published_at(value: str | None) -> pd.Timestamp:
    if not value:
        return pd.NaT
    return pd.to_datetime(value, format="%d-%b-%Y %H:%M:%S", errors="coerce")


def _filter_event_rows_by_window(rows: list[dict], start, end) -> list[dict]:
    if not rows:
        return []
    start_ts, end_ts = _actions_window(start, end)
    filtered = []
    for row in rows:
        event_date = _to_naive_timestamp(row["date"])
        if start_ts <= event_date <= end_ts:
            filtered.append({**row, "date": event_date})
    return filtered


def _parse_nse_description(description: str | None) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw_part in (description or "").split("|"):
        part = raw_part.strip()
        if ":" not in part:
            continue
        key, value = part.split(":", 1)
        result[key.strip().upper()] = value.strip()
    return result


def _extract_dividend_amount(purpose: str | None) -> float | None:
    text = (purpose or "").upper()
    if "DIVIDEND" not in text:
        return None
    match = re.search(
        r"(?:RS?|RE)\s*\.?\s*([0-9]+(?:\.[0-9]+)?)\s*PER\s+SHARE", text)
    if not match:
        return None
    return float(match.group(1))


def _extract_split_ratio(purpose: str | None, face_value: str | None) -> float | None:
    text = " ".join(filter(None, [purpose, face_value])).upper()
    if not any(token in text for token in ("SPLIT", "STOCK SPLIT", "SUB-DIVISION", "SUB DIVISION")):
        return None

    from_to = re.search(
        r"FROM\s*(?:RS?|RE)?\s*\.?\s*([0-9]+(?:\.[0-9]+)?)\s*(?:/-)?\s*TO\s*(?:RS?|RE)?\s*\.?\s*([0-9]+(?:\.[0-9]+)?)",
        text,
    )
    if from_to:
        from_value = float(from_to.group(1))
        to_value = float(from_to.group(2))
        if to_value > 0:
            return from_value / to_value

    ratio_match = re.search(
        r"([0-9]+(?:\.[0-9]+)?)\s*[:/]\s*([0-9]+(?:\.[0-9]+)?)", text)
    if ratio_match:
        left = float(ratio_match.group(1))
        right = float(ratio_match.group(2))
        if right > 0:
            return left / right
    return None


def _parse_bse_timestamp(value: str | None) -> pd.Timestamp:
    if not value:
        return pd.NaT
    return pd.to_datetime(value, errors="coerce")


def _bse_text_blob(row: pd.Series) -> str:
    fields = [
        row.get("NEWSSUB"),
        row.get("HEADLINE"),
        row.get("MORE"),
        row.get("CATEGORYNAME"),
    ]
    return " | ".join(str(value) for value in fields if value not in (None, "", "nan")).upper()


def _extract_bse_record_date(text: str) -> pd.Timestamp:
    patterns = [
        r"RECORD\s+DATE\s*[:\-]?\s*([0-9]{1,2}[\-/.][0-9]{1,2}[\-/.][0-9]{2,4})",
        r"RECORD\s+DATE\s*[:\-]?\s*([0-9]{1,2}\s+[A-Z]{3,9}\s+[0-9]{4})",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return pd.to_datetime(match.group(1), errors="coerce", dayfirst=True)
    return pd.NaT


def _fetch_official_historical_actions(tickers: list[str], start, end) -> dict:
    result = {
        "feed_ok": False,
        "matched_tickers": set(),
        "rows_scanned": 0,
        "dividends": {ticker: [] for ticker in tickers},
        "splits": {ticker: [] for ticker in tickers},
    }
    start_ts, end_ts = _actions_window(start, end)
    max_backfill = end_ts - pd.DateOffset(years=BSE_MAX_LOOKBACK_YEARS)
    if start_ts < max_backfill:
        start_ts = max_backfill

    raw = fetch_bse_historical_actions(
        start_ts.to_pydatetime(), end_ts.to_pydatetime())
    if raw.empty:
        return result

    result["feed_ok"] = True
    result["rows_scanned"] = len(raw)
    name_map = _load_company_name_map(tickers)
    if not name_map:
        return result

    for row in raw.itertuples(index=False):
        row_dict = row._asdict()
        company_name = row_dict.get(
            "company_name") or row_dict.get("SLONGNAME")
        ticker = _match_company_to_ticker(company_name, name_map)
        if not ticker:
            continue

        text = _bse_text_blob(pd.Series(row_dict))
        published_at = _parse_bse_timestamp(row_dict.get(
            "NEWS_DT") or row_dict.get("DT_TM") or row_dict.get("DissemDT"))
        event_date = published_at.normalize() if not pd.isna(published_at) else pd.NaT
        record_date = _extract_bse_record_date(text)
        common = {
            "date": event_date,
            "purpose": row_dict.get("NEWSSUB") or row_dict.get("HEADLINE"),
            "record_date": record_date,
            "face_value": None,
            "series": None,
            "company_name": company_name,
            "source": "bse_official",
            "source_symbol": ticker,
            "published_at": published_at,
        }

        if any(token in text for token in BSE_DIVIDEND_TOKENS):
            amount = _extract_dividend_amount(text)
            if amount is not None and not pd.isna(event_date):
                result["dividends"][ticker].append(
                    {**common, "amount": amount})
                result["matched_tickers"].add(ticker)

        if any(token in text for token in BSE_SPLIT_TOKENS):
            ratio = _extract_split_ratio(text, None)
            if ratio is not None and not pd.isna(event_date):
                result["splits"][ticker].append({**common, "ratio": ratio})
                result["matched_tickers"].add(ticker)

    return result


def _fetch_nse_corporate_actions_feed(tickers: list[str]) -> dict:
    result = {
        "feed_ok": False,
        "total_items": 0,
        "matched_tickers": set(),
        "dividends": {ticker: [] for ticker in tickers},
        "splits": {ticker: [] for ticker in tickers},
        "unmatched_companies": set(),
    }
    name_map = _load_company_name_map(tickers)
    if not name_map:
        logger.warning(
            "Corporate-actions name map is empty; official NSE items cannot be assigned to tickers.")
        return result

    try:
        response = requests.get(
            NSE_CORPORATE_ACTIONS_FEED_URL, headers=NSE_HEADERS, timeout=30)
        response.raise_for_status()
        root = ET.fromstring(response.content)
    except Exception as exc:
        logger.warning(
            "Official NSE corporate-actions feed request failed: %s", exc)
        return result

    result["feed_ok"] = True
    for item in root.findall(".//item"):
        result["total_items"] += 1
        title = (item.findtext("title") or "").strip()
        description = item.findtext("description") or ""
        published_at = _parse_nse_published_at(item.findtext("pubDate"))
        company_name = title.split(" - Ex-Date:", 1)[0].strip()
        ticker = _match_company_to_ticker(company_name, name_map)
        if not ticker:
            if company_name:
                result["unmatched_companies"].add(company_name)
            continue

        fields = _parse_nse_description(description)
        event_date = _parse_nse_date(fields.get("EX-DATE"))
        if pd.isna(event_date):
            title_match = re.search(
                r"EX-DATE:\s*([0-9]{2}-[A-Za-z]{3}-[0-9]{4})", title.upper())
            event_date = _parse_nse_date(
                title_match.group(1)) if title_match else pd.NaT
        if pd.isna(event_date):
            continue

        common = {
            "date": event_date,
            "purpose": fields.get("PURPOSE"),
            "record_date": _parse_nse_date(fields.get("RECORD DATE")),
            "face_value": fields.get("FACE VALUE"),
            "series": fields.get("SERIES"),
            "company_name": company_name,
            "source": "nse_official",
            "source_symbol": ticker,
            "published_at": published_at,
        }
        dividend_amount = _extract_dividend_amount(fields.get("PURPOSE"))
        if dividend_amount is not None:
            result["dividends"][ticker].append(
                {**common, "amount": dividend_amount})
            result["matched_tickers"].add(ticker)

        split_ratio = _extract_split_ratio(
            fields.get("PURPOSE"), fields.get("FACE VALUE"))
        if split_ratio is not None:
            result["splits"][ticker].append({**common, "ratio": split_ratio})
            result["matched_tickers"].add(ticker)

    if result["unmatched_companies"]:
        logger.info(
            "Official NSE corporate-actions feed had %d unmatched company names. Sample: %s",
            len(result["unmatched_companies"]),
            ", ".join(sorted(result["unmatched_companies"])[:5]),
        )
    return result


def _normalize_actions_frame(actions) -> pd.DataFrame:
    if actions is None or not isinstance(actions, pd.DataFrame) or actions.empty:
        return pd.DataFrame()
    try:
        actions = actions.reset_index()
    except Exception as exc:
        logger.warning(
            "Failed to normalize fallback corporate-actions frame: %s", exc)
        return pd.DataFrame()

    first_column = actions.columns[0]
    actions = actions.rename(columns={first_column: "date"})
    return actions if "date" in actions.columns else pd.DataFrame()


def _load_actions(ticker: str) -> tuple[pd.DataFrame, str | None]:
    for symbol in _ticker_candidates(ticker):
        try:
            actions = _normalize_actions_frame(yf.Ticker(symbol).actions)
            if not actions.empty:
                return actions, symbol
        except Exception as exc:
            logger.warning(
                "%s: failed to load fallback actions via %s: %s", ticker, symbol, exc)
    return pd.DataFrame(), None


def _fetch_yfinance_dividends(actions: pd.DataFrame, source_symbol: str | None, start, end) -> list[dict]:
    if actions.empty or "Dividends" not in actions.columns:
        return []
    start_ts, end_ts = _actions_window(start, end)
    dividends = actions[["date", "Dividends"]].copy()
    dividends.columns = ["date", "amount"]
    dividends["date"] = _to_naive_series(dividends["date"])
    dividends = dividends.dropna(subset=["date"])
    dividends = dividends[(dividends["date"] >= start_ts)
                          & (dividends["date"] <= end_ts)]
    dividends = dividends[dividends["amount"].fillna(0) > 0]
    dividends["source"] = "yfinance"
    dividends["source_symbol"] = source_symbol
    dividends["purpose"] = None
    dividends["record_date"] = pd.NaT
    dividends["face_value"] = None
    dividends["series"] = None
    dividends["company_name"] = None
    dividends["published_at"] = pd.NaT
    return dividends.to_dict("records")


def _fetch_yfinance_splits(actions: pd.DataFrame, source_symbol: str | None, start, end) -> list[dict]:
    if actions.empty or "Stock Splits" not in actions.columns:
        return []
    start_ts, end_ts = _actions_window(start, end)
    splits = actions[["date", "Stock Splits"]].copy()
    splits.columns = ["date", "ratio"]
    splits["date"] = _to_naive_series(splits["date"])
    splits = splits.dropna(subset=["date"])
    splits = splits[(splits["date"] >= start_ts) & (splits["date"] <= end_ts)]
    splits = splits[splits["ratio"].fillna(0) > 0]
    splits["source"] = "yfinance"
    splits["source_symbol"] = source_symbol
    splits["purpose"] = None
    splits["record_date"] = pd.NaT
    splits["face_value"] = None
    splits["series"] = None
    splits["company_name"] = None
    splits["published_at"] = pd.NaT
    return splits.to_dict("records")


def _merge_preferred_rows(primary_rows: list[dict], fallback_rows: list[dict], output_columns: list[str], dedupe_keys: list[str]) -> pd.DataFrame:
    frames = []
    if primary_rows:
        primary_df = pd.DataFrame(primary_rows)
        primary_df["__priority"] = 0
        frames.append(primary_df)
    if fallback_rows:
        fallback_df = pd.DataFrame(fallback_rows)
        fallback_df["__priority"] = 1
        frames.append(fallback_df)
    if not frames:
        return pd.DataFrame(columns=output_columns)

    merged = pd.concat(frames, ignore_index=True)
    merged = merged.sort_values(["__priority"] + dedupe_keys)
    merged = merged.drop_duplicates(subset=dedupe_keys, keep="first")
    merged = merged.drop(columns=["__priority"])
    return merged.reindex(columns=output_columns)


def _requires_historical_backfill(start, end, official_feed_ok: bool, fallback_source: str = "yfinance") -> bool:
    start_ts, end_ts = _actions_window(start, end)
    window_days = (end_ts - start_ts).days
    return (
        (not official_feed_ok)
        or window_days > NSE_OFFICIAL_LOOKBACK_DAYS
        or fallback_source == "bse_official"
    )


def fetch_corporate_actions(ticker, start, end, official_feed: dict | None = None, official_historical_feed: dict | None = None, fallback_source: str = "yfinance"):
    official_dividends = []
    official_splits = []
    official_feed_ok = bool(official_feed and official_feed.get("feed_ok"))
    if official_feed_ok:
        official_dividends = _filter_event_rows_by_window(
            official_feed["dividends"].get(ticker, []),
            start,
            end,
        )
        official_splits = _filter_event_rows_by_window(
            official_feed["splits"].get(ticker, []),
            start,
            end,
        )

    official_historical = official_historical_feed
    if _requires_historical_backfill(start, end, official_feed_ok, fallback_source):
        if official_historical is None:
            official_historical = _fetch_official_historical_actions(
                [ticker], start, end)
        if official_historical.get("feed_ok"):
            official_dividends.extend(_filter_event_rows_by_window(
                official_historical["dividends"].get(ticker, []),
                start,
                end,
            ))
            official_splits.extend(_filter_event_rows_by_window(
                official_historical["splits"].get(ticker, []),
                start,
                end,
            ))

    fallback_dividends = []
    fallback_splits = []
    if fallback_source == "yfinance":
        actions, source_symbol = _load_actions(ticker)
        fallback_dividends = _fetch_yfinance_dividends(
            actions, source_symbol, start, end)
        fallback_splits = _fetch_yfinance_splits(
            actions, source_symbol, start, end)
    elif fallback_source == "bse_official":
        historical = official_historical_feed
        if historical is None:
            historical = _fetch_official_historical_actions([ticker], start, end)
        if historical.get("feed_ok"):
            fallback_dividends = _filter_event_rows_by_window(
                historical["dividends"].get(ticker, []),
                start,
                end,
            )
            fallback_splits = _filter_event_rows_by_window(
                historical["splits"].get(ticker, []),
                start,
                end,
            )

    dividends_df = _merge_preferred_rows(
        official_dividends,
        fallback_dividends,
        DIVIDEND_OUTPUT_COLUMNS,
        ["date", "amount"],
    )
    splits_df = _merge_preferred_rows(
        official_splits,
        fallback_splits,
        SPLIT_OUTPUT_COLUMNS,
        ["date", "ratio"],
    )
    return dividends_df.to_dict("records"), splits_df.to_dict("records")


def fetch_dividends(ticker, start, end, official_feed: dict | None = None, fallback_source: str = "yfinance"):
    dividends, _ = fetch_corporate_actions(
        ticker, start, end, official_feed=official_feed, fallback_source=fallback_source)
    return dividends


def fetch_splits(ticker, start, end, official_feed: dict | None = None, fallback_source: str = "yfinance"):
    _, splits = fetch_corporate_actions(
        ticker, start, end, official_feed=official_feed, fallback_source=fallback_source)
    return splits


def batch_fetch_corp_actions(cfg: dict | None = None):
    cfg = cfg or load_stocks_config()
    tickers = get_universe(cfg)
    start = cfg["date_range"]["from"]
    end = cfg["date_range"].get(
        "to") or pd.Timestamp.utcnow().strftime("%Y-%m-%d")

    base_out_dir = os.path.join(cfg["output_dir"], "corporate_actions")
    dividends_dir = os.path.join(base_out_dir, "dividends")
    splits_dir = os.path.join(base_out_dir, "splits")
    os.makedirs(dividends_dir, exist_ok=True)
    os.makedirs(splits_dir, exist_ok=True)

    source_policy = cfg.get("data_sources", {}).get("corporate_actions", {})
    primary_source = source_policy.get("primary", "yfinance")
    fallback_source = source_policy.get("fallback", "yfinance")
    official_feed = None
    official_historical_feed = None
    requires_historical = _requires_historical_backfill(
        start, end, primary_source == "nse_official")
    if primary_source == "nse_official":
        official_feed = _fetch_nse_corporate_actions_feed(tickers)
        logger.info(
            "Official NSE corporate-actions feed fetched: items=%d matched_tickers=%d",
            official_feed.get("total_items", 0),
            len(official_feed.get("matched_tickers", set())),
        )
        requires_historical = _requires_historical_backfill(
            start, end, bool(official_feed.get("feed_ok")))
    elif primary_source == "bse_official":
        official_feed = {"feed_ok": False, "dividends": {}, "splits": {}}

    if requires_historical:
        official_historical_feed = _fetch_official_historical_actions(
            tickers, start, end)
        logger.info(
            "Official BSE historical corporate-actions fetched: rows=%d matched_tickers=%d",
            official_historical_feed.get("rows_scanned", 0),
            len(official_historical_feed.get("matched_tickers", set())),
        )

    all_dividends = []
    all_splits = []

    for ticker in tickers:
        dividends, splits = fetch_corporate_actions(
            ticker,
            start,
            end,
            official_feed=official_feed,
            official_historical_feed=official_historical_feed,
            fallback_source=fallback_source,
        )

        dividends_df = pd.DataFrame(dividends)
        if not dividends_df.empty:
            dividends_df["ticker"] = ticker
            all_dividends.append(dividends_df.copy())
        dividends_df = dividends_df.reindex(
            columns=["ticker"] + DIVIDEND_OUTPUT_COLUMNS)

        splits_df = pd.DataFrame(splits)
        if not splits_df.empty:
            splits_df["ticker"] = ticker
            all_splits.append(splits_df.copy())
        splits_df = splits_df.reindex(
            columns=["ticker"] + SPLIT_OUTPUT_COLUMNS)

        dividends_df.to_parquet(
            f"{dividends_dir}/{ticker}_dividends.parquet", index=False)
        if dividends_df.empty:
            logger.info(f"{ticker}: no dividends data.")

        splits_df.to_parquet(
            f"{splits_dir}/{ticker}_splits.parquet", index=False)
        if splits_df.empty:
            logger.info(f"{ticker}: no splits data.")

        logger.info(f"{ticker}: corporate actions saved.")

    aggregated_dividends_df = pd.concat(all_dividends, ignore_index=True) if all_dividends else pd.DataFrame(
        columns=["ticker"] + DIVIDEND_OUTPUT_COLUMNS
    )
    aggregated_splits_df = pd.concat(all_splits, ignore_index=True) if all_splits else pd.DataFrame(
        columns=["ticker"] + SPLIT_OUTPUT_COLUMNS
    )
    return aggregated_dividends_df, aggregated_splits_df


if __name__ == "__main__":
    batch_fetch_corp_actions()
