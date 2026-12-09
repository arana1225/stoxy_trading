"""
Stoxy Rule-Based Strategy Library
-----------------------------------
Deterministic, backtested strategies for Indian NSE equities.
Each strategy exposes:
  - metadata()  → dict with name, description, universe, rebalance_freq
  - signals(df_ohlcv, **kwargs) → list[dict] with symbol/signal/score/reason
"""
from services.strategies.nifty_momentum import NiftyMomentumStrategy
from services.strategies.mean_reversion import MidcapMeanReversionStrategy
from services.strategies.pre_earnings_drift import PreEarningsDriftStrategy
from services.strategies.sector_rotation import SectorRotationStrategy
from services.strategies.quality_low_vol import QualityLowVolStrategy

STRATEGY_REGISTRY = {
    "nifty_momentum": NiftyMomentumStrategy,
    "mean_reversion": MidcapMeanReversionStrategy,
    "pre_earnings_drift": PreEarningsDriftStrategy,
    "sector_rotation": SectorRotationStrategy,
    "quality_low_vol": QualityLowVolStrategy,
}

__all__ = [
    "NiftyMomentumStrategy",
    "MidcapMeanReversionStrategy",
    "PreEarningsDriftStrategy",
    "SectorRotationStrategy",
    "QualityLowVolStrategy",
    "STRATEGY_REGISTRY",
]
