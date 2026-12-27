import numpy as np
import pandas as pd
from ai_economist.models.state_lp import estimate_state_dependent_cum_lp


def test_state_lp_tight_amplification():
    rng = np.random.default_rng(99)
    n = 120
    z = rng.normal(0, 1, n)
    f_tight = rng.uniform(0.05, 0.95, n)
    f_normal = 1.0 - f_tight
    y = np.zeros(n)
    for t in range(1, n):
        y[t] = y[t - 1] + (-0.2 * f_normal[t - 1] - 0.8 * f_tight[t - 1]) * z[t - 1] + rng.normal(0, 0.05)
    df = pd.DataFrame({
        "country": "US", "log_gdp": y, "shock": z,
        "F_normal": f_normal, "F_tight": f_tight,
        "ctrl": rng.normal(0, 1, n), "covid_window": False,
    })
    res = estimate_state_dependent_cum_lp(df, "log_gdp", "shock", ["ctrl"], horizons=[1, 2])
    assert res["tight_nfci"]["irf"][0] < res["normal_nfci"]["irf"][0] < 0.0
    assert res["tight_nfci"]["se"][0] > 0.0
