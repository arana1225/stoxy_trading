import os
import re
import time
from datetime import timedelta
from typing import Any

import pandas as pd
import requests
from core.config import load_stocks_config, get_universe
from core.logging_utils import setup_logging
from dotenv import load_dotenv
from stocks.data_ingestion.bse_adapter import fetch_bse_historical_actions
from stocks.data_ingestion.sentiment_engines import build_sentiment_engine

load_dotenv()
logger = setup_logging("stocks.fetch_news_sentiment")

ALPHAVANTAGE_API_KEY = os.getenv("ALPHAVANTAGE_API_KEY")
ALPHAVANTAGE_NEWS_URL = "https://www.alphavantage.co/query"
FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY")
FINNHUB_NEWS_URL = "https://finnhub.io/api/v1/company-news"
DEFAULT_SOURCE_WEIGHT = 1.0
POSITIVE_TOKENS = {
    "beat", "growth", "surge", "gain", "approval", "upgrade", "strong", "record",
    "expansion", "profit", "bullish", "outperform", "win", "acquire",
}
NEGATIVE_TOKENS = {
    "miss", "drop", "fall", "downgrade", "weak", "loss", "probe", "fine",
    "lawsuit", "debt", "default", "fraud", "bearish", "cut", "resign",
}


def _normalize_company_name(name: str | None) -> str:
    text = (name or "").upper().replace("&", " AND ")
    text = re.sub(r"[^A-Z0-9 ]+", " ", text)
    return " ".join(token for token in text.split() if token not in {"LIMITED", "LTD", "THE"})


def _load_company_name_map(tickers: list[str]) -> dict[str, str]:
    instruments_path = os.path.join("data", "instruments.csv")
    if not os.path.exists(instruments_path):
        return {}
    try:
        instruments = pd.read_csv(
            instruments_path,
            usecols=["tradingsymbol", "name", "exchange",
                     "segment", "instrument_type"],
        )
    except Exception:
        return {}

    subset = instruments[
        (instruments["exchange"] == "NSE")
        & (instruments["segment"] == "NSE")
        & (instruments["instrument_type"] == "EQ")
        & (instruments["tradingsymbol"].isin(tickers))
    ]
    mapping = {}
    for row in subset.itertuples(index=False):
        normalized = _normalize_company_name(getattr(row, "name", None))
        if normalized:
            mapping[normalized] = row.tradingsymbol
    return mapping


def _ticker_candidates(ticker: str) -> list[str]:
    return [f"{ticker}.NS", f"{ticker}.BO", ticker]


def _finnhub_symbol_candidates(ticker: str) -> list[str]:
    return [f"NSE:{ticker}", ticker]


def _normalize_provider_ticker(provider_symbol: str | None) -> str | None:
    if not provider_symbol:
        return None
    symbol = provider_symbol.upper().split(":")[-1]
    for suffix in (".BSE", ".NSE", ".NS", ".BO"):
        if symbol.endswith(suffix):
            return symbol[:-len(suffix)]
    return symbol


def _score_text(text: str) -> tuple[float, int, int]:
    tokens = set(re.findall(r"[A-Za-z]+", (text or "").lower()))
    positive_hits = sum(token in POSITIVE_TOKENS for token in tokens)
    negative_hits = sum(token in NEGATIVE_TOKENS for token in tokens)
    total_hits = positive_hits + negative_hits
    if total_hits == 0:
        return 0.0, positive_hits, negative_hits
    score = (positive_hits - negative_hits) / total_hits
    return float(score), positive_hits, negative_hits


def _normalize_source_name(source: str | None) -> str:
    return re.sub(r"\s+", " ", (source or "unknown").strip().lower())


def _build_source_weight_map(news_cfg: dict[str, Any]) -> dict[str, float]:
    configured = news_cfg.get("source_weights", {}) or {}
    return {
        _normalize_source_name(source): float(weight)
        for source, weight in configured.items()
    }


def _resolve_source_weight(source: str | None, source_weights: dict[str, float]) -> float:
    normalized = _normalize_source_name(source)
    if normalized in source_weights:
        return source_weights[normalized]
    for candidate, weight in source_weights.items():
        if candidate in normalized or normalized in candidate:
            return weight
    return DEFAULT_SOURCE_WEIGHT


