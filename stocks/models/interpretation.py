from core.config import load_stocks_config

def recommendation(predictions, current_price, period_days):
    cfg = load_stocks_config()["interpretation_params"]
    confidence_threshold = cfg["confidence_threshold"]
    buy_threshold = cfg["buy_threshold_percent"]
    sell_threshold = cfg["sell_threshold_percent"]

    direction = predictions["direction"]
    confidence = predictions["confidence_score"]

    if period_days <= 7:
        future_price = predictions["multi_day_close"].get(f"{period_days}d", current_price)
    else:
        horizons = sorted(int(k[:-1]) for k in predictions["multi_day_close"].keys())
        nearest_horizon = min(horizons, key=lambda h: abs(h - period_days))
        future_price = predictions["multi_day_close"][f"{nearest_horizon}d"]

    price_change_percent = (future_price - current_price) / current_price * 100

    if direction == "UP" and confidence >= confidence_threshold and price_change_percent >= buy_threshold:
        return "Buy"
    elif direction == "DOWN" and confidence >= confidence_threshold and price_change_percent <= sell_threshold:
        return "Sell"
    else:
        return "Hold"


def get_actual_recommendation(
    past_price: float,
    future_price: float,
    threshold: float = 0.02
) -> str:
    """
    Generate actual Buy/Hold/Sell recommendation based on realized price movement.

    Args:
        past_price (float): The price at the start (t0).
        future_price (float): The realized price at horizon (t0+h).
        threshold (float): The minimum percent price move (e.g., 0.02 for 2%) to trigger buy/sell.

    Returns:
        str: 'Buy', 'Sell', or 'Hold'
    """
    if past_price is None or future_price is None:
        return None

    price_change = (future_price - past_price) / past_price

    if price_change >= threshold:
        return "Buy"
    elif price_change <= -threshold:
        return "Sell"
    else:
        return "Hold"
