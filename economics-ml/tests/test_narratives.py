import pandas as pd
from ai_economist.data.narratives import aggregate_quarterly_narratives, score_statement


def test_demand_supply_scoring():
    dem = "Inflation remains elevated amid strong consumer demand and wage pressures. The Committee decided to raise the target range."
    sup = "Inflation reflects supply chain bottlenecks and higher energy prices. The Committee maintained an accommodative stance."
    ds = score_statement(dem)
    ss = score_statement(sup)
    assert ds["fomc_demand_inf"] > ds["fomc_supply_inf"]
    assert ss["fomc_supply_inf"] > ss["fomc_demand_inf"]
    assert ds["fomc_hawkish"] > ss["fomc_hawkish"]


def test_quarterly_aggregation():
    df = pd.DataFrame({
        "q": ["2022Q1", "2022Q2"],
        "Text": ["Strong consumer demand.", "Supply chain bottlenecks and energy prices."],
    })
    agg = aggregate_quarterly_narratives(df, start_q="2022Q1", end_q="2022Q3")
    assert len(agg) == 3
    assert agg.loc[pd.Period("2022Q1", freq="Q"), "fomc_demand_inf"] > 0