def _aggregate_daily_sentiment(article_df: pd.DataFrame, source_name: str) -> pd.DataFrame:
    if article_df.empty:
        return pd.DataFrame()

    weighted = article_df.groupby(["ticker", "date"], as_index=False).agg(
        news_article_count=("headline", "count"),
        weighted_sentiment_sum=("weighted_sentiment_score", "sum"),
        total_weight=("aggregation_weight", "sum"),
        news_positive_hits=("sentiment_label", lambda values: int(
            (values == "positive").sum())),
        news_negative_hits=("sentiment_label", lambda values: int(
            (values == "negative").sum())),
        news_sentiment_confidence=("sentiment_confidence", "mean"),
        news_source_count=("source", "nunique"),
        max_relevance_score=("provider_relevance_score", "max"),
    )
    weighted["news_sentiment_score"] = weighted["weighted_sentiment_sum"].div(
        weighted["total_weight"].replace(0, pd.NA)
    ).fillna(0.0)
    weighted["news_sentiment_abs"] = weighted["news_sentiment_score"].abs()
    weighted["source"] = source_name
    weighted["provider_symbol"] = weighted["ticker"].map(
        lambda ticker: f"{ticker}.BSE")
    return weighted.drop(columns=["weighted_sentiment_sum", "total_weight"])


def _save_raw_articles(raw_dir: str, ticker: str, raw_df: pd.DataFrame) -> None:
    os.makedirs(raw_dir, exist_ok=True)
    path = os.path.join(raw_dir, f"{ticker}_news_articles.parquet")
    raw_df.sort_values(["published_at", "url"], ascending=[
                       False, True]).to_parquet(path, index=False)
    logger.info("%s: raw article sentiment saved to %s (%d rows)",
                ticker, path, len(raw_df))


def _write_neutral_daily_sentiment(out_dir: str, ticker: str, as_of_date, source_name: str) -> None:
    path = os.path.join(out_dir, f"{ticker}_news_sentiment.parquet")
    as_of_date = pd.Timestamp(as_of_date).normalize()
    neutral = pd.DataFrame(
        [
            {
                "ticker": ticker,
                "date": as_of_date,
                "news_article_count": 0.0,
                "news_sentiment_score": 0.0,
                "news_positive_hits": 0.0,
                "news_negative_hits": 0.0,
                "news_sentiment_abs": 0.0,
                "news_sentiment_confidence": 0.0,
                "news_source_count": 0.0,
                "max_relevance_score": 0.0,
                "source": source_name,
                "provider_symbol": f"{ticker}.BSE",
            }
        ]
    )

    if os.path.exists(path):
        existing = pd.read_parquet(path)
        if "date" in existing.columns:
            existing["date"] = pd.to_datetime(
                existing["date"], errors="coerce").dt.normalize()
        daily = pd.concat([existing, neutral], ignore_index=True)
        daily = daily.drop_duplicates(
            subset=["ticker", "date"], keep="last")
        daily = daily.sort_values("date")
    else:
        daily = neutral

    daily.to_parquet(path, index=False)
    logger.info(
        "%s: neutral news sentiment refreshed at %s",
        ticker,
        path,
    )


