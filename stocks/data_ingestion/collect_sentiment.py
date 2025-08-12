import os
import pandas as pd
import requests
import joblib
from openai import OpenAI
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from core.config import load_stocks_config
from core.logging_utils import setup_logging
from dotenv import load_dotenv
load_dotenv()

logger = setup_logging("stocks.collect_sentiment")

# Load config/keys
cfg = load_stocks_config()
finnhub_api_key = cfg.get("finnhub_api_key", os.getenv("FINNHUB_API_KEY"))
openai_api_key = cfg.get("openai_api_key", os.getenv("OPENAI_API_KEY"))
if not openai_api_key:
    raise RuntimeError("OPENAI_API_KEY missing in environment!")
client = OpenAI(api_key=openai_api_key)
CACHE_PATH = cfg.get("sentiment", {}).get("cache_path", "outputs/sentiment_cache")
os.makedirs(CACHE_PATH, exist_ok=True)

def fetch_finnhub_news(ticker, cfg, finnhub_api_key):
    """
    Fetch latest company news headlines from Finnhub API, using dynamic date range from config.
    Args:
        ticker: Stock symbol (e.g., 'RELIANCE')
        cfg: Loaded config dict (should include 'date_range')
        finnhub_api_key: Your Finnhub API key string
    Returns:
        List of news headlines (max 10)
    """
    from datetime import datetime

    # Get date range from config, with fallbacks
    date_from = cfg.get("date_range", {}).get("from", "2021-01-01")
    date_to = cfg.get("date_range", {}).get("to") or datetime.now().strftime('%Y-%m-%d')

    url = f"https://finnhub.io/api/v1/company-news?symbol={ticker}&from={date_from}&to={date_to}&token={finnhub_api_key}"
    try:
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        news = resp.json()
        # Return latest 10 headlines (if headline key exists)
        return [item['headline'] for item in news[:10] if 'headline' in item]
    except Exception as e:
        logger.error(f"{ticker}: Finnhub news error: {e}")
        return []

def get_headline_embedding(headline):
    # Simple cache (avoid re-embedding same text)
    cache_file = os.path.join(CACHE_PATH, f"{hash(headline)}.pkl")
    if os.path.exists(cache_file):
        return joblib.load(cache_file)
    try:
        resp = client.embeddings.create(input=[headline], model="text-embedding-ada-002")
        emb = resp.data[0].embedding
        joblib.dump(emb, cache_file)
        return emb
    except Exception as e:
        logger.error(f"Embedding error: {e}")
        return None

def fetch_and_save_sentiment(ticker, out_dir):
    headlines = fetch_finnhub_news(ticker)
    if not headlines:
        logger.warning(f"{ticker}: No news found")
        return
    records = []
    for text in headlines:
        emb = get_headline_embedding(text)
        if emb is None: continue
        records.append({
            "date": datetime.utcnow().isoformat(),
            "ticker": ticker,
            "headline": text,
            **{f"emb_{i}": v for i, v in enumerate(emb)}
        })
    if not records:
        logger.warning(f"{ticker}: No embeddings created")
        return
    df = pd.DataFrame(records)
    path = os.path.join(out_dir, f"{ticker}_sentiment.parquet")
    df.to_parquet(path, index=False)
    logger.info(f"{ticker}: sentiment saved → {path}")

def batch_collect_sentiment():
    tickers = cfg.get("underlyings") or pd.read_csv(cfg["tickers_csv"])["ticker"].tolist()
    out_dir = os.path.join(cfg["output_dir"], "sentiment")
    os.makedirs(out_dir, exist_ok=True)
    max_workers = cfg.get("sentiment", {}).get("max_workers", 4)
    logger.info(f"Starting sentiment collection for {len(tickers)} tickers")
    with ThreadPoolExecutor(max_workers=max_workers) as exe:
        for ticker in tickers:
            exe.submit(fetch_and_save_sentiment, ticker, out_dir)

if __name__ == "__main__":
    batch_collect_sentiment()
