# services/learning/leakage_guard.py

import re
import numpy as np
import pandas as pd
import logging
from typing import Any, Iterable, Optional, Sequence, Union

log = logging.getLogger(__name__)

# blocks ANY "<anything>_t+<h>" columns
TARGET_PAT = re.compile(r".*_t\+\d+$")
SUSPICIOUS_NAME_PAT = re.compile(
    r".*(future|forward|next|ahead|target|label|tomorrow).*",
    re.IGNORECASE,
)


def _find_target_like(columns: Iterable[str], horizons: Sequence[int]) -> list:
    """Return columns that look like future targets, e.g., 'close_t+1', '..._t+5'."""
    cols = list(columns)
    offenders = []
    # Strict match for explicit horizons
    horz_suffixes = tuple([f"_t+{h}" for h in horizons])
    for c in cols:
        if c.endswith(horz_suffixes) or TARGET_PAT.match(c):
            offenders.append(c)
    return offenders


def list_target_like_columns(
    columns: Iterable[str],
    horizons: Sequence[int],
    *,
    extra_columns: Optional[Sequence[str]] = None,
) -> list:
    offenders = _find_target_like(columns, horizons)
    if extra_columns:
        column_set = set(columns)
        for column in extra_columns:
            if column in column_set and column not in offenders:
                offenders.append(column)
    return offenders


