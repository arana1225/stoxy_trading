import numpy as np
from typing import Dict, Optional, Tuple

def compute_label_stats(y: np.ndarray) -> Dict[str, float]:
    n = len(y)
    if n == 0:
        return {
            "n_test": 0,
            "n": 0,
            "up_ratio": 0.0,
            "down_ratio": 0.0,
            "majority_acc": 0.0,
            "n_up": 0,
            "n_down": 0,
            "one_class": True,
        }
    up_ratio = float(np.mean(y))
    n_up = int(np.sum(y == 1))
    n_down = int(np.sum(y == 0))
    return {
        "n_test": int(n),
        "n": int(n),
        "up_ratio": up_ratio,
        "down_ratio": 1.0 - up_ratio,
        "majority_acc": max(up_ratio, 1.0 - up_ratio),
        "n_up": n_up,
        "n_down": n_down,
        "one_class": n_up == 0 or n_down == 0,
    }

def baselines(y: np.ndarray) -> Dict[str, float]:
    n = len(y)
    if n == 0:
        return {"baseline_up_acc": 0.0, "baseline_down_acc": 0.0, "baseline_prevdir_acc": 0.0}
    up_ratio = float(np.mean(y))
    always_up_acc = up_ratio
    always_down_acc = 1.0 - up_ratio
    if n > 1:
        prev = y[:-1]
        curr = y[1:]
        prevdir_acc = float(np.mean(prev == curr))
    else:
        prevdir_acc = 0.0
    return {
        "baseline_up_acc": always_up_acc,
        "baseline_down_acc": always_down_acc,
        "baseline_prevdir_acc": prevdir_acc,
    }

def confusion(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, int]:
    tp = int(np.sum((y_true == 1) & (y_pred == 1)))
    tn = int(np.sum((y_true == 0) & (y_pred == 0)))
    fp = int(np.sum((y_true == 0) & (y_pred == 1)))
    fn = int(np.sum((y_true == 1) & (y_pred == 0)))
    return {"tp": tp, "tn": tn, "fp": fp, "fn": fn}

def _safe_ratio(numerator: float, denominator: float) -> Optional[float]:
    if denominator == 0:
        return None
    return float(numerator / denominator)

def _round_optional(value: Optional[float], digits: int = 4) -> Optional[float]:
    if value is None:
        return None
    if not np.isfinite(value):
        return None
    return round(float(value), digits)

def classification_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, Optional[float]]:
    labels = np.asarray(y_true)
    predictions = np.asarray(y_pred)
    if len(labels) == 0:
        return {
            "accuracy": None,
            "balanced_accuracy": None,
            "mcc": None,
            "precision_up": None,
            "recall_up": None,
            "precision_down": None,
            "recall_down": None,
        }

    counts = confusion(labels, predictions)
    tp = counts["tp"]
    tn = counts["tn"]
    fp = counts["fp"]
    fn = counts["fn"]

    accuracy = float(np.mean(labels == predictions))
    recall_up = _safe_ratio(tp, tp + fn)
    recall_down = _safe_ratio(tn, tn + fp)
    recalls = [value for value in (recall_up, recall_down) if value is not None]
    balanced_accuracy = float(np.mean(recalls)) if recalls else None
    precision_up = _safe_ratio(tp, tp + fp)
    precision_down = _safe_ratio(tn, tn + fn)

    mcc_denominator = np.sqrt(
        float((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
    )
    mcc = None if mcc_denominator == 0 else float(((tp * tn) - (fp * fn)) / mcc_denominator)

    return {
        "accuracy": _round_optional(accuracy),
        "balanced_accuracy": _round_optional(balanced_accuracy),
        "mcc": _round_optional(mcc),
        "precision_up": _round_optional(precision_up),
        "recall_up": _round_optional(recall_up),
        "precision_down": _round_optional(precision_down),
        "recall_down": _round_optional(recall_down),
    }

def split_label_diagnostics(
    train: np.ndarray,
    validation: np.ndarray,
    test: np.ndarray,
    *,
    max_eval_majority_baseline: float = 0.80,
) -> Dict[str, object]:
    train_stats = compute_label_stats(np.asarray(train))
    validation_stats = compute_label_stats(np.asarray(validation))
    test_stats = compute_label_stats(np.asarray(test))
    eval_majority = max(
        float(validation_stats["majority_acc"]),
        float(test_stats["majority_acc"]),
    )
    eval_split_healthy = eval_majority <= max_eval_majority_baseline
    issue = None if eval_split_healthy else "eval_majority_baseline_extreme"

    return {
        "train": train_stats,
        "validation": validation_stats,
        "test": test_stats,
        "eval_majority_baseline_acc": round(eval_majority, 4),
        "max_eval_majority_baseline": round(float(max_eval_majority_baseline), 4),
        "eval_split_healthy": bool(eval_split_healthy),
        "eval_split_issue": issue,
    }

def shuffle_check(y_true: np.ndarray, y_pred_probs: np.ndarray, seed: int = 123) -> float:
    """Sanity: shuffle labels and see if accuracy ~ 0.5. Returns accuracy on shuffled labels."""
    if len(y_true) == 0:
        return 0.0
    rng = np.random.default_rng(seed)
    y_shuf = y_true.copy()
    rng.shuffle(y_shuf)
    yhat = (y_pred_probs >= 0.5).astype(int)
    return float(np.mean(yhat == y_shuf))
