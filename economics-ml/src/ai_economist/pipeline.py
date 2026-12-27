from __future__ import annotations

import argparse
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import pandas as pd

from ai_economist.config import PanelConfig
from ai_economist.data.fetchers import build_live_macro_panel
from ai_economist.evaluation.router import evaluate_routing_gate
from ai_economist.models.forecasting import compute_live_forecasts, run_expanding_backtest
from ai_economist.models.state_lp import estimate_state_dependent_cum_lp


def build_dashboard_contract(cfg: PanelConfig | None = None) -> Dict:
    cfg = cfg or PanelConfig()
    panel, meta = build_live_macro_panel(start_quarter=cfg.start_quarter)
    forecasts = compute_live_forecasts(panel)

    # Expanding-window OOS backtest across core macro targets
    bt_specs = [
        (
            "m1_inf_3m",
            "Core Inflation (3M)",
            "core_inf",
            1,
            [
                "core_inf", "core_inf_chg", "headline_inf",
                "shelter_inf", "ppi_inf", "unrate", "y_gap", "wti_yoy",
                "fx_yoy", "fomc_demand_inf", "fomc_supply_inf", "is_us",
            ],
            ["core_inf", "core_inf_l1", "y_gap", "is_us"],
            None,
        ),
        (
            "m1_inf_1y",
            "Core Inflation (1Y)",
            "core_inf",
            4,
            [
                "core_inf", "core_inf_chg", "headline_inf",
                "shelter_inf", "ppi_inf", "unrate", "y_gap", "wti_yoy",
                "fx_yoy", "fomc_demand_inf", "fomc_supply_inf", "is_us",
            ],
            ["core_inf", "core_inf_l1", "y_gap", "is_us"],
            None,
        ),
        (
            "m2_unemp_3m",
            "Unemployment Rate (3M)",
            "unrate",
            1,
            [
                "unrate", "unrate_l1", "unrate_chg", "icsa_chg", "gdp_yoy",
                "y_gap", "nfci", "baa", "policy_rate", "nfci_x_unrate", "is_us",
            ],
            ["unrate", "unrate_l1", "gdp_yoy", "is_us"],
            None,
        ),
        (
            "m2_unemp_p90_3m",
            "Worst-Case Job Loss Risk (3M 90th Pct)",
            "unrate",
            1,
            [
                "unrate", "unrate_l1", "unrate_chg", "icsa_chg", "gdp_yoy",
                "y_gap", "nfci", "baa", "policy_rate", "nfci_x_unrate", "is_us",
            ],
            ["unrate", "unrate_l1", "gdp_yoy", "is_us"],
            0.90,
        ),
        (
            "m3_gdp_3m",
            "Real GDP Growth (3M)",
            "gdp_yoy",
            1,
            [
                "gdp_yoy", "gdp_yoy_l1", "y_gap", "y_gap_l1", "unrate",
                "unrate_chg", "icsa_chg", "policy_rate", "spread_2y_pol",
                "nfci", "baa", "nfci_x_gap", "is_us",
            ],
            ["gdp_yoy", "gdp_yoy_l1", "policy_rate", "is_us"],
            None,
        ),
        (
            "m3_gdp_p10_1y",
            "Recession Downside Floor (1Y 10th Pct)",
            "gdp_yoy",
            4,
            [
                "gdp_yoy", "gdp_yoy_l1", "y_gap", "y_gap_l1", "unrate",
                "unrate_chg", "icsa_chg", "policy_rate", "spread_2y_pol",
                "nfci", "baa", "nfci_x_gap", "is_us",
            ],
            ["gdp_yoy", "gdp_yoy_l1", "policy_rate", "is_us"],
            0.10,
        ),
        (
            "m3_rate_3m",
            "Policy Rate (3M)",
            "policy_rate",
            1,
            [
                "policy_rate", "policy_rate_l1", "core_inf", "y_gap", "y2",
                "nfci", "fomc_hawkish", "is_us",
            ],
            ["policy_rate", "policy_rate_l1", "core_inf", "y_gap", "y2", "is_us"],
            None,
        ),
    ]

    backtests: Dict[str, Dict] = {}
    routing: List[Dict] = []
    for key, label, col, h, ml_c, tr_c, q in bt_specs:
        res = run_expanding_backtest(
            panel=panel,
            target_col=col,
            horizon=h,
            ml_cols=ml_c,
            trad_cols=tr_c,
            covid_quarters=cfg.covid_quarters,
            lockbox_start=cfg.lockbox_start,
            min_train_quarters=cfg.min_train_quarters,
            quantile=q,
        )
        decision = evaluate_routing_gate(
            ex_covid_gain_pct=res["ex_covid"]["gain_pct"],
            lockbox_gain_pct=res["lockbox"]["gain_pct"],
            dm_p=res["ex_covid"]["dm_p"],
        )
        backtests[key] = {
            "label": label,
            "horizon_quarters": h,
            "metric": "pinball" if q is not None else "rmse",
            "active_engine": decision.active_engine,
            "gate_reason": decision.reason,
            **res,
        }
        routing.append(
            {
                "key": key,
                "label": label,
                "horizon_quarters": h,
                "active_engine": decision.active_engine,
                "ex_covid_gain_pct": res["ex_covid"]["gain_pct"],
                "lockbox_gain_pct": res["lockbox"]["gain_pct"],
                "dm_p": res["ex_covid"]["dm_p"],
            }
        )

    # State-dependent 2Y rate-hike IRF (US)
    us_df = panel[panel["country"] == "US"].sort_values("quarter").reset_index(drop=True)
    lp_df = panel.sort_values(["country", "quarter"]).reset_index(drop=True)
    lp_df["log_gdp_100"] = lp_df["log_gdp"] * 100.0
    lp_df["d_gdp_l1"] = lp_df.groupby("country")["log_gdp_100"].diff(1).shift(1)
    lp_df["d_gdp_l2"] = lp_df.groupby("country")["log_gdp_100"].diff(1).shift(2)
    lp_df["y_gap_l1"] = lp_df.groupby("country")["y_gap"].shift(1)
    lp_df["core_inf_l1"] = lp_df.groupby("country")["core_inf"].shift(1)
    lp_df["policy_rate_l1"] = lp_df.groupby("country")["policy_rate"].shift(1)
    lp_df["covid_window"] = lp_df["quarter"].isin(cfg.covid_quarters)
    irf_gdp = estimate_state_dependent_cum_lp(
        df=lp_df,
        y_col="y_gap",
        shock_col="mp_spliced_orth",
        controls=["d_gdp_l1", "d_gdp_l2", "y_gap_l1", "core_inf_l1", "policy_rate_l1"],
        horizons=list(range(1, 9)),
        ex_covid=True,
    )

    # Normalize to a +100 bp (+1.0 pp) tightening impulse for terminal display
    nfci_now = float(us_df["nfci"].iloc[-1])
    contract = {
        "schema_version": "2.6.0",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "horizons": {
            "short_term": "3 Months",
            "long_term": "1 Year",
            "policy_impact": "2 Years (Q1-Q8)",
        },
        "meta": {
            "start_quarter": meta["start_quarter"],
            "latest_quarter": meta["latest_quarter"],
            "n_quarters": meta["n_quarters"],
            "fomc_statement_count": meta["fomc_statement_count"],
            "feeds_passed": meta["feeds_passed"],
            "feeds_failed": meta["feeds_failed"],
            "nfci_latest": round(nfci_now, 3),
            "financial_regime": "STRESSED" if nfci_now > 0.0 else "CALM",
        },
        "forecasts": forecasts,
        "irf_2y_gdp": {
            "horizons": [f"Q{h}" for h in irf_gdp["horizons"]],
            "stressed": irf_gdp["tight_nfci"]["irf"],
            "stressed_se": irf_gdp["tight_nfci"]["se"],
            "calm": irf_gdp["normal_nfci"]["irf"],
            "calm_se": irf_gdp["normal_nfci"]["se"],
        },
        "backtests": backtests,
        "routing": routing,
    }
    return contract


def write_contract_atomic(contract: Dict, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(out_path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(contract, fh, indent=2)
            fh.write("\n")
        os.replace(tmp_name, out_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the live US+Canada macroeconomic pipeline and emit dashboard_contract.json."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("dashboard/data/dashboard_contract.json"),
        help="Output path for the dashboard JSON contract.",
    )
    args = parser.parse_args()
    contract = build_dashboard_contract()
    write_contract_atomic(contract, args.out)
    print(
        f"Wrote {args.out} | latest={contract['meta']['latest_quarter']} "
        f"| feeds={contract['meta']['feeds_passed']} | regime={contract['meta']['financial_regime']}"
    )


if __name__ == "__main__":
    main()
