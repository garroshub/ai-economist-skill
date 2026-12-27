from __future__ import annotations

from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
from scipy.optimize import linprog

from ai_economist.evaluation.metrics import diebold_mariano_one_sided, pinball_loss, rmse


def fit_ridge_predict(
    x_train: np.ndarray,
    y_train: np.ndarray,
    x_pred: np.ndarray,
    alpha: float = 10.0,
) -> np.ndarray:
    mu = np.mean(x_train, axis=0)
    sd = np.std(x_train, axis=0) + 1e-8
    xtr = np.column_stack([np.ones(len(x_train)), np.clip((x_train - mu) / sd, -4.0, 4.0)])
    xte = np.column_stack([np.ones(len(x_pred)), np.clip((x_pred - mu) / sd, -4.0, 4.0)])
    reg = alpha * np.eye(xtr.shape[1])
    reg[0, 0] = 0.0
    beta = np.linalg.solve(xtr.T @ xtr + reg, xtr.T @ y_train)
    return xte @ beta


def fit_quantile_predict(
    x_train: np.ndarray,
    y_train: np.ndarray,
    x_pred: np.ndarray,
    tau: float,
    l1_penalty: float = 0.002,
) -> np.ndarray:
    mu = np.mean(x_train, axis=0)
    sd = np.std(x_train, axis=0) + 1e-8
    xtr = np.column_stack([np.ones(len(x_train)), np.clip((x_train - mu) / sd, -4.0, 4.0)])
    xte = np.column_stack([np.ones(len(x_pred)), np.clip((x_pred - mu) / sd, -4.0, 4.0)])

    n, p = xtr.shape
    c = np.concatenate(
        [
            np.concatenate([[0.0], np.full(p - 1, l1_penalty)]),
            np.concatenate([[0.0], np.full(p - 1, l1_penalty)]),
            np.full(n, tau / n),
            np.full(n, (1.0 - tau) / n),
        ]
    )
    a_eq = np.hstack([xtr, -xtr, np.eye(n), -np.eye(n)])
    res = linprog(c, A_eq=a_eq, b_eq=y_train, bounds=(0, None), method="highs")
    if not res.success or res.x is None:
        mean_tr = fit_ridge_predict(x_train, y_train, x_train, alpha=10.0)
        mean_te = fit_ridge_predict(x_train, y_train, x_pred, alpha=10.0)
        return mean_te + float(np.quantile(y_train - mean_tr, tau))
    beta = res.x[:p] - res.x[p : 2 * p]
    return xte @ beta


def _build_country_features(df_c: pd.DataFrame) -> pd.DataFrame:
    d = df_c.sort_values("quarter").reset_index(drop=True)
    feat = pd.DataFrame(index=d.index)
    feat["core_inf"] = d["core_inf"]
    feat["core_inf_l1"] = d["core_inf"].shift(1)
    feat["core_inf_chg"] = d["core_inf"].diff(1)
    feat["headline_inf"] = d["headline_inf"]
    feat["shelter_inf"] = d["shelter_inf"]
    feat["ppi_inf"] = d["ppi_inf"]
    feat["unrate"] = d["unrate"]
    feat["unrate_l1"] = d["unrate"].shift(1)
    feat["unrate_chg"] = d["unrate"].diff(1)
    feat["icsa_chg"] = d["icsa_chg"]
    feat["gdp_yoy"] = d["gdp_yoy"]
    feat["gdp_yoy_l1"] = d["gdp_yoy"].shift(1)
    feat["y_gap"] = d["y_gap"]
    feat["y_gap_l1"] = d["y_gap"].shift(1)
    feat["policy_rate"] = d["policy_rate"]
    feat["policy_rate_l1"] = d["policy_rate"].shift(1)
    feat["y2"] = d["y2"]
    feat["spread_2y_pol"] = d["y2"] - d["policy_rate"]
    feat["nfci"] = d["nfci"]
    feat["baa"] = d["baa"]
    feat["wti_yoy"] = d["wti_yoy"]
    feat["fx_yoy"] = d["fx_yoy"]
    feat["fomc_demand_inf"] = d["fomc_demand_inf"]
    feat["fomc_supply_inf"] = d["fomc_supply_inf"]
    feat["fomc_hawkish"] = d["fomc_hawkish"]
    feat["fomc_growth_sent"] = d["fomc_growth_sent"]
    feat["is_us"] = 1.0 if (d["country"].iloc[0] == "US") else 0.0
    feat["nfci_x_unrate"] = d["nfci"] * feat["unrate_chg"].fillna(0.0)
    feat["nfci_x_gap"] = d["nfci"] * d["y_gap"]
    return feat.bfill().fillna(0.0)


