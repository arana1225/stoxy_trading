import os

import pandas as pd
import requests
import yfinance as yf
from core.config import load_stocks_config, get_universe
from dotenv import load_dotenv
from core.logging_utils import setup_logging

load_dotenv()
logger = setup_logging("stocks.fetch_fundamentals")

DEFAULT_FUNDAMENTALS_LOOKBACK_YEARS = 8
RECENT_FUNDAMENTALS_LOOKBACK_YEARS = 2
# A primary source whose latest reported period is older than this is treated as
# stale, so the fallback source is consulted even though the frame is non-empty.
# 180d ≈ 2 quarters: tolerates normal quarterly filing lag, catches a source that
# has silently stopped updating (e.g. yfinance truncating HDFCBANK.NS at 2025-06-30).
FUNDAMENTALS_STALE_DAYS = 180
FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY")
FINNHUB_BASE_URL = "https://finnhub.io/api/v1"
FINNHUB_UNAVAILABLE = False

FINNHUB_CONCEPT_ALIASES = {
    "RevenueFromContractWithCustomerExcludingAssessedTax": "totalRevenue",
    "RevenueFromContractWithCustomerIncludingAssessedTax": "totalRevenue",
    "SalesRevenueNet": "totalRevenue",
    "Revenues": "totalRevenue",
    "NetIncomeLoss": "netIncome",
    "ProfitLoss": "netIncome",
    "OperatingIncomeLoss": "ebit",
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": "ebit",
    "DepreciationDepletionAndAmortization": "depreciationAndAmortization",
    "NetCashProvidedByUsedInOperatingActivities": "cashFlowFromOperatingActivities",
    "Assets": "totalAssets",
    "AssetsCurrent": "totalCurrentAssets",
    "LiabilitiesCurrent": "totalCurrentLiabilities",
    "StockholdersEquity": "totalStockholdersEquity",
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": "totalStockholdersEquity",
    "LongTermDebtNoncurrent": "longTermDebt",
    "LongTermDebtAndCapitalLeaseObligations": "longTermDebt",
    "ShortTermBorrowings": "shortLongTermDebtTotal",
    "LongTermDebtCurrent": "shortLongTermDebtTotal",
    "CashAndCashEquivalentsAtCarryingValue": "cashAndCashEquivalents",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents": "cashAndCashEquivalents",
    "BasicEarningsPerShare": "epsBasic",
    "DilutedEarningsPerShare": "epsDiluted",
}


def _ticker_candidates(ticker: str) -> list[str]:
    return [f"{ticker}.NS", f"{ticker}.BO", ticker]


def _finnhub_symbol_candidates(ticker: str) -> list[str]:
    return [f"NSE:{ticker}", ticker]


def _statement_frames(stock: yf.Ticker) -> list[tuple[str, pd.DataFrame]]:
    frames = []
    candidates = {
        "quarterly_ic": ["quarterly_income_stmt", "quarterly_financials"],
        "quarterly_bs": ["quarterly_balance_sheet"],
        "quarterly_cf": ["quarterly_cashflow"],
        "annual_ic": ["income_stmt", "financials"],
        "annual_bs": ["balance_sheet"],
        "annual_cf": ["cashflow"],
    }
    for report_type, attrs in candidates.items():
        statement = None
        for attr in attrs:
            statement = getattr(stock, attr, None)
            if statement is not None and not statement.empty:
                break
        if statement is None or statement.empty:
            continue
        frames.append((report_type, statement))
    return frames


def _normalize_statement_frame(frame: pd.DataFrame, report_type: str) -> pd.DataFrame:
    normalized = frame.T.reset_index().rename(columns={"index": "date"})
    normalized["report_type"] = report_type
    normalized["period"] = "quarterly" if report_type.startswith(
        "quarterly") else "annual"
    return normalized


def _fundamentals_window(start, end) -> tuple[pd.Timestamp, pd.Timestamp]:
    end_ts = pd.to_datetime(end or pd.Timestamp.utcnow().date())
    backfill_start = end_ts - \
        pd.DateOffset(years=DEFAULT_FUNDAMENTALS_LOOKBACK_YEARS)
    recent_reporting_start = end_ts - \
        pd.DateOffset(years=RECENT_FUNDAMENTALS_LOOKBACK_YEARS)
    if start:
        start_ts = pd.to_datetime(start)
        return max(backfill_start, min(start_ts, recent_reporting_start)), end_ts
    return backfill_start, end_ts


def _disable_finnhub(exc: Exception, endpoint: str) -> None:
    global FINNHUB_UNAVAILABLE
    if FINNHUB_UNAVAILABLE:
        return
    status_code = getattr(getattr(exc, "response", None), "status_code", None)
    if status_code in {401, 403}:
        FINNHUB_UNAVAILABLE = True
        logger.warning(
            "Disabling Finnhub requests for this run after %s returned HTTP %s. Falling back to other sources.",
            endpoint,
            status_code,
        )


