import numpy as np
import pandas as pd

from ai_economist.models.forecasting import (
    compute_live_forecasts,
    fit_quantile_predict,
    fit_ridge_predict,
)


def _synthetic_panel(n_quarters: int = 64) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    qs = [str(q) for q in pd.period_range("2010Q1", periods=n_quarters, freq="Q")]
    rows = []
    for country, base_u, base_i in (("US", 4.2, 2.5), ("Canada", 6.2, 2.2)):
        for t, q in enumerate(qs):
            rows.append(
                {
                    "quarter": q,
                    "country": country,
                    "core_inf": base_i + 0.3 * np.sin(t / 6.0) + rng.normal(0, 0.1),
                    "headline_inf": base_i + 0.4 * np.sin(t / 6.0) + rng.normal(0, 0.15),
                    "shelter_inf": base_i + 0.2 + rng.normal(0, 0.1),
                    "ppi_inf": base_i + rng.normal(0, 0.5),
                    "unrate": base_u + 0.5 * np.cos(t / 8.0) + rng.normal(0, 0.1),
                    "icsa_chg": rng.normal(0, 2.0),
                    "gdp_yoy": 2.2 + 0.6 * np.sin(t / 5.0) + rng.normal(0, 0.2),
                    "log_gdp": 900.0 + 0.5 * t + rng.normal(0, 0.2),
                    "y_gap": rng.normal(0, 0.8),
                    "policy_rate": 3.0 + 0.5 * np.sin(t / 7.0) + rng.normal(0, 0.08),
                    "y2": 3.3 + 0.5 * np.sin(t / 7.0) + rng.normal(0, 0.08),
                    "nfci": rng.normal(-0.3, 0.2),
                    "nfci_l1": rng.normal(-0.3, 0.2),
                    "f_tight": 0.2,
                    "baa": 2.0 + rng.normal(0, 0.2),
                    "wti_yoy": rng.normal(0, 8.0),
                    "fx_yoy": rng.normal(0, 3.0),
                    "mp_jk": rng.normal(0, 0.05),
                    "cbi_jk": rng.normal(0, 0.05),
                    "pc1_hf": rng.normal(0, 0.05),
                    "bs_mps_orth": rng.normal(0, 0.05),
                    "mp_spliced_orth": rng.normal(0, 0.05),
                    "fomc_demand_inf": rng.uniform(0, 1),
                    "fomc_supply_inf": rng.uniform(0, 1),
                    "fomc_hawkish": rng.uniform(-1, 1),
                    "fomc_growth_sent": rng.uniform(-1, 1),
                }
            )
    return pd.DataFrame(rows)


def test_ridge_and_quantile_monotonicity():
    rng = np.random.default_rng(11)
    x = rng.normal(0, 1, (80, 3))
    y = 2.0 + 1.5 * x[:, 0] - 0.8 * x[:, 1] + rng.normal(0, 0.5, 80)
    x_te = np.array([[0.5, -0.5, 0.1]])
    p10 = fit_quantile_predict(x, y, x_te, tau=0.10)[0]
    p50 = fit_ridge_predict(x, y, x_te, alpha=1.0)[0]
    p90 = fit_quantile_predict(x, y, x_te, tau=0.90)[0]
    assert np.isfinite(p10) and np.isfinite(p50) and np.isfinite(p90)
    assert p10 < p50 < p90


def test_live_forecast_contract_structure():
    panel = _synthetic_panel()
    fc = compute_live_forecasts(panel)
    for country in ("US", "Canada"):
        c = fc[country]
        assert len(c["history_8q"]) == 8
        assert c["forecast_3m"]["unrate_worst_p90_ml"] > c["forecast_3m"]["unrate_ml"]
        assert c["forecast_1y"]["gdp_yoy_crash_p10_ml"] < c["forecast_1y"]["gdp_yoy_ml"]
