# File: stoxy-model-training/fno/data_ingestion/collect_sentiment.py

import os
import pandas as pd
from openai import OpenAI

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
from concurrent.futures import ThreadPoolExecutor
from dotenv import load_dotenv

from core.config import load_fno_config
from core.logging_utils import setup_logging

# ——— Load .env & Config ——————————————————————————————————————
load_dotenv()
cfg    = load_fno_config()
logger = setup_logging("fno.collect_sentiment")

sentiment_dir = os.path.join(cfg["output_dir"], "sentiment")
os.makedirs(sentiment_dir, exist_ok=True)

MODEL_NAME     = cfg.get("sentiment", {}).get("model", "text-embedding-ada-002")
MAX_WORKERS    = cfg.get("sentiment", {}).get("max_workers", 5)

underlyings = cfg.get("underlyings", [])

def fetch_and_store(symbol: str):
    try:
        headlines = [f"Latest F&O news for {symbol}"]
        rows = []
        for h in headlines:
            resp = client.embeddings.create(input=[h], model=MODEL_NAME)
            rows.append({"ds": pd.Timestamp.utcnow(), "symbol": symbol, "headline": h, "embedding": resp.data[0].embedding})
        df = pd.DataFrame(rows)
        out = os.path.join(sentiment_dir, f"{symbol}_sentiment.parquet")
        df.to_parquet(out, index=False)
        logger.info(f"{symbol}: saved sentiment → {out}")
    except Exception as e:
        logger.error(f"{symbol}: sentiment error: {e}")

def batch_collect_sentiment():
    logger.info(f"Collecting sentiment for {len(underlyings)} underlyings…")
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        ex.map(fetch_and_store, underlyings)
    logger.info("F&O sentiment collection done.")

if __name__ == "__main__":
    batch_collect_sentiment()
