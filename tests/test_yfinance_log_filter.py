"""yfinance log-noise suppression.

Two guarantees:
  1. YFinanceWarningFilter drops HTTP 404 lines — delisted/microcap NSE symbols
     that don't exist on Yahoo (e.g. the daily news poller rotating NSE 500). These
     are caught by our code and non-actionable; only yfinance's own logger emits them.
  2. The filter is installable independently of setup_logging(), so batch jobs that
     use logging.basicConfig (the news cron / ingestion pipeline) still get it.
"""
from __future__ import annotations

import logging

from core.logging_utils import YFinanceWarningFilter, install_yfinance_log_filter


def _record(msg: str) -> logging.LogRecord:
    return logging.LogRecord("yfinance", logging.ERROR, __file__, 1, msg, None, None)


def test_filter_drops_http_404():
    f = YFinanceWarningFilter()
    msg = (
        'HTTP Error 404: {"quoteSummary":{"result":null,"error":'
        '{"code":"Not Found","description":"Quote not found for symbol: ASHISHPO.NS"}}}'
    )
    assert f.filter(_record(msg)) is False


def test_filter_keeps_unrelated_yfinance_messages():
    f = YFinanceWarningFilter()
    assert f.filter(_record("Downloaded 250 rows for RELIANCE.NS")) is True


def test_install_is_idempotent_and_adds_filter():
    yf_logger = logging.getLogger("yfinance")
    saved_filters = list(yf_logger.filters)
    saved_flag = getattr(yf_logger, "_stoxy_yfinance_filter_added", None)
    try:
        # Clean slate for the assertion.
        yf_logger.filters = [
            fl for fl in yf_logger.filters if not isinstance(fl, YFinanceWarningFilter)
        ]
        if hasattr(yf_logger, "_stoxy_yfinance_filter_added"):
            delattr(yf_logger, "_stoxy_yfinance_filter_added")

        install_yfinance_log_filter()
        install_yfinance_log_filter()  # second call must not duplicate

        installed = [
            fl for fl in yf_logger.filters if isinstance(fl, YFinanceWarningFilter)
        ]
        assert len(installed) == 1
    finally:
        # Restore prior state so this test never pollutes the yfinance logger.
        yf_logger.filters = saved_filters
        if saved_flag is not None:
            yf_logger._stoxy_yfinance_filter_added = saved_flag
        elif hasattr(yf_logger, "_stoxy_yfinance_filter_added"):
            delattr(yf_logger, "_stoxy_yfinance_filter_added")