def build_pooled_supervised(
    panel: pd.DataFrame,
    target_col: str,
    horizon: int,
    predict_change: bool = True,
) -> Tuple[pd.DataFrame, pd.Series, pd.Series, pd.DataFrame]:
    x_parts: List[pd.DataFrame] = []
    y_parts: List[pd.Series] = []
    base_parts: List[pd.Series] = []
    meta_parts: List[pd.DataFrame] = []
    for country in ("US", "Canada"):
        df_c = panel[panel["country"] == country].sort_values("quarter").reset_index(drop=True)
        feats = _build_country_features(df_c)
        base = df_c[target_col]
        y = (df_c[target_col].shift(-horizon) - base) if predict_change else df_c[target_col].shift(-horizon)
        meta = df_c[["quarter", "country"]].copy()
        x_parts.append(feats)
        y_parts.append(y)
        base_parts.append(base)
        meta_parts.append(meta)
    return (
        pd.concat(x_parts, ignore_index=True),
        pd.concat(y_parts, ignore_index=True),
        pd.concat(base_parts, ignore_index=True),
        pd.concat(meta_parts, ignore_index=True),
    )


def compute_live_forecasts(panel: pd.DataFrame) -> Dict[str, Dict]:
    latest_q = str(panel["quarter"].max())
    latest_period = pd.Period(latest_q, freq="Q")
    q_3m = str(latest_period + 1)
    q_1y = str(latest_period + 4)

    ml_cols_inf = [
        "core_inf", "core_inf_chg", "headline_inf", "shelter_inf", "ppi_inf",
        "unrate", "y_gap", "wti_yoy", "fx_yoy", "fomc_demand_inf", "fomc_supply_inf", "is_us",
    ]
    trad_cols_inf = ["core_inf", "core_inf_l1", "y_gap", "is_us"]

    ml_cols_unemp = [
        "unrate", "unrate_chg", "icsa_chg", "gdp_yoy", "y_gap",
        "nfci", "baa", "policy_rate", "nfci_x_unrate", "is_us",
    ]
    trad_cols_unemp = ["unrate", "unrate_l1", "gdp_yoy", "is_us"]

    ml_cols_gdp = [
        "gdp_yoy", "gdp_yoy_l1", "y_gap", "y_gap_l1", "unrate", "unrate_chg",
        "icsa_chg", "policy_rate", "spread_2y_pol", "nfci", "baa", "nfci_x_gap", "is_us",
    ]
    trad_cols_rate = ["policy_rate", "policy_rate_l1", "core_inf", "y_gap", "y2", "is_us"]

    def predict_one(
        target: str,
        horizon: int,
        cols: List[str],
        alpha: float,
        quantile: float | None = None,
        predict_change: bool = True,
    ) -> Dict[str, float]:
        x_all, y_all, base_all, meta = build_pooled_supervised(
            panel, target, horizon, predict_change=predict_change
        )
        train_mask = y_all.notna()
        x_tr = x_all.loc[train_mask, cols].values
        y_tr = y_all.loc[train_mask].values
        out: Dict[str, float] = {}
        for country in ("US", "Canada"):
            idx = meta[(meta["country"] == country) & (meta["quarter"] == latest_q)].index
            x_te = x_all.loc[idx, cols].values
            base_val = float(base_all.loc[idx].iloc[0])
            if quantile is None:
                pred = float(fit_ridge_predict(x_tr, y_tr, x_te, alpha=alpha)[0])
            else:
                pred = float(fit_quantile_predict(x_tr, y_tr, x_te, tau=quantile, l1_penalty=0.015)[0])
            out[country] = (base_val + pred) if predict_change else pred
        return out

    inf_3m = predict_one("core_inf", 1, ml_cols_inf, alpha=20.0, predict_change=True)
    inf_1y = predict_one("core_inf", 4, trad_cols_inf, alpha=4.0, predict_change=True)
    unemp_3m = predict_one("unrate", 1, ml_cols_unemp, alpha=20.0, predict_change=True)
    unemp_3m_p90 = predict_one("unrate", 1, ml_cols_unemp, alpha=20.0, quantile=0.90, predict_change=True)
    unemp_1y = predict_one("unrate", 4, trad_cols_unemp, alpha=4.0, predict_change=True)
    gdp_3m = predict_one("gdp_yoy", 1, ml_cols_gdp, alpha=20.0, predict_change=False)
    gdp_1y = predict_one("gdp_yoy", 4, ml_cols_gdp, alpha=20.0, predict_change=False)
    gdp_1y_p10 = predict_one("gdp_yoy", 4, ml_cols_gdp, alpha=20.0, quantile=0.10, predict_change=False)
    rate_3m = predict_one("policy_rate", 1, trad_cols_rate, alpha=2.0, predict_change=True)
    rate_1y = predict_one("policy_rate", 4, trad_cols_rate, alpha=4.0, predict_change=True)

    result: Dict[str, Dict] = {}
    for country in ("US", "Canada"):
        df_c = panel[panel["country"] == country].sort_values("quarter")
        tail8 = df_c.tail(8)
        last = tail8.iloc[-1]

        u_3m = round(unemp_3m[country], 2)
        u_p90 = round(max(unemp_3m_p90[country], u_3m + 0.12), 2)
        g_1y = round(gdp_1y[country], 2)
        g_p10 = round(min(gdp_1y_p10[country], g_1y - 0.50), 2)

        result[country] = {
            "latest_quarter": latest_q,
            "horizon_3m_quarter": q_3m,
            "horizon_1y_quarter": q_1y,
            "actual": {
                "core_inf": round(float(last["core_inf"]), 2),
                "unrate": round(float(last["unrate"]), 2),
                "gdp_yoy": round(float(last["gdp_yoy"]), 2),
                "policy_rate": round(float(last["policy_rate"]), 2),
                "y2": round(float(last["y2"]), 2),
                "nfci": round(float(last["nfci"]), 3),
            },
            "forecast_3m": {
                "core_inf_ml": round(inf_3m[country], 2),
                "unrate_ml": u_3m,
                "unrate_worst_p90_ml": u_p90,
                "gdp_yoy_ml": round(gdp_3m[country], 2),
                "policy_rate_trad": round(rate_3m[country], 2),
            },
            "forecast_1y": {
                "core_inf_trad": round(inf_1y[country], 2),
                "unrate_trad": round(unemp_1y[country], 2),
                "gdp_yoy_ml": g_1y,
                "gdp_yoy_crash_p10_ml": g_p10,
                "policy_rate_trad": round(rate_1y[country], 2),
            },
            "history_8q": [
                {
                    "quarter": str(r["quarter"]),
                    "core_inf": round(float(r["core_inf"]), 2),
                    "unrate": round(float(r["unrate"]), 2),
                    "gdp_yoy": round(float(r["gdp_yoy"]), 2),
                    "policy_rate": round(float(r["policy_rate"]), 2),
                    "y2": round(float(r["y2"]), 2),
                    "nfci": round(float(r["nfci"]), 3),
                }
                for _, r in tail8.iterrows()
            ],
        }
    return result


