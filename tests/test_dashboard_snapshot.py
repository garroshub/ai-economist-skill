import json
import numpy as np
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch, Mock

import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import refresh_snapshot as m
import refresh_dashboard as p


class SnapshotTests(unittest.TestCase):
    def test_table_appended_rows_missing_data_and_future_projections(self):
        html="""<table><tr><th>Series ID</th><td>NROU</td></tr><tr><th>Last Updated</th><td>2026-01-01 7:00 AM CST</td></tr></table>
        <table id="data-table-observations"><tr><th>2026-01-01</th><td>4.2</td></tr></table>
        <div id="extra-rows">#2026-04-01|. #2026-07-01|4.3 #2036-01-01|1.0</div>"""
        s,_=m.fred_series(html,"NROU",date(2026,12,21))
        self.assertEqual(list(s.values),[4.2,4.3])
        with self.assertRaises(m.InputError):m.fred_series(html,"UNRATE",date(2026,12,21))
        with self.assertRaises(m.InputError):m.fred_series(html,"NROU",date(2025,12,31))

    def test_freshest_reference_month_cannot_hide_stale_predictor(self):
        s=m.Sources(date(2026,12,21))
        s.series["CANPROINDMISMEI"]=pd.Series([1.0],index=pd.to_datetime(["2024-02-01"]))
        with self.assertRaisesRegex(m.InputError,"2024-02"):m.growth("Canada",s)

    def test_canada_cpi_requires_overlap_and_agreement(self):
        dt=pd.date_range("2016-01-01",periods=121,freq="MS")
        v=pd.Series([2.234]*121,index=dt)
        raw={"seriesDetail":{"STATIC_TOTALCPICHANGE":{"label":"Total CPI"}},
             "observations":[{"d":d.date().isoformat(),"STATIC_TOTALCPICHANGE":{"v":"2.2"}} for d in dt]}
        _,n,err=m.canadian_cpi_series(v,raw)
        self.assertEqual(n,120)
        self.assertAlmostEqual(err,0.034)
        raw["observations"][-1]["STATIC_TOTALCPICHANGE"]["v"]="10"
        with self.assertRaises(m.InputError):m.canadian_cpi_series(v,raw)

    def test_oecd_continuation_requires_definition_dates_and_matched_history(self):
        dates=pd.date_range("2013-06-01",periods=160,freq="MS")
        prices=pd.Series(100+np.sin(np.arange(160)/5)*6+np.arange(160)*.04,index=dates)
        base=pd.DataFrame({"TIME_PERIOD":dates.strftime("%Y-%m"),"OBS_VALUE":prices.values})
        for k,v in {"REF_AREA":"CAN","FREQ":"M","MEASURE":"PRVM","UNIT_MEASURE":"IX","ACTIVITY":"BTE",
                    "ADJUSTMENT":"Y","TRANSFORMATION":"_Z","TIME_HORIZ":"_Z","METHODOLOGY":"N",
                    "UNIT_MULT":"0","BASE_PER":"2015"}.items():base[k]=v
        def run(df,mirror=prices.iloc[:129]):
            return m.canadian_industry(mirror,df.to_csv(index=False).encode(),date(2026,12,21))
        values,proof=run(base.iloc[::-1])
        self.assertEqual((len(values),proof["overlapMonths"]),(160,129))
        for damaged in [base[base.index!=35],base.assign(ACTIVITY="MANUFACTURING"),base.assign(BASE_PER="2020")]:
            with self.assertRaises(m.InputError):run(damaged)
        with self.assertRaises(m.InputError):run(base,prices.iloc[:129]*1.3)

    def test_same_quarter_forecast_is_protected_from_downgrade(self):
        old={"backtest":{},"liveSnapshot":{"canadaGrowth":{"targetQuarter":"2026 Q4","status":"available"}}}
        with patch.object(m,"growth",side_effect=[{"status":"available"},m.InputError("stale")]),patch.object(m,"policy",return_value={}):
            with self.assertRaisesRegex(m.InputError,"refusing to replace"):m.refresh(old,m.Sources(date(2026,12,21)))

    def test_canada_target_dates_are_sorted_and_not_assumed(self):
        s=m.Sources(date(2026,12,21))
        payload={"observations":[{"d":"2026-12-18","V39079":{"v":"2.75"}},{"d":"2026-12-17","V39079":{"v":"2.50"}}]}
        with patch.object(m,"download",return_value=json.dumps(payload).encode()):
            self.assertEqual(m.observed("Canada",s)[:2],(2.75,"2026-12-18"))
        with patch.object(m,"download",return_value=b'{"observations":[]}'):
            with self.assertRaises(m.InputError):m.observed("Canada",s)

    def test_no_live_estimate_is_published_on_global_failure(self):
        with patch.object(m,"growth",side_effect=m.InputError("offline")),patch.object(m,"policy",return_value={}):
            with self.assertRaisesRegex(m.InputError,"Both GDP"):m.refresh({"backtest":{}},m.Sources(date(2026,12,21)))

    def test_repeat_run_and_atomic_replacement(self):
        self.assertTrue(m.same_content({"generatedAt":"a","asOf":"b"},{"generatedAt":"c","asOf":"b"}))
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"snapshot.json";path.write_text("original")
            with self.assertRaises(ValueError):m.atomic_write(path,{"value":float("nan")})
            self.assertEqual(path.read_text(),"original")

    def test_unconfigured_commit_uses_authenticated_public_noreply_only(self):
        outputs=[Mock(stdout=""),Mock(stdout=""),Mock(stdout="test-author\t123456789",returncode=0)]
        with patch.dict(m.os.environ,{},clear=True),patch.object(p.shutil,"which",return_value="gh"),patch.object(p.subprocess,"run",side_effect=outputs):
            self.assertEqual(p.commit_identity(Path.cwd()),["-c","user.name=test-author","-c","user.email=123456789+test-author@users.noreply.github.com"])

    def test_publish_target(self):
        self.assertTrue(p.is_canonical("git@github.com:garroshub/ai-economist-skill.git"))
        self.assertFalse(p.is_canonical("https://github.com/other/ai-economist-skill.git"))
        self.assertFalse(p.is_canonical("https://github.example.com/garroshub/ai-economist-skill"))