def _extract_alphavantage_article_rows(
    articles_df: pd.DataFrame,
    tickers: list[str],
    sentiment_engine,
    source_weights: dict[str, float],
    min_relevance_score: float,
) -> pd.DataFrame:
    tracked_tickers = {ticker.upper() for ticker in tickers}
    rows = []
    for article in articles_df.to_dict("records"):
        ts = pd.to_datetime(article.get("time_published"),
                            format="%Y%m%dT%H%M%S", errors="coerce")
        if pd.isna(ts):
            continue

        headline = article.get("title") or ""
        summary = article.get("summary") or ""
        source = article.get("source")
        text = " ".join(part for part in [headline, summary] if part)
        source_weight = _resolve_source_weight(source, source_weights)
        for ticker_sentiment in article.get("ticker_sentiment", []) or []:
            provider_symbol = ticker_sentiment.get("ticker")
            ticker = _normalize_provider_ticker(provider_symbol)
            if not ticker or ticker not in tracked_tickers:
                continue

            provider_relevance_score = float(
                ticker_sentiment.get("relevance_score", 0.0) or 0.0)
            if provider_relevance_score < min_relevance_score:
                continue

            result = sentiment_engine.score(
                text,
                {
                    "provider": "alphavantage",
                    "source": source,
                    "source_type": "news",
                    "ticker": ticker,
                    "provider_sentiment_score": float(ticker_sentiment.get("ticker_sentiment_score", 0.0) or 0.0),
                    "provider_relevance_score": provider_relevance_score,
                },
            )
            aggregation_weight = max(
                source_weight, 0.1) * max(provider_relevance_score, 0.1) * max(result.confidence, 0.1)
            rows.append(
                {
                    "date": ts.normalize(),
                    "published_at": ts,
                    "ticker": ticker,
                    "headline": headline,
                    "summary": summary,
                    "source": source,
                    "url": article.get("url"),
                    "provider_symbol": provider_symbol,
                    "provider_sentiment_score": float(ticker_sentiment.get("ticker_sentiment_score", 0.0) or 0.0),
                    "provider_relevance_score": provider_relevance_score,
                    "source_weight": source_weight,
                    "sentiment_engine": result.model_name,
                    "sentiment_label": result.label,
                    "sentiment_score": result.score,
                    "sentiment_confidence": result.confidence,
                    "reasoning_short": result.reasoning,
                    "source_type": "news",
                    "weighted_sentiment_score": result.score * aggregation_weight,
                    "aggregation_weight": aggregation_weight,
                }
            )

    if not rows:
        return pd.DataFrame()

    article_df = pd.DataFrame(rows)
    return article_df.drop_duplicates(
        subset=["ticker", "headline", "url", "provider_symbol", "published_at"]
    )


def fetch_news_sentiment_for_ticker(ticker: str, start, end, provider="finnhub") -> pd.DataFrame:
    start_ts = pd.to_datetime(start)
    end_ts = pd.to_datetime(end)
    provider_symbol = None
    articles = []

    if provider == "alphavantage":
        cfg = load_stocks_config()
        news_cfg = cfg.get("news", {})
        sentiment_cfg = cfg.get("sentiment", {})
        topics = news_cfg.get("alphavantage_topics", [])
        article_feed_df = _fetch_alphavantage_news(topics, start_ts, end_ts)
        article_rows = _extract_alphavantage_article_rows(
            article_feed_df,
            [ticker],
            build_sentiment_engine(sentiment_cfg, logger=logger),
            _build_source_weight_map(news_cfg),
            float(news_cfg.get("min_relevance_score", 0.5)),
        )
        if not article_rows.empty:
            return _aggregate_daily_sentiment(article_rows, "alphavantage")

    if provider == "finnhub" and FINNHUB_API_KEY:
        for symbol in _finnhub_symbol_candidates(ticker):
            try:
                response = requests.get(
                    FINNHUB_NEWS_URL,
                    params={
                        "symbol": symbol,
                        "from": start_ts.strftime("%Y-%m-%d"),
                        "to": end_ts.strftime("%Y-%m-%d"),
                        "token": FINNHUB_API_KEY,
                    },
                    timeout=30,
                )
                response.raise_for_status()
                payload = response.json()
                if payload:
                    articles = payload
                    provider_symbol = symbol
                    break
            except Exception as exc:
                logger.warning(
                    "%s: Finnhub news fetch failed via %s: %s", ticker, symbol, exc)

    if not articles and provider != "alphavantage":
        name_map = _load_company_name_map([ticker])
        matching_names = {
            name for name, mapped_ticker in name_map.items() if mapped_ticker == ticker}
        raw = fetch_bse_historical_actions(
            start_ts.to_pydatetime(), end_ts.to_pydatetime())
        for row in raw.itertuples(index=False):
            company_name = _normalize_company_name(
                getattr(row, "company_name", None) or getattr(row, "SLONGNAME", None))
            if company_name not in matching_names:
                continue
            news_dt = getattr(row, "NEWS_DT", None)
            timestamp = pd.Timestamp(news_dt).timestamp(
            ) if news_dt is not None and not pd.isna(news_dt) else None
            articles.append({
                "headline": getattr(row, "HEADLINE", "") or getattr(row, "NEWSSUB", ""),
                "summary": getattr(row, "MORE", ""),
                "datetime": int(timestamp) if timestamp is not None else None,
                "source": "bse_official",
                "url": getattr(row, "NSURL", None),
            })
        provider_symbol = "bse_official"

    if not articles:
        return pd.DataFrame()

    rows = []
    for article in articles:
        headline = article.get("headline") or ""
        summary = article.get("summary") or ""
        sentiment_score, positive_hits, negative_hits = _score_text(
            f"{headline} {summary}")
        ts = pd.to_datetime(article.get("datetime"), unit="s", errors="coerce")
        if pd.isna(ts):
            continue
        rows.append({
            "date": ts.normalize(),
            "ticker": ticker,
            "headline": headline,
            "source": article.get("source"),
            "url": article.get("url"),
            "sentiment_score": sentiment_score,
            "positive_hits": positive_hits,
            "negative_hits": negative_hits,
            "provider_symbol": provider_symbol,
            "relevance_score": 1.0,  # Assume high relevance for single-ticker fetches
        })

    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    daily = df.groupby(["ticker", "date"], as_index=False).agg(
        news_article_count=("headline", "count"),
        news_sentiment_score=("sentiment_score", "mean"),
        news_positive_hits=("positive_hits", "sum"),
        news_negative_hits=("negative_hits", "sum"),
    )
    daily["news_sentiment_abs"] = daily["news_sentiment_score"].abs()
    daily["source"] = provider
    daily["provider_symbol"] = daily.apply(
        lambda row: f"{row.ticker}.BSE", axis=1)  # Approximate

    return daily.sort_values("date")


