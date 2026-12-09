"""Base class for all Stoxy rule-based strategies."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List


class BaseStrategy(ABC):
    name: str = "base"
    description: str = ""
    rebalance_freq: str = "daily"   # daily | weekly | monthly

    @classmethod
    def metadata(cls) -> Dict[str, Any]:
        return {
            "name": cls.name,
            "description": cls.description,
            "rebalance_freq": cls.rebalance_freq,
            "type": "rule_based",
        }

    @abstractmethod
    def signals(self, symbol_data: Dict[str, Any], **kwargs) -> List[Dict[str, Any]]:
        """
        Generate live signals.

        symbol_data: {symbol: pd.DataFrame of OHLCV + features}

        Returns a list of signal dicts:
        {
          "symbol": str,
          "signal": "BUY" | "SELL" | "HOLD" | "NO_SIGNAL",
          "score": float (0–1),
          "reason": str,
          "strategy": str,
        }
        """