def strip_target_like_columns(
    df: pd.DataFrame,
    horizons: Sequence[int],
    *,
    extra_columns: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    offenders = list_target_like_columns(
        df.columns, horizons, extra_columns=extra_columns)
    if not offenders:
        return df
    return df.drop(columns=offenders, errors="ignore")


def check_no_future_features(
    obj: Union[pd.DataFrame, Sequence[str]],
    arg2: Union[str, Sequence[int]],
    arg3: Optional[Sequence[int]] = None,
    *,
    raise_on_fail: bool = True,
) -> None:
    """
    Flexible guard to detect target-like future-leaking features.

    Usage A (column-only):
        check_no_future_features(feature_columns, horizons)

    Usage B (dataframe):
        check_no_future_features(df, date_col, horizons)

    If offenders are found:
        - raise_on_fail=True  => raises ValueError
        - raise_on_fail=False => logs a warning and returns
    """
    # Column-only path
    if arg3 is None:
        feature_columns = list(obj)  # obj is a list-like of columns
        horizons = list(arg2)        # arg2 is horizons
        offenders = _find_target_like(feature_columns, horizons)

    # DataFrame path
    else:
        df = obj                      # type: ignore[assignment]
        date_col = arg2               # type: ignore[assignment]
        horizons = list(arg3)
        if not isinstance(df, pd.DataFrame):
            raise TypeError(
                "First argument must be a DataFrame when three args are provided.")
        # We check across all DataFrame columns (or restrict if needed)
        offenders = _find_target_like(df.columns, horizons)

    if offenders:
        msg = f"[LEAKAGE] Future target-like features in X: {offenders}"
        if raise_on_fail:
            raise ValueError(msg)
        else:
            log.warning(msg)


def check_accuracy_sanity(
    acc: Optional[float],
    threshold: float = 0.95,
    *,
    context: str = "",
    raise_on_fail: bool = False,
) -> None:
    """
    Warn (or raise) if an accuracy looks too good to be true.
    """
    if acc is None or (isinstance(acc, float) and np.isnan(acc)):
        return
    if acc >= threshold:
        msg = f"[LEAKAGE WARNING] Accuracy={acc:.3f} looks too good. Possible leakage. {context}"
        if raise_on_fail:
            raise ValueError(msg)
        else:
            log.warning(msg)


def _validate_dates_are_sorted_unique(
    df: pd.DataFrame,
    date_col: str,
    *,
    context: str = "",
) -> list[str]:
    findings: list[str] = []
    if date_col not in df.columns:
        findings.append(f"Missing date column '{date_col}'")
        return findings

    dates = pd.to_datetime(df[date_col], errors="coerce")
    if dates.isna().any():
        findings.append(f"{context} contains NaT values in '{date_col}'")
        return findings

    if not dates.is_monotonic_increasing:
        findings.append(f"{context} dates are not sorted ascending")

    if dates.duplicated().any():
        findings.append(
            f"{context} contains {int(dates.duplicated().sum())} duplicate dates"
        )
    return findings


def _check_feature_frame_health(
    X: pd.DataFrame,
    *,
    target_col: str,
) -> dict[str, list[str]]:
    critical: list[str] = []
    warnings: list[str] = []

    if X.columns.duplicated().any():
        duplicated = X.columns[X.columns.duplicated()].tolist()
        critical.append(f"Duplicate feature columns detected: {duplicated}")

    suspicious_names = [c for c in X.columns if SUSPICIOUS_NAME_PAT.match(c)]
    if suspicious_names:
        critical.append(
            f"Suspicious feature names detected: {sorted(set(suspicious_names))}"
        )

    if target_col in X.columns:
        critical.append(f"Target column '{target_col}' is present in features")

    numeric_X = X.select_dtypes(include=[np.number])
    if numeric_X.shape[1] != X.shape[1]:
        non_numeric = [c for c in X.columns if c not in numeric_X.columns]
        warnings.append(f"Non-numeric feature columns detected: {non_numeric}")

    if not numeric_X.empty:
        arr = numeric_X.to_numpy(dtype=float, copy=False)
        if not np.isfinite(arr).all():
            warnings.append("Feature matrix contains NaN or infinite values")

        constant_cols = [
            c for c in numeric_X.columns
            if numeric_X[c].nunique(dropna=False) <= 1
        ]
        if constant_cols:
            warnings.append(
                f"Constant feature columns detected: {constant_cols[:20]}"
            )

    return {"critical": critical, "warnings": warnings}


def run_training_leakage_audit(
    *,
    df: pd.DataFrame,
    X: pd.DataFrame,
    date_col: str,
    target_col: str,
    horizon: int,
    train_df: Optional[pd.DataFrame] = None,
    val_df: Optional[pd.DataFrame] = None,
    test_df: Optional[pd.DataFrame] = None,
    y_test: Optional[Sequence[Any]] = None,
    y_pred: Optional[Sequence[Any]] = None,
    test_acc: Optional[float] = None,
    correlation_threshold: float = 0.98,
    raise_on_critical: bool = True,
) -> dict[str, Any]:
    """
    Run a strict training-time leakage audit and optionally raise on critical issues.
    """
    from services.learning.leakage_detection import LeakageDetector

    critical_findings: list[str] = []
    warning_findings: list[str] = []
    critical_findings.extend(
        _validate_dates_are_sorted_unique(df, date_col, context="dataset")
    )
    feature_health = _check_feature_frame_health(X, target_col=target_col)
    critical_findings.extend(feature_health["critical"])
    warning_findings.extend(feature_health["warnings"])

    try:
        detector = LeakageDetector(
            df=df,
            date_col=date_col,
            target_col=target_col,
            horizon=horizon,
            logger=log,
        )
        report = detector.detect_all_leakage(
            train_df=train_df,
            val_df=val_df,
            test_df=test_df,
            feature_cols=X.columns.tolist(),
            X_test=X.loc[test_df.index] if test_df is not None else None,
            y_test=pd.Series(y_test) if y_test is not None else None,
            y_pred=np.asarray(y_pred) if y_pred is not None else None,
            test_acc=test_acc,
        )
    except Exception as exc:
        report = {
            "has_leakage": True,
            "critical_findings": [f"Leakage detector failed: {exc}"],
            "warnings": warning_findings.copy(),
            "checks": {},
        }

    if target_col in df.columns:
        numeric_X = X.select_dtypes(include=[np.number])
        y = pd.to_numeric(df[target_col], errors="coerce")
        corr_findings: list[str] = []
        for col in numeric_X.columns:
            try:
                corr = numeric_X[col].corr(y)
            except Exception:
                continue
            if pd.notna(corr) and abs(float(corr)) >= correlation_threshold:
                corr_findings.append(
                    f"Feature '{col}' correlation with '{target_col}' is {float(corr):.4f}"
                )
        if corr_findings:
            report["has_leakage"] = True
            report.setdefault("critical_findings", []).extend(corr_findings)

    if test_acc is not None and float(test_acc) >= 0.99:
        report["has_leakage"] = True
        report.setdefault("critical_findings", []).append(
            f"Test accuracy {float(test_acc):.4f} is unrealistically high for production trading."
        )

    if critical_findings:
        report["has_leakage"] = True
        report.setdefault("critical_findings", []).extend(critical_findings)
    if warning_findings:
        report.setdefault("warnings", []).extend(warning_findings)

    criticals = report.get("critical_findings", [])
    if raise_on_critical and criticals:
        raise ValueError(
            "[LEAKAGE] Training leakage audit failed: " + " | ".join(criticals)
        )

    return report


def check_no_split_overlap(
    dates: Union[np.ndarray, Sequence[pd.Timestamp]],
    n_splits: int,
    embargo_days: int,
) -> None:
    """
    Validate there is no leakage between CV splits (purged CV).
    Re-uses the project’s splitter to ensure consistent rules.
    """
    from services.learning.time_splits import purged_cv_splits  # local import to avoid cycles

    # Normalize to pandas Timestamps
    ts = pd.to_datetime(list(dates))
    if ts.isna().any():
        raise ValueError(
            "Dates contain NaT; split overlap check cannot proceed.")

    # Just iterate to ensure generator yields valid (train, test) indices without errors
    for tr_idx, va_idx in purged_cv_splits(ts.values, n_splits=n_splits, embargo_days=embargo_days):
        if len(tr_idx) == 0 or len(va_idx) == 0:
            raise ValueError("Empty train/val split detected in purged CV.")
        # Basic chronological separation check
        if ts[tr_idx].max() >= ts[va_idx].min():
            raise ValueError(
                "Detected overlap between train and validation dates in purged CV.")

    # If we got here, no exceptions => OK
    log.debug("Purged-CV overlap check passed.")


if __name__ == "__main__":
    # Minimal self-checks you can run:  python -m services.learning.leakage_guard
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    cols = ["open", "ma_5", "close_return", "close_t+1", "feat_x"]
    try:
        check_no_future_features(cols, [1, 5, 21, 63], raise_on_fail=True)
        print("UNEXPECTED: should have raised for target-like columns.")
    except ValueError as e:
        print("OK (columns path):", e)

    # DF path
    df = pd.DataFrame({"Date": pd.date_range("2022-01-01", periods=10),
                       "open": np.arange(10),
                       "close_t+5": np.arange(10)})
    try:
        check_no_future_features(df, "Date", [1, 5], raise_on_fail=True)
        print("UNEXPECTED: should have raised for df path.")
    except ValueError as e:
        print("OK (df path):", e)
