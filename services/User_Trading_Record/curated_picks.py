import os
import math
import datetime as dt
from typing import List
from services.db import models, db_session

FREE_PICKS_LIMIT = int(os.getenv("STOXY_FREE_PICKS_LIMIT", "5"))

def _week_key(date: dt.date) -> int:
    # ISO year + week → stable rotation across years
    iso_year, iso_week, _ = date.isocalendar()
    return (iso_year * 100) + iso_week

def get_curated_picks(user_is_paid: bool, today: dt.date | None = None, limit_override: int | None = None) -> List[models.UserTrade]:
    """
    - Paid users: all high-confidence OPEN picks.
    - Free users: rotating window of FREE_PICKS_LIMIT among ordered picks.
    """
    limit = limit_override or FREE_PICKS_LIMIT
    if limit <= 0:
        limit = 5

    q = (
        db_session.query(models.UserTrade)
        .filter(models.UserTrade.origin == "PICK")
        .filter((models.UserTrade.status == None) | (models.UserTrade.status == "OPEN"))  # noqa: E711
        .order_by(models.UserTrade.confidence.desc(), models.UserTrade.id.desc())
    )
    picks = q.all()
    if user_is_paid:
        return picks

    if not picks:
        return []

    # Partition list into contiguous blocks of `limit`, rotate block by iso week
    blocks = math.ceil(len(picks) / limit)
    wk = _week_key(today or dt.date.today())
    block_idx = wk % blocks if blocks > 0 else 0
    start = block_idx * limit
    end = start + limit
    return picks[start:end]
