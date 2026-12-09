def position_size(balance: float, risk_per_trade: float, stop_pct: float) -> float:
    """
    Basic fixed fractional sizing.
    balance: account equity
    risk_per_trade: fraction (e.g., 0.01 for 1%)
    stop_pct: e.g. 0.03 means 3% stop distance
    """
    risk_amt = balance * risk_per_trade
    if stop_pct <= 0:
        return 0.0
    return max(risk_amt / stop_pct, 0.0)