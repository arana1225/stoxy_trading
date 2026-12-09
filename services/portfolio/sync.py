"""
Portfolio sync service — P1.1.

Responsibilities:
  1. Pull holdings/positions from the connected broker.
  2. Write a snapshot row to user_holdings_snapshot.
  3. Cache the result in Redis (TTL: 5 min for holdings, 60 s for positions).
  4. Expose get_holdings_for_user() / get_positions_for_user() for the tool
     catalog and the API router — both read from cache, falling back to DB.

§2.4 sync cadence:
  - Holdings: connect + every 30 min (market hours) + post-close.
  - Positions: every 5 min (market hours) — not cached to DB (intraday only).

SECURITY: raw tokens never leave this module; broker_account_id is passed to
the snapshot table but never the access_token.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import sqlite3
import threading
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"

# Redis TTLs (seconds)
_HOLDINGS_TTL = 300   # 5 min
_POSITIONS_TTL = 60   # 60 s


class NoActiveBrokerError(RuntimeError):
    """No active broker account for the user (never connected, or connected then
    expired and not reconnected). An EXPECTED, benign state — callers should treat
    it as 'nothing to sync, prompt (re)connect', not as a failure to log loudly.

    Subclasses RuntimeError so existing broad ``except RuntimeError`` handlers keep
    working unchanged.
    """


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _db_conn() -> sqlite3.Connection:
    key = os.getenv("SQLCIPHER_KEY", "")
    try:
        if key:
            import sqlcipher3  # type: ignore[import]
            conn = sqlcipher3.connect(str(_DB_PATH))
            conn.execute(f"PRAGMA key='{key}';")
        else:
            conn = sqlite3.connect(str(_DB_PATH))
    except ImportError:
        conn = sqlite3.connect(str(_DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.row_factory = sqlite3.Row
    return conn


def _get_broker_account(user_id: str, broker: str | None = None) -> Optional[dict]:
    """Return the user's active broker account.

    When *broker* is given, look up that broker specifically. When omitted,
    return the most-recently-connected active account for ANY broker, so sync
    routes to whichever broker the user actually connected (Zerodha, Upstox, or
    Groww). The returned dict always includes the resolved ``broker``.
    """
    conn = _db_conn()
    try:
        if broker is not None:
            row = conn.execute(
                "SELECT id, status, broker FROM user_broker_accounts "
                "WHERE user_id=? AND broker=? AND status='active'",
                (user_id, broker),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT id, status, broker FROM user_broker_accounts "
                "WHERE user_id=? AND status='active' "
                "ORDER BY connected_at DESC LIMIT 1",
                (user_id,),
            ).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# Redis helpers (degrade gracefully when Redis is absent)
# ---------------------------------------------------------------------------

def _redis():
    url = os.getenv("REDIS_URL", "")
    if not url:
        return None
    try:
        import redis  # type: ignore[import]
        return redis.from_url(url, decode_responses=True)
    except Exception as exc:
        logger.debug("Redis unavailable: %s", exc)
        return None


def _cache_get(key: str) -> Optional[list]:
    r = _redis()
    if r is None:
        return None
    try:
        raw = r.get(key)
        return json.loads(raw) if raw else None
    except Exception:
        return None


def _cache_set(key: str, value: list, ttl: int) -> None:
    r = _redis()
    if r is None:
        return
    try:
        r.setex(key, ttl, json.dumps(value))
    except Exception as exc:
        logger.debug("Redis set failed: %s", exc)


def _cache_delete(key: str) -> None:
    r = _redis()
    if r is None:
        return
    try:
        r.delete(key)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Background sector + market-cap classification
# ---------------------------------------------------------------------------

def _start_bg_classify(symbols: list[str]) -> None:
    """
    Fire-and-forget: classify symbols not yet in sector_map.yaml.

    Runs in a daemon thread so it never blocks a sync request.
    Clears the taxonomy lru_cache and updates SECTOR_MAP/_MKTCAP_FROM_TAXONOMY
    in-place so subsequent decompose calls in the same process see the new data.
    """
    def _run() -> None:
        try:
            from core.sector_taxonomy import get_sector_map, get_market_cap_tier_map, reload_taxonomy
            sector_map = get_sector_map()
            unknown = [s for s in symbols if sector_map.get(s, "Unknown") == "Unknown"]
            if not unknown:
                return
            logger.info(
                "[sync] background classify: %d unmapped symbols: %s",
                len(unknown), ", ".join(unknown),
            )
            from scripts.auto_classify_sectors import auto_classify_sectors
            auto_classify_sectors(symbols=unknown, rate_limit_s=0.3)
            reload_taxonomy()
            # Propagate new entries to decomposer's module-level dicts (in-place
            # mutation so all existing references see the update without reimport).
            from services.risk import portfolio_decomposer as _pd
            _pd.SECTOR_MAP.update(get_sector_map())
            _pd._MKTCAP_FROM_TAXONOMY.update(get_market_cap_tier_map())
            logger.info("[sync] background classify: done — %d symbols added", len(unknown))
        except Exception as exc:
            logger.debug("[sync] background classify: suppressed error: %s", exc)

    threading.Thread(target=_run, daemon=True, name="sector-classify-bg").start()


# ---------------------------------------------------------------------------
# Core sync — pull from broker, write snapshot, update cache
# ---------------------------------------------------------------------------

def _vault_for(broker: str):
    """Return the token-vault instance for *broker*."""
    if broker == "upstox":
        from services.broker.upstox.token_vault import UpstoxTokenVault
        return UpstoxTokenVault()
    if broker == "groww":
        from services.broker.groww.token_vault import GrowwTokenVault
        return GrowwTokenVault()
    from services.broker.zerodha.token_vault import ZerodhaTokenVault
    return ZerodhaTokenVault()


def _load_active_bundle(user_id: str, broker: str = "zerodha"):
    """Return a live token bundle for *broker*, or raise AuthExpiredError.

    Groww holds refresh material (API key + TOTP seed), so an expired daily token
    is regenerated transparently — no reconnect. Zerodha/Upstox have no
    server-side refresh: a missing/expired token flips the account to 'expired'
    (so the UI's reconnect prompt fires) and raises, instead of hammering the
    broker and logging a raw error on every request.
    """
    from services.broker.zerodha.client import AuthExpiredError

    if broker == "groww":
        from services.broker.groww.token_vault import GrowwTokenVault
        bundle = GrowwTokenVault().load_or_refresh(user_id)
        if bundle is None:
            raise AuthExpiredError(f"No active/refreshable Groww token for user_id={user_id!r}")
        return bundle

    vault = _vault_for(broker)
    bundle = vault.load(user_id)
    if bundle is None:
        raise AuthExpiredError(f"No active {broker} token for user_id={user_id!r}")

    exp = bundle.expires_at
    if exp.tzinfo is None:  # normalize naive timestamps to UTC before comparing
        exp = exp.replace(tzinfo=datetime.timezone.utc)
    if exp <= datetime.datetime.now(datetime.timezone.utc):
        vault.mark_expired(user_id)
        raise AuthExpiredError(f"{broker} token expired for user_id={user_id!r}")
    return bundle


def sync_holdings(user_id: str) -> list[dict]:
    """
    Pull holdings from the broker, persist a snapshot, refresh Redis cache.
    Returns the holdings as a list of dicts (broker-neutral format).
    Raises RuntimeError if no active broker account is found, or AuthExpiredError
    if the Zerodha token is missing/expired (caller surfaces a reconnect prompt).
    """
    account = _get_broker_account(user_id)
    if not account:
        raise NoActiveBrokerError(f"No active broker account for user_id={user_id!r}")
    broker = account.get("broker", "zerodha")

    from services.broker import get_broker_client
    from services.broker.zerodha.client import AuthExpiredError

    client = get_broker_client(broker, _load_active_bundle(user_id, broker))
    try:
        holdings = client.get_holdings()
    except AuthExpiredError:
        # Token died server-side (or expiry metadata was absent): flip the account
        # to 'expired' so the UI prompts reconnect, then propagate.
        _vault_for(broker).mark_expired(user_id)
        raise

    rows = [
        {
            "symbol": h.symbol,
            "exchange": h.exchange,
            "isin": h.isin,
            "qty": h.quantity,
            "avg_price": h.avg_price,
            "ltp": h.last_price,
            "pnl": h.pnl,
            "day_change": h.day_change,
        }
        for h in holdings
    ]

    _write_snapshot(user_id, account["id"], holdings)
    _update_last_synced(user_id, broker)

    cache_key = f"holdings:{user_id}"
    _cache_set(cache_key, rows, _HOLDINGS_TTL)
    logger.info("Holdings synced for user_id=%s — %d rows", user_id, len(rows))
    _start_bg_classify([row["symbol"] for row in rows])
    return rows


def sync_positions(user_id: str) -> list[dict]:
    """Pull intraday positions from the broker (not written to DB)."""
    account = _get_broker_account(user_id)
    if not account:
        raise NoActiveBrokerError(f"No active broker account for user_id={user_id!r}")
    broker = account.get("broker", "zerodha")

    from services.broker import get_broker_client
    from services.broker.zerodha.client import AuthExpiredError

    client = get_broker_client(broker, _load_active_bundle(user_id, broker))
    try:
        positions = client.get_positions()
    except AuthExpiredError:
        _vault_for(broker).mark_expired(user_id)
        raise

    rows = [
        {
            "symbol": p.symbol,
            "exchange": p.exchange,
            "product": p.product,
            "qty": p.quantity,
            "overnight_qty": p.overnight_quantity,
            "buy_price": p.buy_price,
            "sell_price": p.sell_price,
            "pnl": p.pnl,
            "unrealised": p.unrealised,
            "realised": p.realised,
        }
        for p in positions
    ]

    cache_key = f"positions:{user_id}"
    _cache_set(cache_key, rows, _POSITIONS_TTL)
    return rows


# ---------------------------------------------------------------------------
# Read paths (cache → DB fallback)
# ---------------------------------------------------------------------------

def get_holdings_for_user(user_id: str) -> tuple[list[dict], str, bool]:
    """
    Return (holdings, as_of_iso, stale).
    Reads from Redis cache first; falls back to the latest DB snapshot.
    Triggers a live sync if neither cache nor snapshot exists.
    """
    cache_key = f"holdings:{user_id}"
    cached = _cache_get(cache_key)
    if cached is not None:
        as_of = datetime.datetime.utcnow().isoformat()
        return cached, as_of, False

    # DB fallback: latest snapshot
    rows, as_of = _read_latest_snapshot(user_id)
    if rows:
        stale = _is_stale(as_of, threshold_minutes=35)
        return rows, as_of, stale

    # No data at all — trigger a fresh sync
    try:
        rows = sync_holdings(user_id)
        as_of = datetime.datetime.utcnow().isoformat()
        return rows, as_of, False
    except NoActiveBrokerError:
        # Expected: user has no connected broker. Return empty + stale so the UI
        # prompts a connect — no error spam.
        logger.debug("Holdings: no active broker for user_id=%s", user_id)
        return [], datetime.datetime.utcnow().isoformat(), True
    except Exception as exc:
        logger.warning("Holdings sync failed for user_id=%s: %s", user_id, exc)
        return [], datetime.datetime.utcnow().isoformat(), True


def get_positions_for_user(user_id: str) -> tuple[list[dict], str]:
    """Return (positions, as_of_iso). Always attempts a live pull."""
    cache_key = f"positions:{user_id}"
    cached = _cache_get(cache_key)
    if cached is not None:
        as_of = datetime.datetime.utcnow().isoformat()
        return cached, as_of

    try:
        rows = sync_positions(user_id)
    except NoActiveBrokerError:
        logger.debug("Positions: no active broker for user_id=%s", user_id)
        rows = []
    except Exception as exc:
        logger.warning("Positions sync failed for user_id=%s: %s", user_id, exc)
        rows = []
    as_of = datetime.datetime.utcnow().isoformat()
    return rows, as_of


# ---------------------------------------------------------------------------
# DB snapshot helpers
# ---------------------------------------------------------------------------

def _write_snapshot(user_id: str, broker_account_id: int, holdings) -> None:
    now = datetime.datetime.utcnow().isoformat()
    conn = _db_conn()
    try:
        for h in holdings:
            conn.execute(
                """
                INSERT INTO user_holdings_snapshot
                    (user_id, broker_account_id, symbol, exchange, isin,
                     quantity, avg_price, last_price, pnl, day_change, snapshot_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    broker_account_id,
                    h.symbol,
                    h.exchange,
                    h.isin,
                    h.quantity,
                    h.avg_price,
                    h.last_price,
                    h.pnl,
                    h.day_change,
                    now,
                ),
            )
        conn.commit()
    finally:
        conn.close()


