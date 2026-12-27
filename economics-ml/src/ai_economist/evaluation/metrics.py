from __future__ import annotations

import numpy as np
from scipy import stats


def rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


def pinball_loss(y_true: np.ndarray, y_pred: np.ndarray, tau: float) -> float:
    err = y_true - y_pred
    return float(np.mean(np.maximum(tau * err, (tau - 1.0) * err)))


def diebold_mariano_one_sided(loss_base: np.ndarray, loss_enh: np.ndarray, h: int = 1) -> tuple[float, float]:
    d = np.asarray(loss_base, dtype=float) - np.asarray(loss_enh, dtype=float)
    n = len(d)
    if n < 5:
        return 0.0, 1.0
    d_bar = float(np.mean(d))
    d_c = d - d_bar
    maxlag = max(h - 1, 0)
    var = float(np.dot(d_c, d_c) / n)
    for lag in range(1, maxlag + 1):
        w = 1.0 - lag / (maxlag + 1.0)
        var += 2.0 * w * float(np.dot(d_c[lag:], d_c[:-lag]) / n)
    se = np.sqrt(max(var / n, 1e-12))
    dm_stat = d_bar / se
    return float(dm_stat), float(1.0 - stats.t.cdf(dm_stat, df=n - 1))
