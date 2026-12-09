#!/usr/bin/env python3
"""
Registry utilities for model training and evaluation.

- Central place for reading/writing model registry and best_models.json
- Avoids duplication across XGB, LSTM, Transformer training scripts
"""

import os
import json
import datetime as dt
import logging

logger = logging.getLogger(__name__)


REGISTRY_FILE = "model_registry.json"
BEST_MODELS_FILE = "best_models.json"


def _load_best_models():
    """Load best_models.json if available, else return None."""
    if os.path.exists(BEST_MODELS_FILE):
        try:
            with open(BEST_MODELS_FILE) as f:
                best = json.load(f)
            logger.info(f"Loaded {BEST_MODELS_FILE} with {len(best)} entries")
            return best
        except Exception as e:
            logger.error(f"Failed to read {BEST_MODELS_FILE}: {e}")
            return None
    logger.warning(f"{BEST_MODELS_FILE} not found — defaulting to all symbols")
    return None


def update_registry(model_type: str, reason: str = "init/batch"):
    """
    Bump version and update metadata in model_registry.json for a given model_type.
    """
    try:
        if os.path.exists(REGISTRY_FILE):
            with open(REGISTRY_FILE) as f:
                reg = json.load(f)
        else:
            reg = {}

        reg[model_type] = {
            "version": reg.get(model_type, {}).get("version", 0) + 1,
            "last_retrain": dt.datetime.now().isoformat(),
            "reason": reason,
        }

        with open(REGISTRY_FILE, "w") as f:
            json.dump(reg, f, indent=2)

        logger.info(f"✅ Updated registry for {model_type} → version {reg[model_type]['version']}")
    except Exception as e:
        logger.error(f"Failed to update {REGISTRY_FILE} for {model_type}: {e}")
