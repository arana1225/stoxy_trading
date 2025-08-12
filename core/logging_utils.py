# stoxy-model-training/stoxy/core/logging_utils.py

import logging
import sys
import os
from logging.handlers import RotatingFileHandler
from typing import Optional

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
        file_h = RotatingFileHandler(log_file, maxBytes=max_bytes, backupCount=backup_count)
        file_h.setFormatter(formatter)
        logger.addHandler(file_h)

    return logger
