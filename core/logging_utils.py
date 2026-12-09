# stoxy-model-training/stoxy/core/logging_utils.py

import logging
import re
import sys
import os
from logging.handlers import RotatingFileHandler
from typing import Optional


class YFinanceWarningFilter(logging.Filter):
    """Filter out noisy nonfatal yfinance diagnostics."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if any(
            token in message
            for token in [
                "possibly delisted",
                "no timezone found",
                "no price data found",
                # Delisted/microcap NSE symbols (e.g. the news poller rotating
                # NSE 500) 404 on Yahoo. Our code already handles this gracefully;
                # only yfinance's own logger emits these, and they are non-actionable.
                "HTTP Error 404",
            ]
        ):
            return False
        return True


def install_yfinance_log_filter() -> None:
    """Attach YFinanceWarningFilter to the 'yfinance' logger (idempotent).

    Exposed separately from setup_logging() so batch entrypoints that configure
    logging via logging.basicConfig (the news cron / daily ingestion pipeline) and
    never call setup_logging() still suppress yfinance's non-actionable noise.
    """
    yf_logger = logging.getLogger("yfinance")
    if not getattr(yf_logger, "_stoxy_yfinance_filter_added", False):
        yf_logger.addFilter(YFinanceWarningFilter())
        yf_logger._stoxy_yfinance_filter_added = True  # type: ignore[attr-defined]


# Patterns that look like Kite/Supabase/Anthropic secrets in log messages.
# Each tuple is (label_pattern, value_group_regex) — the value group is replaced with [REDACTED].
_REDACT_PATTERNS = [
    # access_token=abc123  /  "access_token": "abc123"
    re.compile(r'(access_token["\s:=]+)[^\s"&,}{>]+', re.IGNORECASE),
    # api_secret=abc123
    re.compile(r'(api_secret["\s:=]+)[^\s"&,}{>]+', re.IGNORECASE),
    # api_key=abc123  (avoid redacting JSON keys that happen to contain "api_key")
    re.compile(r'(api_key["\s:=]+)[^\s"&,}{>]+', re.IGNORECASE),
    # Bearer eyJ... (JWT / bearer tokens)
    re.compile(r'(Bearer\s+)[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+'),
    # ANTHROPIC_API_KEY=sk-ant-...
    re.compile(r'(ANTHROPIC_API_KEY["\s:=]+)[^\s"&,}{>]+', re.IGNORECASE),
    # Kite access tokens are 32-char alphanumeric — only redact when clearly labelled
    re.compile(r'(kite_token["\s:=]+)[^\s"&,}{>]+', re.IGNORECASE),
]


def _redact_message(message: str) -> str:
    for pattern in _REDACT_PATTERNS:
        message = pattern.sub(r'\1[REDACTED]', message)
    return message


class StoxyTokenRedactionFilter(logging.Filter):
    """Scrub known secret patterns from log records before they are emitted."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = _redact_message(str(record.msg))
            record.args = tuple(
                _redact_message(str(a)) if isinstance(a, str) else a
                for a in (record.args or ())
            )
        except Exception:  # never break logging
            pass
        return True


def setup_logging(
    name: str,
    level: int = logging.INFO,
    log_file: Optional[str] = None,
    max_bytes: int = 10 * 1024 * 1024,
    backup_count: int = 5
) -> logging.Logger:
    """
    Create and return a logger that writes to stdout and (optionally) to a rotating file.

    Args:
      name:        Logger name (e.g. 'stocks.pipeline' or 'fno.fetch').
      level:       Logging level (default INFO).
      log_file:    Path to a file to log into; if None, no file logging.
      max_bytes:   Max size in bytes before rotating the log file.
      backup_count Number of old log files to keep.

    Usage:
      cfg = load_stocks_config()
      log_path = os.path.join(cfg['output_dir'], 'logs', 'pipeline.log')
      logger = setup_logging('stocks.pipeline', log_file=log_path)
    """
    logger = logging.getLogger(name)
    logger.setLevel(level)

    install_yfinance_log_filter()

    # Attach token-redaction filter to root logger once (idempotent guard)
    root = logging.getLogger()
    if not getattr(root, "_stoxy_redaction_filter_added", False):
        root.addFilter(StoxyTokenRedactionFilter())
        root._stoxy_redaction_filter_added = True  # type: ignore[attr-defined]

    # Remove any existing handlers to avoid duplicates.
    for handler in list(logger.handlers):
        logger.removeHandler(handler)

    fmt = "[%(asctime)s] %(levelname)s %(name)s: %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"
    formatter = logging.Formatter(fmt, datefmt=datefmt)

    # Console handler (stdout)
    console_h = logging.StreamHandler(sys.stdout)
    console_h.setFormatter(formatter)
    logger.addHandler(console_h)

    # File handler (rotating), if requested
    if log_file:
        os.makedirs(os.path.dirname(log_file), exist_ok=True)
        file_h = RotatingFileHandler(
            log_file, maxBytes=max_bytes, backupCount=backup_count)
        file_h.setFormatter(formatter)
        logger.addHandler(file_h)

    return logger
