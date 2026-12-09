"""Tests for all data ingestion pipelines."""
from __future__ import annotations
import json
import sqlite3
import tempfile
from pathlib import Path
import pytest


def test_nse500_symbols_file_exists_and_is_valid():
    p = Path("config/nse500_symbols.json")
    assert p.exists(), "config/nse500_symbols.json not found — run scripts/update_nse500_universe.py"
    data = json.loads(p.read_text())
    assert isinstance(data, list)
    assert len(data) >= 400, f"Expected ≥400 symbols, got {len(data)}"
    assert all(isinstance(s, str) and s.isupper() for s in data[:10])


def test_definitions_seeded(tmp_path):
    """After seed_definitions runs, FTS5 definitions table has ≥40 terms."""
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE VIRTUAL TABLE definitions USING fts5("
        "id UNINDEXED, slug UNINDEXED, source_id UNINDEXED, source_url UNINDEXED,"
        "term, body, updated_at UNINDEXED, content='', tokenize='porter unicode61')"
    )
    conn.commit()
    conn.close()

    from scripts.seed_definitions import seed_definitions
    written = seed_definitions(db_path=str(db_path))

    conn = sqlite3.connect(str(db_path))
    count = conn.execute("SELECT COUNT(*) FROM definitions").fetchone()[0]
    conn.close()
    assert count >= 40, f"Expected ≥40 definitions, got {count}"
    assert written >= 40


def test_news_for_brief_reads_clean_class(tmp_path, monkeypatch):
    """news_for_brief must surface items with safety_class='clean' (not 'safe')."""
    import json as _json
    db_path = tmp_path / "t.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE news_items (id TEXT, title TEXT, excerpt TEXT, source_url TEXT,"
        " published_at TEXT, tickers TEXT, sectors TEXT, event_type TEXT, safety_class TEXT)"
    )
    conn.execute(
        "CREATE TABLE filings (id TEXT, title TEXT, excerpt TEXT, source_url TEXT,"
        " published_at TEXT, tickers TEXT, event_type TEXT, safety_class TEXT)"
    )
    conn.execute(
        "CREATE TABLE user_watchlist (user_id TEXT, symbol TEXT)"
    )
    conn.execute(
        "INSERT INTO news_items VALUES ('1','RBI holds rates','excerpt','url',"
        "'2026-06-13','[]','[]','economy','clean')"
    )
    conn.commit()
    conn.close()

    import services.brief.news_for_brief as nfb
    monkeypatch.setattr(nfb, "_DB_PATH", str(db_path))
    result = nfb.get_news_for_brief("user1", [])
    all_items = result.get("general", []) + result.get("economy", []) + result.get("corporate", []) + result.get("watchlist", [])
    assert len(all_items) >= 1, "Expected at least 1 item with safety_class='clean'"


def test_yfinance_fetcher_returns_dicts():
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch, MagicMock
    # Use a recent pubDate so the fetcher's since_hours (48h) cutoff doesn't drop it
    # as the wall-clock advances. A hardcoded date made this test time-dependent
    # (it silently started returning [] once that date aged past 48h).
    recent_pub = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    mock_ticker = MagicMock()
    mock_ticker.news = [
        {
            "id": "abc",
            "content": {
                "title": "TCS wins mega deal",
                "summary": "TCS announced a $500M contract.",
                "pubDate": recent_pub,
                "provider": {"displayName": "Economic Times"},
                "canonicalUrl": {"url": "https://economictimes.com/tcs-deal"},
            },
        }
    ]
    with patch("yfinance.Ticker", return_value=mock_ticker):
        from services.news_pipeline.yfinance_fetcher import fetch_stock_news
        results = fetch_stock_news("TCS", since_hours=48)

    assert len(results) == 1
    item = results[0]
    assert item["title"] == "TCS wins mega deal"
    assert item["excerpt"] == "TCS announced a $500M contract."
    assert item["source_id"] == "yfinance_news"
    assert item["safety_class"] == "clean"
    assert "TCS" in item["tickers"]


