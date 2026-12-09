import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from stocks.data_ingestion import fetch_news_sentiment


class NewsSentimentRefreshTest(unittest.TestCase):
    def test_alphavantage_no_ticker_matches_writes_neutral_sentiment_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir)
            cfg = {
                "underlyings": ["RELIANCE", "TCS"],
                "output_dir": str(output_dir),
                "date_range": {"from": "2026-04-26", "to": "2026-05-03"},
                "news": {
                    "provider": "alphavantage",
                    "lookback_days": 7,
                    "alphavantage_topics": ["NSE"],
                    "raw_articles_enabled": False,
                    "min_relevance_score": 0.5,
                },
                "sentiment": {"enabled": True},
            }
            articles = pd.DataFrame(
                [
                    {
                        "time_published": "20260501T100000",
                        "title": "Market update",
                        "summary": "Broad index news",
                        "source": "Example",
                        "url": "https://example.test/news",
                        "ticker_sentiment": [],
                    }
                ]
            )

            with (
                patch.object(fetch_news_sentiment, "load_stocks_config", return_value=cfg),
                patch.object(fetch_news_sentiment, "_fetch_alphavantage_news", return_value=articles),
                patch.object(fetch_news_sentiment, "_extract_alphavantage_article_rows", return_value=pd.DataFrame()),
            ):
                fetch_news_sentiment.batch_fetch_news_sentiment()

            for ticker in cfg["underlyings"]:
                path = output_dir / "news_sentiment" / f"{ticker}_news_sentiment.parquet"
                self.assertTrue(path.exists(), f"missing neutral sentiment file for {ticker}")
                df = pd.read_parquet(path)
                self.assertEqual(len(df), 1)
                self.assertEqual(df.loc[0, "ticker"], ticker)
                self.assertEqual(float(df.loc[0, "news_article_count"]), 0.0)
                self.assertEqual(float(df.loc[0, "news_sentiment_score"]), 0.0)


if __name__ == "__main__":
    unittest.main()
