"""
Daily News Cron Entry Point — P1.8.7
--------------------------------------
Run at 21:30 IST via system cron or APScheduler:

  0 16 * * * cd /path/to/repo && venv311/bin/python -m scripts.cron_daily_news

Logs to: stocks/outputs/logs/news_poll_YYYY-MM-DD.json
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("stoxy.cron_daily_news")


def main() -> int:
    from services.news_pipeline.daily_poller import run_daily_poll

    logger.info("Starting daily news poll")
    summary = run_daily_poll()

    # Write summary log
    log_dir = Path("stocks/outputs/logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log_file = log_dir / f"news_poll_{date_str}.json"
    with open(log_file, "w") as f:
        json.dump({"date": date_str, **summary}, f, indent=2)

    logger.info("Daily news poll complete — summary: %s", summary)
    logger.info("Log written to: %s", log_file)
    return 0


if __name__ == "__main__":
    sys.exit(main())