def _update_last_synced(user_id: str, broker: str = "zerodha") -> None:
    conn = _db_conn()
    try:
        conn.execute(
            "UPDATE user_broker_accounts SET last_synced_at=datetime('now') "
            "WHERE user_id=? AND broker=?",
            (user_id, broker),
        )
        conn.commit()
    finally:
        conn.close()


def _read_latest_snapshot(user_id: str) -> tuple[list[dict], str]:
    """Return (rows, snapshot_at_iso) for the latest snapshot, or ([], '')."""
    conn = _db_conn()
    try:
        # Get the most recent snapshot_at for this user
        try:
            row = conn.execute(
                "SELECT MAX(snapshot_at) AS latest FROM user_holdings_snapshot WHERE user_id=?",
                (user_id,),
            ).fetchone()
        except sqlite3.OperationalError as exc:
            # No table yet (fresh clone before the migration runner, or a DB
            # created on demand). INV-MONEY-008 requires the overview to degrade
            # gracefully, so report "no holdings" instead of surfacing a 500.
            logger.warning("holdings snapshot unavailable (%s) — treating as empty", exc)
            return [], ""
        latest = row["latest"] if row else None
        if not latest:
            return [], ""

        holdings = conn.execute(
            """
            SELECT symbol, exchange, isin, quantity, avg_price, last_price, pnl, day_change
            FROM user_holdings_snapshot
            WHERE user_id=? AND snapshot_at=?
            ORDER BY symbol
            """,
            (user_id, latest),
        ).fetchall()
    finally:
        conn.close()

    rows = [
        {
            "symbol": r["symbol"],
            "exchange": r["exchange"],
            "isin": r["isin"],
            "qty": r["quantity"],
            "avg_price": r["avg_price"],
            "ltp": r["last_price"],
            "pnl": r["pnl"],
            "day_change": r["day_change"],
        }
        for r in holdings
    ]
    return rows, latest