def _fetch_finnhub_metrics(symbol: str) -> dict[str, float]:
    if not FINNHUB_API_KEY or FINNHUB_UNAVAILABLE:
        return {}
    try:
        response = requests.get(
            f"{FINNHUB_BASE_URL}/stock/metric",
            params={"symbol": symbol, "metric": "all",
                    "token": FINNHUB_API_KEY},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        metric = payload.get("metric", {}) or {}
        return {
            "metric_pe_ttm": metric.get("peTTM"),
            "metric_pb_annual": metric.get("pbAnnual"),
            "metric_ps_ttm": metric.get("psTTM"),
            "metric_dividend_yield_indicated": metric.get("currentDividendYieldTTM"),
            "metric_52w_high": metric.get("52WeekHigh"),
            "metric_52w_low": metric.get("52WeekLow"),
        }
    except Exception as exc:
        _disable_finnhub(exc, "stock/metric")
        logger.warning(
            "Failed to fetch Finnhub metrics for %s: %s", symbol, exc)
        return {}


def _flatten_finnhub_statements(data: list[dict], ticker: str, symbol: str) -> pd.DataFrame:
    rows = []
    for report in data:
        report_date = pd.to_datetime(report.get(
            "endDate") or report.get("acceptedDate"), errors="coerce")
        if pd.isna(report_date):
            continue
        row = {
            "date": report_date,
            "ticker": ticker,
            "source": "finnhub",
            "source_symbol": symbol,
            "report_type": str(report.get("form") or "reported").lower(),
            "period": str(report.get("freq") or "quarterly").lower(),
            "fiscal_year": report.get("year"),
            "fiscal_period": report.get("quarter"),
        }
        for section_name in ["ic", "bs", "cf"]:
            for item in report.get(section_name, []) or []:
                concept = item.get("concept")
                value = item.get("value")
                if concept is None or value is None:
                    continue
                row[concept] = value
                alias = FINNHUB_CONCEPT_ALIASES.get(concept)
                if alias and alias not in row:
                    row[alias] = value
        rows.append(row)
    return pd.DataFrame(rows)


def _fetch_finnhub_financials_reported(ticker: str, start, end) -> pd.DataFrame | None:
    if not FINNHUB_API_KEY or FINNHUB_UNAVAILABLE:
        logger.warning(
            "%s: FINNHUB_API_KEY missing, Finnhub fundamentals fallback unavailable.", ticker)
        return None

    start_ts, end_ts = _fundamentals_window(start, end)
    for symbol in _finnhub_symbol_candidates(ticker):
        try:
            response = requests.get(
                f"{FINNHUB_BASE_URL}/stock/financials-reported",
                params={"symbol": symbol, "token": FINNHUB_API_KEY},
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
            data = payload.get("data", []) or []
            if not data:
                continue
            df = _flatten_finnhub_statements(data, ticker, symbol)
            if df.empty:
                continue
            df["date"] = pd.to_datetime(df["date"], errors="coerce")
            df = df.dropna(subset=["date"])
            df = df[(df["date"] >= start_ts) & (df["date"] <= end_ts)]
            metrics = _fetch_finnhub_metrics(symbol)
            for key, value in metrics.items():
                df[key] = value
            if not df.empty:
                return df
        except Exception as exc:
            _disable_finnhub(exc, "stock/financials-reported")
            logger.warning(
                "%s: failed to fetch Finnhub fundamentals via %s: %s", ticker, symbol, exc)
            if FINNHUB_UNAVAILABLE:
                break
    return None


def _fetch_yfinance_fundamentals(ticker, start, end) -> pd.DataFrame | None:
    start_ts, end_ts = _fundamentals_window(start, end)

    for symbol in _ticker_candidates(ticker):
        try:
            stock = yf.Ticker(symbol)
            frames = _statement_frames(stock)
        except Exception as exc:
            logger.warning(
                "%s: failed to fetch fundamentals via %s: %s", ticker, symbol, exc)
            continue

        if not frames:
            logger.warning(
                "%s: no statement fundamentals via %s", ticker, symbol)
            continue

        dfs = [_normalize_statement_frame(
            frame, report_type) for report_type, frame in frames]
        df_all = pd.concat(dfs, axis=0, ignore_index=True)
        df_all["date"] = pd.to_datetime(df_all["date"], errors="coerce")
        df_all = df_all.dropna(subset=["date"])
        df_all = df_all[(df_all["date"] >= start_ts)
                        & (df_all["date"] <= end_ts)]
        df_all["ticker"] = ticker
        df_all["source"] = "yfinance"
        df_all["source_symbol"] = symbol
        metrics = _fetch_finnhub_metrics(_finnhub_symbol_candidates(ticker)[0])
        for key, value in metrics.items():
            df_all[key] = value
        if not df_all.empty:
            return df_all
    return None


def _latest_period(df: pd.DataFrame | None) -> pd.Timestamp | None:
    """Most recent statement period in a fundamentals frame, or None."""
    if df is None or df.empty or "date" not in df.columns:
        return None
    dates = pd.to_datetime(df["date"], errors="coerce").dropna()
    return dates.max() if not dates.empty else None


def fetch_fundamentals_quarterly(
    ticker,
    start,
    end,
    primary_source: str = "yfinance",
    fallback_source: str = "finnhub",
    today: pd.Timestamp | None = None,
):
    """Fetch quarterly fundamentals with a FRESHNESS-aware fallback.

    The fallback fires not only when the primary returns *empty*, but also when
    the primary's latest reported period is STALE (older than
    FUNDAMENTALS_STALE_DAYS) — yfinance intermittently serves truncated-but-
    non-empty data for a ticker (e.g. HDFCBANK.NS), which the old emptiness-only
    fallback accepted silently. The fresher of the two frames wins; a stale
    primary is still returned (never discarded) if no fresher source is found.
    """
    # Module-namespace lookup so tests can monkeypatch ff._fetch_* helpers.
    source_fetchers = {
        "yfinance": lambda t, s, e: _fetch_yfinance_fundamentals(t, s, e),
        "finnhub": lambda t, s, e: _fetch_finnhub_financials_reported(t, s, e),
    }
    ordered_sources = []
    for source_name in [primary_source, fallback_source]:
        if source_name and source_name not in ordered_sources:
            ordered_sources.append(source_name)

    ref_today = pd.to_datetime(today or pd.Timestamp.utcnow().date())
    stale_cutoff = ref_today - pd.Timedelta(days=FUNDAMENTALS_STALE_DAYS)

    best_df: pd.DataFrame | None = None
    best_period: pd.Timestamp | None = None

    for source_name in ordered_sources:
        fetcher = source_fetchers.get(source_name)
        if fetcher is None:
            continue
        df = fetcher(ticker, start, end)
        period = _latest_period(df)
        if period is None:
            continue  # empty / unusable — try the next source

        # Track the freshest usable frame seen so far.
        if best_period is None or period > best_period:
            best_df, best_period = df, period

        if period >= stale_cutoff:
            # Fresh enough — stop; no need to consult further sources.
            return df

        logger.warning(
            "%s: %s fundamentals are stale (latest %s, cutoff %s) — trying fallback",
            ticker, source_name, period.date(), stale_cutoff.date(),
        )

    # No source was fresh; return the freshest we found (may be stale), or None.
    if best_df is not None and best_period is not None and best_period < stale_cutoff:
        logger.warning(
            "%s: no fresh fundamentals source; keeping freshest available (latest %s)",
            ticker, best_period.date(),
        )
    return best_df


def fetch_and_save_fundamentals(ticker, output_dir, start, end, primary_source: str = "yfinance", fallback_source: str = "finnhub"):
    df = fetch_fundamentals_quarterly(
        ticker, start, end, primary_source=primary_source, fallback_source=fallback_source)
    if df is not None and not df.empty:
        path = f"{output_dir}/{ticker}_fundamentals.parquet"
        df.to_parquet(path, index=False)
        logger.info("%s: fundamentals saved to %s", ticker, path)
        return df
    else:
        logger.warning("%s: no fundamentals data in window.", ticker)
        return pd.DataFrame()


def batch_fetch_fundamentals(cfg: dict | None = None):
    cfg = cfg or load_stocks_config()
    tickers = get_universe(cfg)
    out_dir = os.path.join(cfg["output_dir"], "fundamentals")
    os.makedirs(out_dir, exist_ok=True)
    start = cfg["date_range"]["from"]
    end = cfg["date_range"].get(
        "to") or pd.Timestamp.utcnow().strftime("%Y-%m-%d")
    source_policy = cfg.get("data_sources", {}).get("fundamentals", {})
    primary_source = source_policy.get("primary", "yfinance")
    fallback_source = source_policy.get("fallback", "finnhub")
    frames = []
    for ticker in tickers:
        df = fetch_and_save_fundamentals(
            ticker,
            out_dir,
            start,
            end,
            primary_source=primary_source,
            fallback_source=fallback_source,
        )
        if df is not None and not df.empty:
            frames.append(df)

    if frames:
        return pd.concat(frames, ignore_index=True)
    return pd.DataFrame()


if __name__ == "__main__":
    batch_fetch_fundamentals()
