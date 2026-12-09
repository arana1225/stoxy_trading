#!/usr/bin/env python3
"""
EOD Top Picks Cron Job (MVP)

Runs once per day after market close.
Precomputes & caches:
 - Free user picks (top 5)
 - Pro user picks  (top 20)

No API, no DB dependency.
"""

import logging
from datetime import datetime

from services.single_trade.top_picks import get_top_picks

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("cron.top_picks")


def run():
    logger.info("=== EOD Top Picks Job Started ===")

    # FREE users
    free_picks = get_top_picks(
        user_type="free",
        limit=5,
        force_refresh=True,
    )

    # PRO users
    pro_picks = get_top_picks(
        user_type="pro",
        limit=20,
        force_refresh=True,
    )

    logger.info(
        f"EOD Top Picks generated | free={len(free_picks)} | pro={len(pro_picks)}"
    )
    logger.info("=== EOD Top Picks Job Completed ===")


if __name__ == "__main__":
    run()
