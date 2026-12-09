import pandas as pd, numpy as np
from typing import List, Tuple, Iterable
def normalize_naive_dates(s):
    """
    Return a tz-naive pandas Series of timestamps.
    Works if s is tz-aware or naive.
    """
    import pandas as pd
    s = pd.to_datetime(s, errors="coerce")
    try:
        # if tz-aware, drop tz to naive
        if getattr(s.dt, "tz", None) is not None:
            s = s.dt.tz_localize(None)
    except Exception:
        # in some pandas versions tz_convert(None) is used; keep fallback no-op
        try:
            s = s.dt.tz_convert(None)  # may raise if already naive
        except Exception:
            pass
    return s


def month_ends(from_date: str, to_date: str) -> List[pd.Timestamp]:
    return list(pd.date_range(from_date, to_date, freq="ME"))

def purged_cv_splits(dates: np.ndarray, n_splits: int = 5, embargo_days: int = 0):
    idx = np.arange(len(dates))
    folds = np.array_split(idx, n_splits)
    for k in range(n_splits):
        va = folds[k]
        if len(va)==0: continue
        val_start = pd.to_datetime(dates[va[0]])
        if embargo_days>0:
            tr = idx[pd.to_datetime(dates) <= (val_start - pd.Timedelta(days=embargo_days))]
        else:
            tr = idx[pd.to_datetime(dates) < val_start]
        if len(tr)==0: continue
        yield tr, va

def monthly_walkforward_windows(all_dates: pd.Series, from_date: str, to_date: str, short_train_months: int = 36):
    d = pd.to_datetime(all_dates).drop_duplicates().sort_values()
    mends = month_ends(from_date, to_date)
    wins = []
    for i in range(len(mends)-1):
        train_end = mends[i]
        test_end  = mends[i+1]
        test_start = train_end + pd.Timedelta(days=1)
        train_start_short = train_end - pd.DateOffset(months=short_train_months) + pd.Timedelta(days=1)
        wins.append((train_start_short, train_end, test_start, test_end, "sliding_short"))
        wins.append((pd.Timestamp(from_date), train_end, test_start, test_end, "anchored_long"))
    return wins
