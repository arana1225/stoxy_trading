"""Home 'Try Asking' suggestions — deterministic, grounded in latest news, SEBI-safe.

Hermetic: a temp SQLite news_items table is created and _DB_PATH monkeypatched.
"""
from __future__ import annotations

import json
import sqlite3

import pytest


def _make_news_db(tmp_path, rows):
    """rows: list of (title, published_at, tickers(list), event_type, safety_class)."""
    db = tmp_path / "news.db"
    con = sqlite3.connect(str(db))
    con.execute(
        "CREATE TABLE news_items (title TEXT, excerpt TEXT, source_url TEXT, "
        "published_at TEXT, retrieved_at TEXT, tickers TEXT, sectors TEXT, "
        "event_type TEXT, safety_class TEXT)"
    )
    for title, published_at, tickers, event_type, safety in rows:
        con.execute(
            "INSERT INTO news_items (title, published_at, tickers, event_type, safety_class) "
            "VALUES (?,?,?,?,?)",
            (title, published_at, json.dumps(tickers), event_type, safety),
        )
    con.commit()
    con.close()
    return db


def setup_function(_):
    from services.suggestions import generator
    generator._CACHE.clear()


def test_suggestions_are_built_from_recent_news_tickers(tmp_path, monkeypatch):
    from services.suggestions import generator

    db = _make_news_db(tmp_path, [
        ("Tata Motors JLR sales jump", "2999-01-03", ["TATAMOTORS"], "news", "clean"),
        ("Infosys wins large deal", "2999-01-02", ["INFY"], "order", "clean"),
    ])
    monkeypatch.setattr(generator, "_DB_PATH", str(db))
    monkeypatch.setattr(generator, "_LOOKBACK_DAYS", 400000)  # keep the far-future rows in-window

    out = generator.get_home_suggestions(limit=6)
    joined = " ".join(s["text"] for s in out)
    assert "TATAMOTORS" in joined
    assert "INFY" in joined
    # Every suggestion has text + tag.
    assert all(s.get("text") and s.get("tag") for s in out)


def test_event_type_uses_specific_template(tmp_path, monkeypatch):
    from services.suggestions import generator

    db = _make_news_db(tmp_path, [
        ("Reliance Q3 results beat", "2999-01-03", ["RELIANCE"], "earnings", "clean"),
    ])
    monkeypatch.setattr(generator, "_DB_PATH", str(db))
    monkeypatch.setattr(generator, "_LOOKBACK_DAYS", 400000)

    out = generator.get_home_suggestions(limit=6)
    reliance = next(s for s in out if "RELIANCE" in s["text"])
    assert "results" in reliance["text"].lower()  # earnings → results template


def test_blocked_news_is_excluded(tmp_path, monkeypatch):
    from services.suggestions import generator

    db = _make_news_db(tmp_path, [
        ("Pump and dump tip", "2999-01-03", ["SCAMCO"], "news", "blocked"),
    ])
    monkeypatch.setattr(generator, "_DB_PATH", str(db))
    monkeypatch.setattr(generator, "_LOOKBACK_DAYS", 400000)

    out = generator.get_home_suggestions(limit=6)
    assert all("SCAMCO" not in s["text"] for s in out)


def test_one_suggestion_per_ticker(tmp_path, monkeypatch):
    from services.suggestions import generator

    db = _make_news_db(tmp_path, [
        ("TCS news A", "2999-01-03", ["TCS"], "news", "clean"),
        ("TCS news B", "2999-01-02", ["TCS"], "news", "clean"),
    ])
    monkeypatch.setattr(generator, "_DB_PATH", str(db))
    monkeypatch.setattr(generator, "_LOOKBACK_DAYS", 400000)

    # Dedup is a property of the news-derived feed (the evergreen fallback pool is
    # separate curated content and may legitimately mention the same ticker).
    news_derived = generator._build_from_news(limit=6)
    tcs = [s for s in news_derived if "TCS" in s["text"]]
    assert len(tcs) == 1


def test_empty_news_falls_back_to_evergreen(tmp_path, monkeypatch):
    from services.suggestions import generator

    db = _make_news_db(tmp_path, [])
    monkeypatch.setattr(generator, "_DB_PATH", str(db))

    out = generator.get_home_suggestions(limit=6)
    assert len(out) == 6  # padded from fallback
    assert all(s.get("text") for s in out)


def test_missing_db_falls_back_gracefully(tmp_path, monkeypatch):
    from services.suggestions import generator

    monkeypatch.setattr(generator, "_DB_PATH", str(tmp_path / "does-not-exist.db"))
    out = generator.get_home_suggestions(limit=5)
    assert len(out) == 5
    assert all(s.get("text") for s in out)


def test_no_advice_language_in_suggestions(tmp_path, monkeypatch):
    """SEBI: suggestions must be informational, never imperative buy/sell advice."""
    from services.suggestions import generator

    db = _make_news_db(tmp_path, [
        ("Adani news", "2999-01-03", ["ADANIENT"], "news", "clean"),
    ])
    monkeypatch.setattr(generator, "_DB_PATH", str(db))
    monkeypatch.setattr(generator, "_LOOKBACK_DAYS", 400000)

    out = generator.get_home_suggestions(limit=6)
    banned = ["should i buy", "should i sell", "buy now", "sell now", "must buy"]
    for s in out:
        low = s["text"].lower()
        assert not any(b in low for b in banned)


def test_limit_respected(tmp_path, monkeypatch):
    from services.suggestions import generator

    rows = [(f"News {i}", "2999-01-03", [f"SYM{i}"], "news", "clean") for i in range(20)]
    db = _make_news_db(tmp_path, rows)
    monkeypatch.setattr(generator, "_DB_PATH", str(db))
    monkeypatch.setattr(generator, "_LOOKBACK_DAYS", 400000)

    out = generator.get_home_suggestions(limit=4)
    assert len(out) == 4
