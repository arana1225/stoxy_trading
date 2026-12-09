import base64
import os
from datetime import timedelta

import pandas as pd
import requests
from dotenv import load_dotenv

from core.config import load_stocks_config, get_universe
from core.logging_utils import setup_logging
from stocks.data_ingestion.sentiment_engines import build_sentiment_engine

load_dotenv()
logger = setup_logging("stocks.fetch_reddit_sentiment")

REDDIT_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
REDDIT_API_BASE_URL = "https://oauth.reddit.com"


def _reddit_credentials() -> tuple[str, str, str]:
    return (
        os.getenv("REDDIT_CLIENT_ID", ""),
        os.getenv("REDDIT_CLIENT_SECRET", ""),
        os.getenv("REDDIT_USER_AGENT", ""),
    )


def _is_reddit_configured() -> bool:
    client_id, client_secret, user_agent = _reddit_credentials()
    return bool(client_id and client_secret and user_agent)


def _get_reddit_token() -> str:
    client_id, client_secret, user_agent = _reddit_credentials()
    if not (client_id and client_secret and user_agent):
        raise RuntimeError("Reddit API credentials are not configured.")

    auth = base64.b64encode(
        f"{client_id}:{client_secret}".encode("utf-8")).decode("utf-8")
    response = requests.post(
        REDDIT_TOKEN_URL,
        headers={
            "Authorization": f"Basic {auth}",
            "User-Agent": user_agent,
        },
        data={"grant_type": "client_credentials"},
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    return payload["access_token"]


def _reddit_headers(token: str) -> dict[str, str]:
    _, _, user_agent = _reddit_credentials()
    return {
        "Authorization": f"Bearer {token}",
        "User-Agent": user_agent,
    }


def _fetch_subreddit_search(
    token: str,
    subreddit: str,
    query: str,
    limit: int,
) -> list[dict]:
    response = requests.get(
        f"{REDDIT_API_BASE_URL}/r/{subreddit}/search",
        headers=_reddit_headers(token),
        params={
            "q": query,
            "restrict_sr": "1",
            "sort": "new",
            "limit": str(limit),
            "type": "link",
        },
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    children = payload.get("data", {}).get("children", [])
    return [child.get("data", {}) for child in children if child.get("kind") == "t3"]


def fetch_reddit_posts(
    tickers: list[str],
    start: pd.Timestamp,
    end: pd.Timestamp,
    subreddits: list[str],
    limit_per_query: int,
) -> pd.DataFrame:
    if not _is_reddit_configured():
        logger.info("Reddit credentials missing. Skipping Reddit fetch.")
        return pd.DataFrame()

    token = _get_reddit_token()
    rows = []
    for subreddit in subreddits:
        for ticker in tickers:
            try:
                posts = _fetch_subreddit_search(
                    token, subreddit, ticker, limit_per_query)
            except Exception as exc:
                logger.warning(
                    "Reddit fetch failed for r/%s %s: %s", subreddit, ticker, exc)
                continue

            for post in posts:
                published_at = pd.to_datetime(
                    post.get("created_utc"), unit="s", errors="coerce", utc=True)
                if pd.isna(published_at):
                    continue
                published_at = published_at.tz_convert(None)
                if published_at < start or published_at > end + timedelta(days=1):
                    continue
                rows.append(
                    {
                        "date": published_at.normalize(),
                        "published_at": published_at,
                        "ticker": ticker,
                        "headline": post.get("title") or "",
                        "summary": post.get("selftext") or "",
                        "source": f"reddit/{subreddit}",
                        "url": f"https://www.reddit.com{post.get('permalink', '')}",
                        "author": post.get("author"),
                        "social_score": float(post.get("score", 0) or 0),
                        "comment_count": int(post.get("num_comments", 0) or 0),
                        "source_type": "social",
                    }
                )

    if not rows:
        return pd.DataFrame()

    return pd.DataFrame(rows).drop_duplicates(subset=["ticker", "headline", "url", "published_at"])


def batch_fetch_reddit_sentiment() -> None:
    cfg = load_stocks_config()
    social_cfg = cfg.get("social", {}).get("reddit", {})
    if not social_cfg.get("enabled", False):
        logger.info("Reddit sentiment is disabled in config.")
        return

    tickers = get_universe(cfg)
    end_ts = pd.to_datetime(cfg.get("date_range", {}).get(
        "to") or pd.Timestamp.utcnow().date())
    lookback_days = int(social_cfg.get("lookback_days", 7))
    start_ts = max(
        pd.to_datetime(cfg.get("date_range", {}).get("from")),
        end_ts - timedelta(days=lookback_days),
    )
    subreddits = social_cfg.get(
        "subreddits", ["IndianStockMarket", "IndiaInvestments"])
    limit_per_query = int(social_cfg.get("limit_per_query", 20))

    reddit_df = fetch_reddit_posts(
        tickers, start_ts, end_ts, subreddits, limit_per_query)
    if reddit_df.empty:
        logger.info("No Reddit posts collected for configured tickers.")
        return

    sentiment_engine = build_sentiment_engine(
        cfg.get("sentiment", {}), logger=logger)
    output_dir = os.path.join(cfg["output_dir"], "social_sentiment", "reddit")
    raw_dir = os.path.join(output_dir, "raw_posts")
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(raw_dir, exist_ok=True)

    scored_rows = []
    for post in reddit_df.to_dict("records"):
        text = " ".join(part for part in [post.get(
            "headline"), post.get("summary")] if part)
        result = sentiment_engine.score(
            text,
            {
                "provider": "reddit",
                "source": post.get("source"),
                "source_type": "social",
                "ticker": post.get("ticker"),
                "provider_relevance_score": 0.6,
                "provider_sentiment_score": 0.0,
            },
        )
        scored_rows.append(
            {
                **post,
                "sentiment_engine": result.model_name,
                "sentiment_label": result.label,
                "sentiment_score": result.score,
                "sentiment_confidence": result.confidence,
                "reasoning_short": result.reasoning,
            }
        )

    scored_df = pd.DataFrame(scored_rows)
    for ticker in tickers:
        ticker_df = scored_df[scored_df["ticker"] == ticker]
        if ticker_df.empty:
            continue

        ticker_df.to_parquet(os.path.join(
            raw_dir, f"{ticker}_reddit_posts.parquet"), index=False)
        daily = ticker_df.groupby(["ticker", "date"], as_index=False).agg(
            social_post_count=("headline", "count"),
            social_sentiment_score=("sentiment_score", "mean"),
            social_sentiment_confidence=("sentiment_confidence", "mean"),
            social_comment_count=("comment_count", "sum"),
            social_vote_score=("social_score", "sum"),
        )
        daily.to_parquet(os.path.join(
            output_dir, f"{ticker}_reddit_sentiment.parquet"), index=False)
        logger.info("%s: Reddit sentiment saved (%d daily rows)",
                    ticker, len(daily))


if __name__ == "__main__":
    batch_fetch_reddit_sentiment()