def _fetch_alphavantage_news(
    topics: list[str], start: pd.Timestamp, end: pd.Timestamp
) -> pd.DataFrame:
    if not ALPHAVANTAGE_API_KEY:
        logger.warning("Alpha Vantage API key not found, skipping news fetch.")
        return pd.DataFrame()

    time_from = start.strftime("%Y%m%dT%H%M")
    all_articles = {}  # Use dict to deduplicate by URL

    for topic in topics:
        logger.info(
            "Fetching Alpha Vantage market news for topic: '%s' from %s to %s",
            topic,
            start.strftime("%Y-%m-%d"),
            end.strftime("%Y-%m-%d"),
        )
        try:
            response = requests.get(
                ALPHAVANTAGE_NEWS_URL,
                params={
                    "function": "NEWS_SENTIMENT",
                    "topics": topic,
                    "time_from": time_from,
                    "limit": "1000",  # Max limit
                    "apikey": ALPHAVANTAGE_API_KEY,
                },
                timeout=60,
            )
            response.raise_for_status()
            payload = response.json()

            if payload.get("Note") or payload.get("Information"):
                logger.warning(
                    "Alpha Vantage rate-limit/info response for topic '%s': %s",
                    topic,
                    payload.get("Note") or payload.get("Information"),
                )
                # Wait before next topic if we are rate limited
                time.sleep(15)
                continue

            if "feed" not in payload:
                logger.warning(
                    "Alpha Vantage response for topic '%s' contained no 'feed': %s",
                    topic,
                    payload,
                )
                continue

            for article in payload["feed"]:
                url = article.get("url")
                if url:
                    all_articles[url] = article

            # Alpha Vantage has a 5 calls/min limit on the free tier.
            logger.info(
                "Waiting 15 seconds before next Alpha Vantage topic request...")
            time.sleep(15)

        except Exception as exc:
            logger.error(
                "Alpha Vantage news fetch failed for topic '%s': %s",
                topic,
                exc,
            )
            # Wait before retrying or moving to the next topic
            time.sleep(15)

    if not all_articles:
        return pd.DataFrame()

    logger.info(
        "Collected %d unique articles from %d topics.", len(
            all_articles), len(topics)
    )
    return pd.DataFrame(list(all_articles.values()))


