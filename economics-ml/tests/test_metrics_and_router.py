import numpy as np
from ai_economist.evaluation.metrics import diebold_mariano_one_sided, pinball_loss
from ai_economist.evaluation.router import evaluate_routing_gate


def test_pinball_asymmetry():
    y = np.array([2.0, 2.0])
    assert pinball_loss(y, np.array([1.0, 1.0]), tau=0.90) > pinball_loss(y, np.array([3.0, 3.0]), tau=0.90)


def test_dm_one_sided():
    rng = np.random.default_rng(123)
    base = rng.uniform(1.0, 2.0, 60)
    stat, p_val = diebold_mariano_one_sided(base, base - 0.4, h=1)
    assert stat > 2.0 and p_val < 0.01


def test_routing_gate():
    assert evaluate_routing_gate(9.74, 10.29, 0.0035).active_engine == "ML_ENHANCED"
    assert evaluate_routing_gate(-5.06, -4.95, 0.9710).active_engine == "TRADITIONAL_STRUCTURAL"
    assert evaluate_routing_gate(5.0, 2.0, 0.35).active_engine == "TRADITIONAL_STRUCTURAL"
