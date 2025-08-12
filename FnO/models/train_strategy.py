# stoxy/fno/models/train_strategy.py

from core.logging_utils import setup_logging
from core.config import load_fno_config

logger = setup_logging("fno.train_strategy")

class StrategySelectorError(Exception):
    """Custom exception for strategy selection failures."""
    pass

def pick_strategy(direction_prob: float, vol_regime: str) -> str:
    """
    Select an option strategy based on direction probability and volatility regime.

    Uses thresholds from configuration:
      - direction_high: e.g. 0.6
      - direction_low:  e.g. 0.4
      - vol_threshold:  e.g. 'high' vs. 'low' string matching

    Returns one of:
      - "Long Call"
      - "Short Straddle"
      - "Iron Condor"

    Raises StrategySelectorError for invalid inputs.
    """
    cfg = load_fno_config()
    # Load thresholds (with defaults if not provided)
    dir_high = cfg.get("strategy_thresholds", {}).get("direction_high", 0.6)
    dir_low = cfg.get("strategy_thresholds", {}).get("direction_low", 0.4)
    valid_vol_regimes = cfg.get("strategy_thresholds", {}).get("vol_regimes", ["low", "high"])

    try:
        # Input validation
        if direction_prob is None or not (0.0 <= direction_prob <= 1.0):
            raise StrategySelectorError(f"Invalid direction_prob {direction_prob}; must be between 0 and 1.")

        if vol_regime not in valid_vol_regimes:
            raise StrategySelectorError(f"Invalid vol_regime '{vol_regime}'; expected one of {valid_vol_regimes}.")

        # Decision logic
        if direction_prob > dir_high and vol_regime == "low":
            strat = "Long Call"
        elif direction_prob < dir_low and vol_regime == "high":
            strat = "Short Straddle"
        else:
            strat = "Iron Condor"

        logger.info(
            f"Selected strategy: {strat} "
            f"(direction_prob={direction_prob:.2f}, vol_regime={vol_regime}, "
            f"thresholds: dir_low={dir_low}, dir_high={dir_high})"
        )
        return strat

    except StrategySelectorError as e:
        logger.error(f"Strategy selection error for (dir={direction_prob}, vol={vol_regime}): {e}")
        raise
    except Exception as e:
        # Catch any unexpected exception
        logger.error(f"Unexpected error in pick_strategy: {e}")
        raise StrategySelectorError(f"Strategy selection failed: {e}")