def test_yfinance_calendar_filings():
    import datetime as _dt
    from unittest.mock import patch, MagicMock
    mock_ticker = MagicMock()
    mock_ticker.calendar = {
        "Ex-Dividend Date": _dt.date(2026, 6, 18),
        "Earnings Date": [_dt.date(2026, 7, 18)],
        "Revenue Average": 471124000000,
    }
    with patch("yfinance.Ticker", return_value=mock_ticker):
        from services.news_pipeline import yfinance_fetcher
        import importlib; importlib.reload(yfinance_fetcher)
        results = yfinance_fetcher.fetch_calendar_filings("HDFCBANK")

    assert len(results) >= 1
    titles = [r["title"] for r in results]
    assert any("Ex-Dividend" in t or "Earnings" in t for t in titles)
    assert results[0]["safety_class"] == "clean"


def test_fundamentals_ingestion(tmp_path):
    db_path = tmp_path / "f.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE VIRTUAL TABLE fundamentals USING fts5("
        "id UNINDEXED, symbol UNINDEXED, as_of_date UNINDEXED,"
        "title, body, source_id UNINDEXED, safety_class UNINDEXED,"
        "tokenize='porter unicode61')"
    )
    conn.commit()
    conn.close()

    from unittest.mock import patch, MagicMock
    mock_ticker = MagicMock()
    mock_ticker.info = {
        "shortName": "RELIANCE INDUSTRIES LTD",
        "currentPrice": 1293.0,
        "trailingPE": 21.64,
        "forwardPE": 17.95,
        "totalRevenue": 10572189925376,
        "revenueGrowth": 0.125,
        "returnOnEquity": 0.0914,
        "debtToEquity": 36.653,
        "marketCap": 17497487048704,
        "sector": "Energy",
        "fiftyTwoWeekHigh": 1611.8,
        "fiftyTwoWeekLow": 1253.2,
    }
    with patch("yfinance.Ticker", return_value=mock_ticker):
        from scripts.ingest_fundamentals import ingest_symbol_fundamentals
        written = ingest_symbol_fundamentals("RELIANCE", db_path=str(db_path))

    assert written == 1
    conn = sqlite3.connect(str(db_path))
    body = conn.execute("SELECT body FROM fundamentals WHERE symbol = 'RELIANCE'").fetchone()
    conn.close()
    assert body is not None
    assert "P/E" in body[0]
    assert "Revenue" in body[0]


def test_daily_ingestion_pipeline_is_importable():
    from pipelines.daily_ingestion_pipeline import run_daily_ingestion
    assert callable(run_daily_ingestion)


def test_search_fundamentals_fts5(tmp_path, monkeypatch):
    """search_fundamentals returns results from the fundamentals FTS5 table."""
    db_path = tmp_path / "f2.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE VIRTUAL TABLE fundamentals USING fts5("
        "id UNINDEXED, symbol UNINDEXED, as_of_date UNINDEXED,"
        "title, body, source_id UNINDEXED, safety_class UNINDEXED,"
        "tokenize='porter unicode61')"
    )
    conn.execute(
        "INSERT INTO fundamentals VALUES ('id1','TCS','2026-06-13',"
        "'TCS fundamental snapshot 2026-06-13',"
        "'TATA CONSULTANCY TCS PE ratio 23x Revenue 2.5T ROE 50 percent',"
        "'yfinance','clean')"
    )
    conn.commit()
    conn.close()

    import services.retrieval.tier2_search as t2s
    monkeypatch.setattr(t2s, "_DB_PATH", db_path)
    monkeypatch.setattr(t2s, "_IS_POSTGRES", False)

    results = t2s.search_fundamentals("TCS revenue PE ratio", symbol="TCS")
    assert len(results) >= 1
    assert results[0]["chunk_id"] == "id1"
    assert "excerpt" in results[0]
    assert "published_at" in results[0]
