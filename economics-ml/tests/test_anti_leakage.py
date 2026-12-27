import numpy as np
import pandas as pd
from ai_economist.data.panel_builder import (
    compute_predetermined_stress_weights,
    expanding_ridge_orthogonalize,
    one_sided_hp_gap,
)


def test_one_sided_hp_gap_is_causal():
    rng = np.random.default_rng(42)
    idx = pd.period_range("2000Q1", periods=60, freq="Q")
    s1 = pd.Series(np.cumsum(0.005 + rng.normal(0, 0.01, 60)), index=idx)
    s2 = s1.copy()
    s2.iloc[40:] += 0.25
    g1 = one_sided_hp_gap(s1, min_obs=16)
    g2 = one_sided_hp_gap(s2, min_obs=16)
    np.testing.assert_allclose(g1.iloc[16:40].values, g2.iloc[16:40].values, atol=1e-12)


def test_expanding_orthogonalize_is_causal():
    rng = np.random.default_rng(7)
    idx = pd.period_range("2002Q1", periods=50, freq="Q")
    raw1 = pd.Series(rng.normal(0, 1, 50), index=idx)
    pred1 = pd.DataFrame({"x1": rng.normal(0, 1, 50), "x2": rng.normal(0, 1, 50)}, index=idx)
    raw2, pred2 = raw1.copy(), pred1.copy()
    raw2.iloc[35:] += 5.0
    pred2.iloc[35:, 0] -= 3.0
    o1 = expanding_ridge_orthogonalize(raw1, pred1, min_window=20)
    o2 = expanding_ridge_orthogonalize(raw2, pred2, min_window=20)
    np.testing.assert_allclose(o1.iloc[:35].values, o2.iloc[:35].values, atol=1e-12)


def test_stress_weights_lagged_and_normalized():
    idx = pd.period_range("2010Q1", periods=20, freq="Q")
    nfci = pd.Series(np.linspace(-0.5, 1.5, 20), index=idx)
    w = compute_predetermined_stress_weights(nfci)
    assert pd.isna(w["F_tight"].iloc[0])
    np.testing.assert_allclose((w["F_tight"] + w["F_normal"]).iloc[1:].values, 1.0, atol=1e-12)
