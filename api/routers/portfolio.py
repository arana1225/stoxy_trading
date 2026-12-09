"""
Portfolio API router — P1.1 / P1.2.

Endpoints (§2.7):
  GET  /portfolio/holdings              → {holdings, as_of, stale}
  GET  /portfolio/positions             → {positions, as_of}
  GET  /portfolio/health                → {portfolio_metrics, sector_exposure, coverage, …} via decompose_from_holdings
  POST /portfolio/history/import        → 202 {job_id}   (multipart XLSX/CSV)
  GET  /portfolio/history/import/{job_id} → {status, rows_imported, errors}
  GET  /portfolio/history               → {trades, page, total}

JWT required; user_id always from request.state.user.id.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from services.auth.deps import get_current_user
from services.auth.middleware import UserClaims

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/portfolio", tags=["portfolio"])

_REPO_ROOT = Path(__file__).parent.parent.parent
_DB_PATH = _REPO_ROOT / "storage" / "stoxy.db"
_PAGE_SIZE = 50


# ---------------------------------------------------------------------------
# DB helper (shared with sync.py pattern)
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


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------

class HoldingItem(BaseModel):
    symbol: str
    exchange: str
    isin: Optional[str]
    qty: float
    avg_price: float
    ltp: float
    pnl: float
    day_change: float


class HoldingsResponse(BaseModel):
    holdings: list[HoldingItem]
    as_of: str
    stale: bool


class PositionItem(BaseModel):
    symbol: str
    exchange: str
    product: str
    qty: int
    overnight_qty: int
    buy_price: float
    sell_price: float
    pnl: float
    unrealised: float
    realised: float


class PositionsResponse(BaseModel):
    positions: list[PositionItem]
    as_of: str


class ImportJobStatus(BaseModel):
    job_id: str
    status: str
    rows_imported: int
    errors: list[str]


class TradeItem(BaseModel):
    symbol: str
    exchange: str
    side: str
    qty: float
    price: float
    trade_ts: str
    source: str


class TradeHistoryResponse(BaseModel):
    trades: list[TradeItem]
    page: int
    total: int


# ---------------------------------------------------------------------------
# Holdings / positions endpoints (P1.1)
# ---------------------------------------------------------------------------

@router.get("/holdings", response_model=HoldingsResponse)
def get_holdings(
    background_tasks: BackgroundTasks,
    user: UserClaims = Depends(get_current_user),
) -> HoldingsResponse:
    from services.portfolio.sync import get_holdings_for_user

    try:
        rows, as_of, stale = get_holdings_for_user(user.id)
    except Exception as exc:
        logger.error("get_holdings failed user_id=%s: %s", user.id, exc)
        raise HTTPException(
            status_code=503,
            detail={"code": "broker_unavailable", "message": str(exc)},
        )

    if stale:
        background_tasks.add_task(_bg_sync_holdings, user.id)

    return HoldingsResponse(
        holdings=[HoldingItem(**h) for h in rows],
        as_of=as_of,
        stale=stale,
    )


@router.get("/positions", response_model=PositionsResponse)
def get_positions(
    user: UserClaims = Depends(get_current_user),
) -> PositionsResponse:
    from services.portfolio.sync import get_positions_for_user

    try:
        rows, as_of = get_positions_for_user(user.id)
    except Exception as exc:
        logger.error("get_positions failed user_id=%s: %s", user.id, exc)
        raise HTTPException(
            status_code=503,
            detail={"code": "broker_unavailable", "message": str(exc)},
        )

    return PositionsResponse(
        positions=[PositionItem(**p) for p in rows],
        as_of=as_of,
    )


@router.get("/health")
def portfolio_health(
    background_tasks: BackgroundTasks,
    user: UserClaims = Depends(get_current_user),
):
    """
    Full portfolio risk decomposition from live holdings.
    Returns NIFTY beta, sector/market-cap exposure, concentration warnings,
    and portfolio-level metrics (daily vol, 1-day VaR).
    """
    from services.portfolio.sync import get_holdings_for_user
    from services.risk.portfolio_decomposer import decompose_from_holdings

    try:
        rows, as_of, stale = get_holdings_for_user(user.id)
    except Exception as exc:
        err_str = str(exc).lower()
        # Kite token-expiry errors contain "token" and "invalid/expired" keywords
        if any(k in err_str for k in ("token", "invalid token", "access_token", "403")):
            logger.warning("portfolio_health: token expired user_id=%s", user.id)
            raise HTTPException(
                status_code=503,
                detail={"code": "token_expired", "message": "Zerodha token expired. Please reconnect."},
            )
        logger.error("portfolio_health: holdings fetch failed user_id=%s: %s", user.id, exc)
        raise HTTPException(
            status_code=503,
            detail={"code": "broker_unavailable", "message": str(exc)},
        )

    if stale:
        background_tasks.add_task(_bg_sync_holdings, user.id)

    if not rows:
        return {"status": "no_holdings", "as_of": as_of, "stale": stale}

    decomposition = decompose_from_holdings(rows)
    return {**decomposition, "as_of": as_of, "stale": stale, "user_tier": user.tier}


@router.get("/overview")
def portfolio_overview(
    user: UserClaims = Depends(get_current_user),
):
    """Connected Home fan-collect: health + events + guardian + brief teaser + holdings."""
    from services.portfolio.overview import build_portfolio_overview, TokenExpiredError
    try:
        return build_portfolio_overview(user.id, tier=user.tier)
    except TokenExpiredError:
        raise HTTPException(
            status_code=503,
            detail={"code": "token_expired", "message": "Zerodha token expired. Please reconnect."},
        )


@router.get("/attention")
def portfolio_attention(user: UserClaims = Depends(get_current_user)):
    """Prioritized 'needs attention' feed: guardian alerts + events + tax actions."""
    from services.portfolio.attention import build_attention
    from services.portfolio.overview import _has_trade_history
    try:
        return build_attention(user.id, has_trade_history=_has_trade_history(user.id))
    except Exception as exc:
        logger.error("portfolio_attention failed user_id=%s: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/performance")
def portfolio_performance(
    timeframe: str = "month",
    user: UserClaims = Depends(get_current_user),
):
    """Portfolio value curve vs NIFTY for week|month|quarter|year (rebased to 100)."""
    if timeframe not in {"week", "month", "quarter", "year"}:
        raise HTTPException(status_code=400, detail={"code": "bad_timeframe"})
    from services.portfolio.performance import compute_performance
    return compute_performance(user.id, timeframe=timeframe)


# ---------------------------------------------------------------------------
# Console import endpoints (P1.2)
# ---------------------------------------------------------------------------

@router.post("/history/import", status_code=202)
async def import_trade_history(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    user: UserClaims = Depends(get_current_user),
):
    """Accept a Zerodha Console tradebook (XLSX or CSV) and queue a parse job.

    Returns 202 {job_id}. Poll GET /portfolio/history/import/{job_id} for status.
    """
    fname = file.filename or "tradebook.xlsx"
    if not (fname.lower().endswith(".xlsx") or fname.lower().endswith(".csv")):
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_format", "message": "Only .xlsx and .csv files are accepted."},
        )

    content = await file.read()
    if len(content) == 0:
        raise HTTPException(
            status_code=400,
            detail={"code": "empty_file", "message": "The uploaded file is empty."},
        )

    job_id = str(uuid.uuid4())
    _create_import_job(user.id, job_id)
    background_tasks.add_task(_bg_import_trades, user.id, job_id, content, fname)
    return {"job_id": job_id}


@router.get("/history/import/{job_id}", response_model=ImportJobStatus)
def get_import_job_status(
    job_id: str,
    user: UserClaims = Depends(get_current_user),
) -> ImportJobStatus:
    """Poll the status of an async import job."""
    conn = _db_conn()
    try:
        row = conn.execute(
            "SELECT id, status, rows_imported, errors FROM import_jobs WHERE id=? AND user_id=?",
            (job_id, user.id),
        ).fetchone()
    finally:
        conn.close()

    if not row:
        raise HTTPException(
            status_code=404,
            detail={"code": "job_not_found", "message": f"No import job {job_id!r} for this user."},
        )

    return ImportJobStatus(
        job_id=row["id"],
        status=row["status"],
        rows_imported=row["rows_imported"],
        errors=json.loads(row["errors"]),
    )


@router.get("/history", response_model=TradeHistoryResponse)
def get_trade_history(
    symbol: str = "",
    page: int = 1,
    user: UserClaims = Depends(get_current_user),
) -> TradeHistoryResponse:
    """Return paginated trade history for the user."""
    if page < 1:
        page = 1

    offset = (page - 1) * _PAGE_SIZE
    conn = _db_conn()
    try:
        base_where = "WHERE user_id = ?"
        params: list = [user.id]
        if symbol:
            base_where += " AND symbol = ?"
            params.append(symbol.upper())

        total_row = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM user_trade_history {base_where}", params
        ).fetchone()
        total = total_row["cnt"] if total_row else 0

        rows = conn.execute(
            f"""
            SELECT symbol, exchange, side, quantity, price, trade_ts, source
            FROM user_trade_history
            {base_where}
            ORDER BY trade_ts DESC
            LIMIT ? OFFSET ?
            """,
            params + [_PAGE_SIZE, offset],
        ).fetchall()
    finally:
        conn.close()

    trades = [
        TradeItem(
            symbol=r["symbol"],
            exchange=r["exchange"],
            side=r["side"],
            qty=r["quantity"],
            price=r["price"],
            trade_ts=r["trade_ts"],
            source=r["source"],
        )
        for r in rows
    ]
    return TradeHistoryResponse(trades=trades, page=page, total=total)


# ---------------------------------------------------------------------------
# Tax lot ledger (P2.2)
# ---------------------------------------------------------------------------

@router.get("/tax/lots")
def get_tax_lots(
    fy: str = "",
    rebuild: bool = False,
    user: UserClaims = Depends(get_current_user),
):
    """Return FIFO tax lot ledger for the user, optionally filtered to an FY."""
    try:
        from services.tax.lot_ledger import build_lot_ledger, get_lot_ledger
        if rebuild:
            result = build_lot_ledger(user.id, fy=fy or None, persist=True)
        else:
            result = get_lot_ledger(user.id, fy=fy or None)
        return result
    except Exception as exc:
        logger.warning("get_tax_lots(%s) failed: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/tax/summary")
def get_tax_summary_endpoint(
    fy: str = "",
    user: UserClaims = Depends(get_current_user),
):
    """Return high-level tax summary: net LTCG, STCG, headroom, estimated tax."""
    try:
        from services.tax.lot_ledger import get_tax_summary
        return get_tax_summary(user.id, fy=fy or None)
    except Exception as exc:
        logger.warning("get_tax_summary(%s) failed: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/tax/harvest")
def get_harvest_recommendations(
    fy: str = "",
    user: UserClaims = Depends(get_current_user),
):
    """LTCG harvest recommender — ranked open lots for tax-free LTCG maximisation."""
    try:
        from services.tax.harvest import get_harvest_recommendations
        return get_harvest_recommendations(user.id, fy=fy or None)
    except Exception as exc:
        logger.warning("get_harvest(%s) failed: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# XIRR vs. Benchmark (P2.6)
# ---------------------------------------------------------------------------

@router.get("/xirr")
def get_xirr_vs_benchmark(
    fy: str = "",
    user: UserClaims = Depends(get_current_user),
):
    """Money-weighted XIRR vs NIFTY50 benchmark."""
    try:
        from services.portfolio.xirr import get_xirr_vs_benchmark
        return get_xirr_vs_benchmark(user.id, fy=fy or None)
    except Exception as exc:
        logger.warning("get_xirr(%s) failed: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# Background helpers
# ---------------------------------------------------------------------------

def _bg_sync_holdings(user_id: str) -> None:
    from services.broker.zerodha.client import AuthExpiredError
    from services.portfolio.sync import NoActiveBrokerError
    try:
        from services.portfolio.sync import sync_holdings
        sync_holdings(user_id)
    except NoActiveBrokerError:
        # Expected, not a failure: the user has no connected broker (never connected,
        # or connected then expired and not reconnected). Nothing to sync until they
        # (re)connect — log at INFO, no error-spam on every holdings poll.
        logger.info(
            "Holdings sync skipped — no active broker connected; user must connect (user_id=%s)",
            user_id,
        )
    except AuthExpiredError:
        # Expected, not a failure: the per-user Zerodha token has expired. The sync
        # already flipped the account to 'expired' so the UI prompts a reconnect.
        # Log at INFO (no error-spam on every request until the user reconnects).
        logger.info(
            "Holdings sync skipped — Zerodha token expired; user must reconnect (user_id=%s)",
            user_id,
        )
    except Exception as exc:
        logger.warning("Background holdings sync failed user_id=%s: %s", user_id, exc)


def _bg_import_trades(user_id: str, job_id: str, content: bytes, filename: str) -> None:
    """Parse the tradebook and insert rows into user_trade_history."""
    _update_import_job(job_id, status="running")
    try:
        from services.broker.zerodha.console_import import parse_tradebook
        trades, parse_errors = parse_tradebook(content, filename)

        # Look up active broker account (nullable FK)
        account_id = _get_active_account_id(user_id)

        inserted = 0
        insert_errors: list[str] = list(parse_errors)
        conn = _db_conn()
        try:
            for t in trades:
                side = t.transaction_type.lower()  # 'buy' / 'sell'
                trade_id = t.trade_id if t.trade_id else None
                try:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO user_trade_history
                            (user_id, broker_account_id, broker_trade_id, broker_order_id,
                             symbol, exchange, side, quantity, price, trade_ts, source)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'console_import')
                        """,
                        (
                            user_id,
                            account_id,
                            trade_id,
                            t.order_id if t.order_id else None,
                            t.symbol,
                            t.exchange,
                            side,
                            t.quantity,
                            t.price,
                            t.trade_ts.isoformat() if isinstance(t.trade_ts, datetime.datetime) else str(t.trade_ts),
                        ),
                    )
                    if conn.execute("SELECT changes()").fetchone()[0] > 0:
                        inserted += 1
                except Exception as exc:
                    insert_errors.append(f"Insert error for {t.symbol}: {exc}")
            conn.commit()
        finally:
            conn.close()

        _update_import_job(job_id, status="done", rows_imported=inserted, errors=insert_errors)
        logger.info("Import job %s done: %d inserted, %d errors", job_id, inserted, len(insert_errors))

    except Exception as exc:
        logger.error("Import job %s failed: %s", job_id, exc)
        _update_import_job(job_id, status="failed", errors=[str(exc)])


# ---------------------------------------------------------------------------
# Import job DB helpers
# ---------------------------------------------------------------------------

def _create_import_job(user_id: str, job_id: str) -> None:
    conn = _db_conn()
    try:
        conn.execute(
            "INSERT INTO import_jobs (id, user_id, status) VALUES (?, ?, 'pending')",
            (job_id, user_id),
        )
        conn.commit()
    finally:
        conn.close()


def _update_import_job(
    job_id: str,
    *,
    status: str,
    rows_imported: int = 0,
    errors: list[str] | None = None,
) -> None:
    if errors is None:
        errors = []
    now = datetime.datetime.utcnow().isoformat()
    conn = _db_conn()
    try:
        conn.execute(
            """
            UPDATE import_jobs
            SET status=?, rows_imported=?, errors=?, updated_at=?
            WHERE id=?
            """,
            (status, rows_imported, json.dumps(errors[:200]), now, job_id),
        )
        conn.commit()
    finally:
        conn.close()


def _get_active_account_id(user_id: str) -> Optional[int]:
    conn = _db_conn()
    try:
        row = conn.execute(
            "SELECT id FROM user_broker_accounts WHERE user_id=? AND status='active' LIMIT 1",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()
    return row["id"] if row else None
