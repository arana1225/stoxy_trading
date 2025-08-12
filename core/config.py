#!/usr/bin/env python3
# File: core/config.py

import os
import yaml

# Determine the project root (one level up from this file’s directory)
BASE_DIR = os.path.dirname(os.path.dirname(__file__))

# MLflow settings: where to store runs, and under which experiment name
MLFLOW_TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI", "file:./mlruns")
MLFLOW_EXPERIMENT   = os.getenv("MLFLOW_EXPERIMENT", "stoxy_models")


def load_yaml_config(path: str) -> dict:
    """
    Load a YAML file into a Python dict.
    - If `path` is relative, interpret it under BASE_DIR.
    - Raise FileNotFoundError if the file doesn’t exist.
    """
    # Resolve relative paths under the project root
    if not os.path.isabs(path):
        path = os.path.join(BASE_DIR, path)
    if not os.path.exists(path):
        raise FileNotFoundError(f"Config file not found: {path}")
    with open(path, "r") as f:
        return yaml.safe_load(f)


def _load_module_config(env_var: str, default_subpath: str) -> dict:
    """
    Helper to read one module’s config file.
    - env_var: name of an ENV override (e.g. 'STOCKS_CONFIG_PATH')
    - default_subpath: path under BASE_DIR if no override
    """
    config_path = os.getenv(env_var, default_subpath)
    return load_yaml_config(config_path)


def load_stocks_config() -> dict:
    """
    Load `stocks/config/stocks_config.yaml` (or override via STOCKS_CONFIG_PATH).
    """
    default_path = os.path.join("stocks", "config", "stocks_config.yaml")
    return _load_module_config("STOCKS_CONFIG_PATH", default_path)


def load_fno_config() -> dict:
    """
    Load `fno/config/fno_config.yaml` (or override via FNO_CONFIG_PATH).
    """
    default_path = os.path.join("fno", "config", "fno_config.yaml")
    return _load_module_config("FNO_CONFIG_PATH", default_path)


def load_intraday_config() -> dict:
    """
    Load `intraday/config/intraday_config.yaml` (or override via INTRADAY_CONFIG_PATH).
    """
    default_path = os.path.join("intraday", "config", "intraday_config.yaml")
    return _load_module_config("INTRADAY_CONFIG_PATH", default_path)
