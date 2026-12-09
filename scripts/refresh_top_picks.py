#!/usr/bin/env python3
"""
Refresh Top Picks Cache (MVP)

Runs once daily (EOD).
Precomputes Top Picks for:
- free users (top 5)
- pro users (top 20)

This script is SAFE to run via cron.
"""

import logging
from datetime import datetime

from services.single_trade.top_picks import get_top_picks
from services.single_trade.top_picks_cache import save_cache
from core.config import load_stocks_config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("refresh_top_picks")


def main():
    logger.info("🔁 Refreshing Top Picks cache (MVP)")

    cfg = load_stocks_config()

    payload = {
        "as_of": datetime.utcnow().isoformat(),
        "free": get_top_picks(user_type="free", force_refresh=True),
        "pro": get_top_picks(user_type="pro", force_refresh=True),
    }

    save_cache(payload)

    logger.info(
        f"✅ Top Picks cache refreshed | free={len(payload['free'])}, pro={len(payload['pro'])}"
    )


if __name__ == "__main__":
    main()