def batch_fetch_news_sentiment(cfg: dict | None = None):
    cfg = cfg or load_stocks_config()
    news_cfg = cfg.get("news", {})
    provider = news_cfg.get("provider", "finnhub")

    if not cfg.get("sentiment", {}).get("enabled", True):
        logger.info("News sentiment disabled in config.")
        return

    tickers = get_universe(cfg)
    end_ts = pd.to_datetime(cfg.get("date_range", {}).get(
        "to") or pd.Timestamp.utcnow().date())
    lookback_days = int(news_cfg.get("lookback_days", 7))
    start_ts = max(pd.to_datetime(cfg.get("date_range", {}).get(
        "from")), end_ts - timedelta(days=lookback_days))
    out_dir = os.path.join(cfg["output_dir"], "news_sentiment")
    raw_dir = os.path.join(out_dir, "raw_articles")
    os.makedirs(out_dir, exist_ok=True)

    if provider == "alphavantage":
        topics = news_cfg.get("alphavantage_topics", [])
        source_weights = _build_source_weight_map(news_cfg)
        raw_articles_enabled = bool(news_cfg.get("raw_articles_enabled", True))
        min_relevance_score = float(news_cfg.get("min_relevance_score", 0.5))
        sentiment_engine = build_sentiment_engine(
            cfg.get("sentiment", {}), logger=logger)
        if not topics:
            logger.error(
                "Alpha Vantage provider is selected, but no 'alphavantage_topics' found in config."
            )
            return

        # Fetch a pool of articles based on topics
        articles_df = _fetch_alphavantage_news(topics, start_ts, end_ts)

        if articles_df.empty:
            logger.warning(
                "No news data fetched from Alpha Vantage for any topic.")
            return

        full_df = _extract_alphavantage_article_rows(
            articles_df,
            tickers,
            sentiment_engine,
            source_weights,
            min_relevance_score,
        )

        if full_df.empty:
            logger.warning(
                "No articles could be associated with the tracked tickers.")
            for ticker in tickers:
                _write_neutral_daily_sentiment(
                    out_dir, ticker, end_ts, "alphavantage")
            return

        # Now, process the combined dataframe for each ticker
        for ticker in tickers:
            ticker_df = full_df[full_df["ticker"] == ticker]
            if ticker_df.empty:
                logger.info(
                    "%s: No relevant news found in Alpha Vantage.", ticker)
                _write_neutral_daily_sentiment(
                    out_dir, ticker, end_ts, "alphavantage")
                continue

            if raw_articles_enabled:
                _save_raw_articles(raw_dir, ticker, ticker_df)

            daily = _aggregate_daily_sentiment(ticker_df, "alphavantage")

            path = os.path.join(out_dir, f"{ticker}_news_sentiment.parquet")
            daily.to_parquet(path, index=False)
            logger.info(
                "%s: Alpha Vantage news sentiment saved to %s (%d rows)",
                ticker,
                path,
                len(daily),
            )

    else:  # Fallback to old single-ticker method for finnhub/bse
        for ticker in tickers:
            df = fetch_news_sentiment_for_ticker(
                ticker, start_ts, end_ts, provider=provider
            )
            if df.empty:
                continue

            # The single-ticker function for finnhub/bse already returns aggregated data
            # but we need to ensure the schema is consistent
            if "relevance_score" in df.columns:
                df = df.drop(columns=["relevance_score"])

            daily = df.groupby(["ticker", "date"], as_index=False).agg(
                news_article_count=("headline", "count"),
                news_sentiment_score=("sentiment_score", "mean"),
                news_positive_hits=("positive_hits", "sum"),
                news_negative_hits=("negative_hits", "sum"),
            )
            daily["news_sentiment_abs"] = daily["news_sentiment_score"].abs()
            daily["source"] = provider
            daily["provider_symbol"] = df["provider_symbol"].iloc[0] if "provider_symbol" in df.columns and not df.empty else provider

            path = os.path.join(out_dir, f"{ticker}_news_sentiment.parquet")
            daily.to_parquet(path, index=False)
            logger.info("%s: news sentiment saved to %s (%d rows)",
                        ticker, path, len(daily))


if __name__ == "__main__":
    batch_fetch_news_sentiment()
