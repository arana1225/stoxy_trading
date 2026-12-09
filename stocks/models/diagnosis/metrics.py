from typing import List, Tuple, Optional


def mean(values: List[float]) -> Optional[float]:
    if not values:
        return None
    return sum(values) / len(values)


def rolling_accuracy(
    rows: List[Tuple[float, int]],
    window: int
) -> Optional[float]:
    """
    rows: [(realized_return_pct, direction_correct), ...]
    """
    if len(rows) < window:
        return None
    subset = rows[-window:]
    return mean([r[1] for r in subset])


def rolling_mae(
    rows: List[Tuple[float, int]],
    window: int
) -> Optional[float]:
    """
    Mean Absolute Error (percentage)
    """
    if len(rows) < window:
        return None
    subset = rows[-window:]
    return mean([abs(r[0]) for r in subset])


def rolling_bias(
    rows: List[Tuple[float, int]],
    window: int
) -> Optional[float]:
    """
    Signed bias: positive = optimistic, negative = pessimistic
    """
    if len(rows) < window:
        return None
    subset = rows[-window:]
    return mean([r[0] for r in subset])