def _is_stale(as_of_iso: str, threshold_minutes: int = 35) -> bool:
    if not as_of_iso:
        return True
    try:
        as_of = datetime.datetime.fromisoformat(as_of_iso)
        age = (datetime.datetime.utcnow() - as_of).total_seconds() / 60
        return age > threshold_minutes
    except Exception:
        return True


def sync_trades_today(user_id: str) -> int:
    """Pull today's executed trades from Kite and upsert into user_trade_history.

    Uses INSERT OR IGNORE on (user_id, broker_trade_id) so re-runs are safe.
    Returns the count of newly inserted rows.
    """
    account = _get_broker_account(user_id)
    if not account:
        raise NoActiveBrokerError(f"No active broker account for user_id={user_id!r}")
    broker = account.get("broker", "zerodha")

    from services.broker import get_broker_client
    from services.broker.zerodha.client import AuthExpiredError

    client = get_broker_client(broker, _load_active_bundle(user_id, broker))
    try:
        trades = client.get_trades()
    except AuthExpiredError:
        _vault_for(broker).mark_expired(user_id)
        raise

    if not trades:
        return 0

    conn = _db_conn()
    inserted = 0
    try:
        for t in trades:
            try:
                cursor = conn.execute(
                    """
                    INSERT OR IGNORE INTO user_trade_history
                        (user_id, broker_account_id, broker_trade_id, broker_order_id,
                         symbol, exchange, side, quantity, price, trade_ts, source)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'api_accumulation')
                    """,
                    (
                        user_id,
                        account["id"],
                        str(t.trade_id),
                        str(t.order_id),
                        t.symbol,
                        t.exchange,
                        t.transaction_type.lower(),
                        float(t.quantity),
                        float(t.price),
                        t.trade_ts.isoformat() if t.trade_ts else datetime.datetime.utcnow().isoformat(),
                    ),
                )
                inserted += cursor.rowcount
            except Exception as exc:
                logger.warning("sync_trades_today: skipping trade_id=%s: %s", t.trade_id, exc)
        conn.commit()
    finally:
        conn.close()

    logger.info("Trades synced for user_id=%s — %d new rows today", user_id, inserted)
    return inserted


def sync_all(user_id: str) -> dict:
    """Sync holdings and today's trades together. Returns a summary dict."""
    result: dict = {}
    try:
        holdings = sync_holdings(user_id)
        result["holdings_count"] = len(holdings)
    except Exception as exc:
        logger.error("sync_all: holdings failed user_id=%s: %s", user_id, exc)
        result["holdings_error"] = str(exc)

    try:
        new_trades = sync_trades_today(user_id)
        result["new_trades"] = new_trades
    except Exception as exc:
        logger.error("sync_all: trades failed user_id=%s: %s", user_id, exc)
        result["trades_error"] = str(exc)

    return result


def invalidate_holdings_cache(user_id: str) -> None:
    """Call after disconnect or re-auth to force a fresh pull on next request."""
    _cache_delete(f"holdings:{user_id}")
    _cache_delete(f"positions:{user_id}")
