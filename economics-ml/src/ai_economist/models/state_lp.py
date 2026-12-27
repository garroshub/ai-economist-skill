from __future__ import annotations

from typing import Dict, List
import numpy as np
import pandas as pd


def newey_west_cov(x_mat: np.ndarray, resid: np.ndarray, maxlags: int) -> np.ndarray:
    n, k = x_mat.shape
    u = resid.reshape(-1, 1)
    score_cov = (x_mat * u).T @ (x_mat * u)
    for lag in range(1, maxlags + 1):
        w = 1.0 - lag / (maxlags + 1.0)
        gamma = (x_mat[lag:] * u[lag:]).T @ (x_mat[:-lag] * u[:-lag])
        score_cov += w * (gamma + gamma.T)
    xtx_inv = np.linalg.pinv(x_mat.T @ x_mat)
    return (n / max(n - k, 1)) * (xtx_inv @ score_cov @ xtx_inv)


def estimate_state_dependent_cum_lp(
    df: pd.DataFrame,
    y_col: str,
    shock_col: str,
    controls: List[str],
    horizons: List[int],
    ex_covid: bool = True,
) -> Dict:
    irf_n, se_n, irf_t, se_t = [], [], [], []
    for h in horizons:
        sub = df.copy()
        sub["y_cum"] = sub.groupby("country")[y_col].shift(-h) - sub.groupby("country")[y_col].shift(1)
        if ex_covid and "covid_window" in sub.columns:
            sub = sub[~sub["covid_window"]]
        sub = sub[["y_cum", shock_col, "F_normal", "F_tight"] + controls].dropna()
        z = sub[shock_col].values
        z = (z - z.mean()) / (z.std() + 1e-8)
        fn, ft = sub["F_normal"].values, sub["F_tight"].values
        y = sub["y_cum"].values
        x_mat = np.column_stack([np.ones(len(sub)), fn * z, ft * z, ft, sub[controls].values])
        beta = np.linalg.lstsq(x_mat, y, rcond=None)[0]
        cov = newey_west_cov(x_mat, y - x_mat @ beta, maxlags=h + 1)
        irf_n.append(round(float(beta[1]), 4))
        se_n.append(round(float(np.sqrt(max(cov[1, 1], 0.0))), 4))
        irf_t.append(round(float(beta[2]), 4))
        se_t.append(round(float(np.sqrt(max(cov[2, 2], 0.0))), 4))
    return {
        "horizons": horizons,
        "normal_nfci": {"irf": irf_n, "se": se_n},
        "tight_nfci": {"irf": irf_t, "se": se_t},
    }