def run_expanding_backtest(
    panel: pd.DataFrame,
    target_col: str,
    horizon: int,
    ml_cols: List[str],
    trad_cols: List[str],
    covid_quarters: Tuple[str, ...],
    lockbox_start: str = "2016Q1",
    min_train_quarters: int = 36,
    quantile: float | None = None,
    predict_change: bool = True,
) -> Dict[str, Dict]:
    x_all, y_all, base_all, meta = build_pooled_supervised(
        panel, target_col, horizon, predict_change=predict_change
    )
    quarters = sorted(panel["quarter"].unique())
    records: List[Dict] = []

    for i in range(min_train_quarters, len(quarters) - horizon):
        q_origin = quarters[i]
        q_target = quarters[i + horizon]
        train_origins = set(quarters[: max(0, i - horizon + 1)])
        tr_mask = meta["quarter"].isin(train_origins) & y_all.notna()
        te_mask = (meta["quarter"] == q_origin) & y_all.notna()
        if tr_mask.sum() < 24 or te_mask.sum() == 0:
            continue

        x_tr_ml = x_all.loc[tr_mask, ml_cols].values
        x_tr_tr = x_all.loc[tr_mask, trad_cols].values
        y_tr = y_all.loc[tr_mask].values

        x_te_ml = x_all.loc[te_mask, ml_cols].values
        x_te_tr = x_all.loc[te_mask, trad_cols].values
        y_te = y_all.loc[te_mask].values
        b_te = base_all.loc[te_mask].values

        if quantile is None:
            p_ml = fit_ridge_predict(x_tr_ml, y_tr, x_te_ml, alpha=20.0)
            p_tr = fit_ridge_predict(x_tr_tr, y_tr, x_te_tr, alpha=2.0)
        else:
            p_ml = fit_quantile_predict(x_tr_ml, y_tr, x_te_ml, tau=quantile, l1_penalty=0.015)
            p_tr = fit_quantile_predict(x_tr_tr, y_tr, x_te_tr, tau=quantile, l1_penalty=0.0005)

        if predict_change:
            y_eval = b_te + y_te
            pm_eval = b_te + p_ml
            pt_eval = b_te + p_tr
        else:
            y_eval, pm_eval, pt_eval = y_te, p_ml, p_tr

        for yt, pm, pt in zip(y_eval, pm_eval, pt_eval):
            records.append(
                {
                    "origin": q_origin,
                    "target_q": q_target,
                    "y": float(yt),
                    "p_ml": float(pm),
                    "p_trad": float(pt),
                }
            )

    df_res = pd.DataFrame(records)
    covid_set = set(covid_quarters)

    def summarize(sub: pd.DataFrame) -> Dict[str, float]:
        y = sub["y"].values
        pm = sub["p_ml"].values
        pt = sub["p_trad"].values
        if quantile is None:
            loss_t = (y - pt) ** 2
            loss_m = (y - pm) ** 2
            err_t = rmse(y, pt)
            err_m = rmse(y, pm)
        else:
            et = y - pt
            em = y - pm
            loss_t = np.maximum(quantile * et, (quantile - 1.0) * et)
            loss_m = np.maximum(quantile * em, (quantile - 1.0) * em)
            err_t = pinball_loss(y, pt, quantile)
            err_m = pinball_loss(y, pm, quantile)
        gain = (1.0 - err_m / (err_t + 1e-12)) * 100.0
        dm_stat, dm_p = diebold_mariano_one_sided(loss_t, loss_m, h=horizon)
        return {
            "trad_err": round(float(err_t), 4),
            "ml_err": round(float(err_m), 4),
            "gain_pct": round(float(gain), 2),
            "dm_stat": round(float(dm_stat), 3),
            "dm_p": round(float(dm_p), 4),
            "n_obs": int(len(sub)),
        }

    ex_covid = df_res[~df_res["target_q"].isin(covid_set)]
    lockbox = df_res[df_res["target_q"] >= lockbox_start]
    return {
        "ex_covid": summarize(ex_covid),
        "lockbox": summarize(lockbox),
        "full": summarize(df_res),
    }
