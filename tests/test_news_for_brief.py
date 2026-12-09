from __future__ import annotations
import sqlite3
from pathlib import Path
import sys
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent.parent))

from services.brief import news_for_brief as nfb


def _mk_db(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE news_items (id TEXT, title TEXT, excerpt TEXT, source_url TEXT, "
        "published_at TEXT, tickers TEXT, sectors TEXT, event_type TEXT, safety_class TEXT)"
    )
    conn.execute(
        "CREATE TABLE filings (id TEXT, title TEXT, excerpt TEXT, source_url TEXT, "
        "published_at TEXT, tickers TEXT, event_type TEXT, safety_class TEXT)"
    )
    conn.execute(
        "INSERT INTO news_items VALUES "
        "('1','RBI holds rates','...','u','2026-05-25','[]','[]','economy','clean')"
    )
    conn.execute(
        "INSERT INTO news_items VALUES "
        "('2','TCS wins deal','...','u','2026-05-25','[\"TCS\"]','[]','general','clean')"
    )
    conn.execute(
        "INSERT INTO news_items VALUES "
        "('3','spam headline','...','u','2026-05-25','[]','[]','general','blocked')"
    )
    conn.execute(
        "INSERT INTO filings VALUES "
        "('4','RELIANCE board meeting','...','u','2026-05-25','[\"RELIANCE\"]','announcement','clean')"
    )
    conn.commit()
    conn.close()
    return str(db)


def test_buckets_and_safety_filter(tmp_path):
    db = _mk_db(tmp_path)
    with patch("services.brief.news_for_brief._DB_PATH", db):
        out = nfb.get_news_for_brief(user_id="u1", symbols=["TCS"])
    titles = {n["title"] for bucket in out.values() for n in bucket}
    assert "spam headline" not in titles                         # blocked excluded
    assert any(n["title"] == "RBI holds rates" for n in out["economy"])
    assert any(n["title"] == "RELIANCE board meeting" for n in out["corporate"])
    assert any(n["title"] == "TCS wins deal" for n in out["watchlist"])


def test_empty_db_returns_empty_buckets(tmp_path):
    db = tmp_path / "empty.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE news_items (id TEXT, title TEXT, excerpt TEXT, source_url TEXT, "
        "published_at TEXT, tickers TEXT, sectors TEXT, event_type TEXT, safety_class TEXT)"
    )
    conn.execute(
        "CREATE TABLE filings (id TEXT, title TEXT, excerpt TEXT, source_url TEXT, "
        "published_at TEXT, tickers TEXT, event_type TEXT, safety_class TEXT)"
    )
    conn.commit()
    conn.close()
    with patch("services.brief.news_for_brief._DB_PATH", str(db)):
        out = nfb.get_news_for_brief(user_id="u1", symbols=[])
    assert out["economy"] == []
    assert out["corporate"] == []
    assert out["watchlist"] == []
    assert out["general"] == []


def test_missing_watchlist_table_does_not_crash(tmp_path):
    # DB without user_watchlist table — should still return results
    db = tmp_path / "no_wl.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE news_items (id TEXT, title TEXT, excerpt TEXT, source_url TEXT, "
        "published_at TEXT, tickers TEXT, sectors TEXT, event_type TEXT, safety_class TEXT)"
    )
    conn.execute(
        "CREATE TABLE filings (id TEXT, title TEXT, excerpt TEXT, source_url TEXT, "
        "published_at TEXT, tickers TEXT, event_type TEXT, safety_class TEXT)"
    )
    conn.execute(
        "INSERT INTO news_items VALUES "
        "('1','Market update','...','u','2026-05-25','[]','[]','economy','clean')"
    )
    conn.commit()
    conn.close()
    with patch("services.brief.news_for_brief._DB_PATH", str(db)):
        out = nfb.get_news_for_brief(user_id="u1", symbols=[])
    assert any(n["title"] == "Market update" for n in out["economy"])
