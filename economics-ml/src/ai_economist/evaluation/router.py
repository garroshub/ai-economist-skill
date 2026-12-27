from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GateDecision:
    active_engine: str
    reason: str


def evaluate_routing_gate(
    ex_covid_gain_pct: float,
    lockbox_gain_pct: float,
    dm_p: float,
    min_gain_pct: float = 2.0,
    max_dm_p: float = 0.10,
) -> GateDecision:
    if ex_covid_gain_pct >= min_gain_pct and lockbox_gain_pct > 0.0 and dm_p <= max_dm_p:
        return GateDecision(
            active_engine="ML_ENHANCED",
            reason=f"Ex-COVID +{ex_covid_gain_pct:.2f}%, Lockbox +{lockbox_gain_pct:.2f}%, p={dm_p:.4f}",
        )
    return GateDecision(
        active_engine="TRADITIONAL_STRUCTURAL",
        reason=f"Ex-COVID {ex_covid_gain_pct:+.2f}%, Lockbox {lockbox_gain_pct:+.2f}%, p={dm_p:.4f}",
    )
