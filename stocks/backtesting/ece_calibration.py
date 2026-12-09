"""
ECE & Brier utilities for binary classification calibration (direction UP=1 / DOWN=0).
"""

from __future__ import annotations
import numpy as np
from typing import Dict, Optional


def brier_score(probs: np.ndarray, labels: np.ndarray) -> float:
    """
    Brier score = mean squared error between predicted probability and actual label (0/1).
    Lower is better.
    """
    p = np.asarray(probs, dtype=float)
    y = np.asarray(labels, dtype=float)
    if p.shape != y.shape or p.size == 0:
        return float("nan")
    return float(np.mean((p - y) ** 2))


def expected_calibration_error(
    probs: np.ndarray,
    labels: np.ndarray,
    n_bins: int = 10,
    strategy: str = "uniform",
) -> float:
    """
    ECE with uniform binning (default).
    ECE = sum_k (|bin_k|/N) * |acc(bin_k) - conf(bin_k)|
    """
    p = np.asarray(probs, dtype=float)
    y = np.asarray(labels, dtype=float)
    if p.shape != y.shape or p.size == 0:
        return float("nan")

    if strategy != "uniform":
        # Keep it simple for now; uniform is robust and fast.
        strategy = "uniform"

    # Clip to [0,1] just in case
    p = np.clip(p, 0.0, 1.0)
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    idx = np.digitize(p, bins) - 1
    idx[idx == n_bins] = n_bins - 1  # right-edge safety

    ece = 0.0
    N = float(p.size)
    for b in range(n_bins):
        m = idx == b
        if not np.any(m):
            continue
        conf = float(np.mean(p[m]))
        acc = float(np.mean(y[m]))
        w = float(np.mean(m))
        ece += w * abs(acc - conf)
    return float(ece)


def calibration_report(
    probs: np.ndarray,
    labels: np.ndarray,
    n_bins: int = 10,
) -> Dict[str, float]:
    """
    Convenience wrapper returning both Brier and ECE.
    """
    return {
        "brier": brier_score(probs, labels),
        "ece": expected_calibration_error(probs, labels, n_bins=n_bins),
    }
