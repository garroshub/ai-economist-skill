from __future__ import annotations

import numpy as np
import pandas as pd


def one_sided_hp_gap(log_gdp: pd.Series, lam: float = 1600.0, min_obs: int = 16) -> pd.Series:
    # Recursive one-sided HP filter
    vals = log_gdp.values.astype(float)
    n = len(vals)
    gaps = np.full(n, np.nan)
    for t in range(min_obs, n + 1):
        y = vals[:t]
        eye = np.eye(t)
        d_mat = np.zeros((t - 2, t))
        for i in range(t - 2):
            d_mat[i, i] = 1.0
            d_mat[i, i + 1] = -2.0
            d_mat[i, i + 2] = 1.0
        trend = np.linalg.solve(eye + lam * (d_mat.T @ d_mat), y)
        gaps[t - 1] = (y[-1] - trend[-1]) * 100.0
    return pd.Series(gaps, index=log_gdp.index)


def expanding_ridge_orthogonalize(
    raw_shock: pd.Series,
    predictors: pd.DataFrame,
    min_window: int = 20,
    ridge_alpha: float = 0.5,
) -> pd.Series:
    # Expanding-window ridge residual
    y = raw_shock.values.astype(float)
    x_mat = predictors.values.astype(float)
    out = np.zeros_like(y)
    for t in range(len(y)):
        if t < min_window:
            out[t] = y[t]
        else:
            x_train = np.column_stack([np.ones(t), x_mat[:t]])
            reg = ridge_alpha * np.eye(x_train.shape[1])
            reg[0, 0] = 0.0
            beta = np.linalg.solve(x_train.T @ x_train + reg, x_train.T @ y[:t])
            out[t] = y[t] - float(np.concatenate([[1.0], x_mat[t]]) @ beta)
    return pd.Series(out, index=raw_shock.index)


def compute_predetermined_stress_weights(nfci: pd.Series, gamma: float = 1.5) -> pd.DataFrame:
    # Lagged NFCI logistic regime weights
    nfci_l1 = nfci.shift(1)
    z = (nfci_l1 - nfci_l1.mean()) / (nfci_l1.std() + 1e-8)
    f_tight = 1.0 / (1.0 + np.exp(-gamma * z))
    return pd.DataFrame({"F_tight": f_tight, "F_normal": 1.0 - f_tight}, index=nfci.index)
