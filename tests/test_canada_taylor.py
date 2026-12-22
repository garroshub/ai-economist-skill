import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import canada_taylor as m


class CanadianTaylorTests(unittest.TestCase):
    def test_bank_series_identity_and_rate_domain(self):
        data = {"seriesDetail": {k:{"label":v} for k,v in m.BOS_CODES.items()},
                "observations":[{"d":"2026-07-01", "CAPACITYSOME":{"v":"42"}, "CAPACITYSIGNIF":{"v":"3"}}]}
        out=m.valet_series(data,m.BOS_CODES,(0,100))
        self.assertEqual(out.iloc[0],45)
        data["observations"][0]["CAPACITYSOME"]["v"]="99"
        with self.assertRaises(m.CapacityInputError):m.valet_series(data,m.BOS_CODES,(0,100))

    def test_capacity_quarter_not_exposed_before_publication(self):
        dates=pd.date_range("2020-01-01", "2026-07-01", freq="QS")
        s=pd.Series(np.r_[np.full(len(dates)-1, 40), 45], index=dates)
        delta_before,before=m.survey_at(s,pd.Timestamp("2026-10-18"))
        delta,after=m.survey_at(s,pd.Timestamp("2026-10-19"))
        self.assertEqual((delta_before,before["referenceQuarter"]),(0,"2026Q2"))
        self.assertEqual((delta,after["referenceQuarter"],after["published"]),(5,"2026Q3","2026-10-19"))

    def test_proxy_adjustment_uses_same_columns_and_rejects_missing_signal(self):
        x=np.arange(50,dtype=float)
        train=pd.DataFrame({"base":2.0,"actual":2.0 + x/10,"activity_gap":x,
                            "inflation_pressure":x%8,"external_pressure":x%11,"survey_pressure":x/2})
        point=train.iloc[-1].copy()
        rate,count=m.estimate(train,point,"survey_pressure")
        self.assertEqual(count,50)
        self.assertGreater(rate,6)
        point["survey_pressure"]=np.nan
        with self.assertRaises(m.CapacityInputError):m.estimate(train,point,"survey_pressure")

    def test_partial_live_target_month_is_not_a_training_outcome(self):
        target=pd.Series([2.5,2.75],index=pd.to_datetime(["2026-11-30","2026-12-18"]))
        data=type("Inputs",(),{"overnight":target})()
        with patch.object(m,"features_at",return_value=({"base":3.0},{})):
            actual = m.calibration_frame(data,"2026-12-21",0.75)
        self.assertEqual(list(actual.index),[pd.Timestamp("2026-11-30")])
        self.assertEqual(actual["actual"].iloc[0],2.5)

    def test_historical_gdp_filter_cannot_see_unreleased_quarter(self):
        dates=pd.date_range("2025-10-01", "2026-10-01", freq="QS")
        levels=pd.Series(np.arange(len(dates),dtype=float),index=dates)
        actual=m._quarterly_available(levels,pd.Timestamp("2026-12-21"),62)
        self.assertEqual(actual.index[-1],pd.Timestamp("2026-07-01"))


if __name__=="__main__":
    unittest.main()
