"""Utilities for fetching historical corporate-action-like announcements from BSE."""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import requests

from core.logging_utils import setup_logging

BSE_API_URL = "https://api.bseindia.com/BseIndiaAPI/api/AnnGetData/w"
BSE_HEADERS = {
    "Referer": "https://www.bseindia.com/",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Accept": "application/json,text/plain,*/*",
}
CHUNK_DAYS = 31

logger = setup_logging("stocks.bse_adapter")


def _normalize_bse_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame
    normalized = frame.copy()
    for column in ["NEWS_DT", "DT_TM", "DissemDT", "News_submission_dt"]:
        if column in normalized.columns:
            normalized[column] = pd.to_datetime(
                normalized[column], errors="coerce", format="ISO8601")
            # Remove timezone info for consistency with other sources
            if normalized[column].dt.tz is not None:
                normalized[column] = normalized[column].dt.tz_localize(None)
    if "SLONGNAME" in normalized.columns:
        normalized["company_name"] = normalized["SLONGNAME"].astype(
            str).str.strip()
    if "SCRIP_CD" in normalized.columns:
        normalized["bse_code"] = normalized["SCRIP_CD"].astype(str).str.strip()
    normalized["source"] = "bse_official"
    return normalized


def _fetch_bse_chunk(session: requests.Session, start_date: datetime, end_date: datetime) -> pd.DataFrame:
    params = {
        "strCat": "-1",
        "strPrevDate": start_date.strftime("%Y%m%d"),
        "strScrip": "",
        "strSearch": "P",
        "strToDate": end_date.strftime("%Y%m%d"),
        "strType": "C",
    }

    response = session.get(BSE_API_URL, params=params,
                           headers=BSE_HEADERS, timeout=20)
    response.raise_for_status()
    data = response.json()
    rows = data.get("Table", []) if isinstance(data, dict) else []
    if not rows:
        return pd.DataFrame()
    return _normalize_bse_frame(pd.DataFrame(rows))


def fetch_bse_historical_actions(start_date: datetime, end_date: datetime) -> pd.DataFrame:
    """Fetch BSE announcement data in manageable date chunks."""
    # Convert input datetimes to naive timestamps for consistency
    start_ts = pd.Timestamp(start_date)
    if start_ts.tz is not None:
        start_ts = start_ts.tz_localize(None)
    start_ts = start_ts.to_pydatetime()
    
    end_ts = pd.Timestamp(end_date)
    if end_ts.tz is not None:
        end_ts = end_ts.tz_localize(None)
    end_ts = end_ts.to_pydatetime()
    
    if start_ts > end_ts:
        return pd.DataFrame()

    frames: list[pd.DataFrame] = []
    session = requests.Session()
    try:
        cursor = start_ts
        while cursor <= end_ts:
            chunk_end = min(cursor + timedelta(days=CHUNK_DAYS - 1), end_ts)
            frames.append(_fetch_bse_chunk(session, cursor, chunk_end))
            cursor = chunk_end + timedelta(days=1)
    except (requests.RequestException, ValueError) as exc:
        logger.warning("BSE historical actions fetch failed: %s", exc)
        return pd.DataFrame()

    if not frames:
        return pd.DataFrame()

    merged = pd.concat(frames, ignore_index=True)
    if merged.empty:
        return merged
    dedupe_columns = [column for column in [
        "NEWSID", "SCRIP_CD", "NEWS_DT", "HEADLINE"] if column in merged.columns]
    if dedupe_columns:
        merged = merged.drop_duplicates(subset=dedupe_columns, keep="first")
    sort_column = "NEWS_DT" if "NEWS_DT" in merged.columns else "DT_TM"
    if sort_column in merged.columns:
        merged = merged.sort_values(sort_column)
    return merged.reset_index(drop=True)


if __name__ == "__main__":
    today = datetime.now()
    thirty_days_ago = today - timedelta(days=30)
    actions_df = fetch_bse_historical_actions(
        start_date=thirty_days_ago, end_date=today)
    if not actions_df.empty:
        print(f"Successfully fetched {len(actions_df)} BSE rows")
        print(actions_df.head())
    else:
        print("Could not fetch any BSE rows")
