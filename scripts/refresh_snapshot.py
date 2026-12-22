"""Build the public dashboard from the installable skill and date-stamped public series."""
import argparse
import concurrent.futures
import io
import json
import math
import os
import re
import sys
import tempfile
import urllib.request
import urllib.parse
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytz
from bs4 import BeautifulSoup
from statsmodels.tsa.filters.hp_filter import hpfilter

import canada_taylor

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "economics-ml"))
from src.engine.gdp_nowcast_engine import GDPCastNowEngine
from src.engine.policy_rate_engine import PolicyRateEngine
from src.core.modeling_core import PolicyOracle

SNAPSHOT = ROOT / "dashboard" / "public" / "snapshot.json"
SERIES = ("INDPRO PAYEMS RSAFS UNRATE PCEC96 GDPC1 CANPROINDMISMEI "
          "LRHUTTTTCAM156S NGDPRSAXDCCAQ PCEPILFE DFF TCU NROU NFCI "
          "ICSA FEDTARMDLR IRSTCI01USM156N CPALTT01CAM659N "
          "DEXCAUS DCOILWTICO").split()
OECD_IP_URL = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_INDSERV,4.3/"
               "CAN.M.PRVM.IX.BTE.Y._Z._Z.N?lastNObservations=160&format=csvfile")
MONTHLY = 100
CANADA_IP_AGE = 130  # Reference dates are month starts; Sep production was released Nov 30.
QUARTERLY = 200
NEUTRAL_URL = "https://www.bankofcanada.ca/2026/05/staff-analytical-paper-2026-21/"


class InputError(ValueError):
    pass


def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "AI-Economist-Skill/1.0 (+https://github.com/garroshub/ai-economist-skill)"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return response.read()


def fred_series(body, sid, cutoff):
    page = BeautifulSoup(body, "html.parser")
    table = page.select_one("#data-table-observations")
    if table is None:
        raise InputError(f"{sid}: missing data table")
    meta = {h.get_text(strip=True): h.find_next_sibling("td").get_text(" ", strip=True)
            for h in page.select("table:first-of-type th") if h.find_next_sibling("td")}
    if meta.get("Series ID") != sid:
        raise InputError(f"{sid}: unexpected series ID")
    published = meta["Last Updated"].split(" ")[0]
    if date.fromisoformat(published) > cutoff:
        raise InputError(f"{sid}: the available vintage postdates this run")
    raw = [(tr.th.get_text(strip=True), tr.td.get_text(strip=True))
           for tr in table.select("tr") if tr.th and tr.td]
    extra = page.select_one("#extra-rows")
    if extra is not None:
        raw += re.findall(r"#(\d{4}-\d\d-\d\d)\s*\|\s*([^\s#]+)", extra.get_text())
    rows = {}
    for stamp, value in raw:
        if stamp > cutoff.isoformat() or not re.fullmatch(r"\d{4}-\d\d-\d\d", stamp) or value in ("", "."):
            continue
        number = float(value.replace(",", ""))
        if not math.isfinite(number):
            raise InputError(f"{sid}: non-finite observation")
        if stamp in rows and rows[stamp] != number:
            raise InputError(f"{sid}: conflicting observations")
        rows[stamp] = number
    if not rows:
        raise InputError(f"{sid}: no observations by the cutoff")
    result = pd.Series(rows, dtype=float).sort_index()
    result.index = pd.to_datetime(result.index)
    return result, published


def local_fred_key():
    value = os.environ.get("FRED_API_KEY")
    env_file = Path(os.getenv("AI_ECONOMIST_FRED_ENV") or ROOT / "economics-ml" / ".env")
    if not value and env_file.is_file():
        with env_file.open(encoding="utf-8-sig") as f:
            for line in f:
                k, sep, v = line.strip().partition("=")
                if sep and k.strip() == "FRED_API_KEY":
                    value = v.strip().strip(chr(34) + chr(39))
                    break
    return value if value and re.fullmatch(r"[a-zA-Z0-9]{32}",value) else None


def keyed_fred(sid, cutoff, key):
    params = {"series_id":sid, "api_key":key, "observation_end":cutoff.isoformat(),
              "realtime_start":cutoff.isoformat(),"realtime_end":cutoff.isoformat(),
              "sort_order":"desc","limit":10000 if sid in ("DEXCAUS","DCOILWTICO") else 2200,"file_type":"json"}
    url = "https://api.stlouisfed.org/fred/series/observations?" + urllib.parse.urlencode(params)
    payload = json.loads(download(url))
    rows = {v["date"]:float(v["value"]) for v in payload["observations"]
            if v["date"]<=cutoff.isoformat() and v["value"]!="."}
    if not rows or not all(math.isfinite(v) for v in rows.values()):
        raise InputError("Invalid API observations")
    result = pd.Series(rows, dtype=float).sort_index()
    result.index = pd.to_datetime(result.index)
    return result


def canadian_cpi_series(previous, payload):
    code = "STATIC_TOTALCPICHANGE"
    if "Total CPI" not in payload["seriesDetail"][code]["label"]:
        raise InputError("BoC CPI series definition changed")
    new = pd.Series({pd.Timestamp(row["d"]):float(row[code]["v"])
                     for row in payload["observations"] if row.get(code,{}).get("v")}, dtype=float).sort_index()
    overlap = (new - previous).dropna().tail(120)
    if len(overlap)<60 or overlap.abs().max()>0.05001:
        raise InputError("Canada CPI overlap exceeds source rounding")
    return new, len(overlap), round(float(overlap.abs().max()),6)


def canadian_industry(previous, body, cutoff):
    dimensions = {"REF_AREA":"CAN","FREQ":"M","MEASURE":"PRVM","UNIT_MEASURE":"IX",
                  "ACTIVITY":"BTE","ADJUSTMENT":"Y","TRANSFORMATION":"_Z","TIME_HORIZ":"_Z",
                  "METHODOLOGY":"N","UNIT_MULT":"0","BASE_PER":"2015"}
    frame = pd.read_csv(io.BytesIO(body), dtype=str, keep_default_na=False)
    if any(k not in frame or set(frame[k]) != {v} for k,v in dimensions.items()):
        raise InputError("Canadian industrial production series definition changed")
    idx = pd.to_datetime(frame["TIME_PERIOD"], format="%Y-%m")
    values = pd.Series(pd.to_numeric(frame["OBS_VALUE"], errors="raise").to_numpy(),index=idx,dtype=float).sort_index()
    values = values[values.index <= pd.Timestamp(cutoff)]
    if len(values)<156 or values.index.has_duplicates or not np.isfinite(values).all() or (values<=0).any():
        raise InputError("Invalid OECD Canada production history")
    if not values.index.equals(pd.date_range(values.index[0],values.index[-1],freq="MS")):
        raise InputError("A month is missing in the OECD production history")
    both = pd.concat([previous.rename("mirror"),values.rename("oecd")],axis=1,join="inner").dropna()
    # Official mirror and current source use the same base, with historical revisions.
    change = both.pct_change().dropna()*100
    corr = change["oecd"].corr(change["mirror"])
    ratio = (both.oecd / both.mirror).median()
    deviation = (change.oecd-change.mirror).abs().median()
    if len(both)<36 or not (0.98<ratio<1.02 and corr>=0.97 and deviation<=0.25):
        raise InputError("OECD and FRED production overlap did not validate")
    checks = {"overlapMonths":len(both),"medianLevelRatio":round(float(ratio),4),
              "monthlyChangeCorrelation":round(float(corr),4),
              "medianAbsoluteMonthlyChangeDifferencePP":round(float(deviation),3)}
    return values,checks


class Sources:
    def __init__(self, as_of):
        self.as_of = as_of
        self.series = {}
        self.meta = {}
        self.errors = {}

    def load(self):
        key = local_fred_key()
        def one(sid):
            url = f"https://fred.stlouisfed.org/data/{sid}"
            try:
                if key:
                    try:
                        series = keyed_fred(sid,self.as_of,key)
                        return sid, series, {"source": url, "observationThrough":series.index[-1].date().isoformat(),
                                             "asOfVintage":self.as_of.isoformat()}, None
                    except Exception:
                        pass
                series, released = fred_series(download(url), sid, self.as_of)
                return sid, series, {"source": url, "observationThrough": series.index[-1].date().isoformat(), "releaseDate": released}, None
            except Exception as err:
                return sid, None, None, f"{sid}: unavailable ({type(err).__name__})"
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            for sid, series, meta, error in pool.map(one, SERIES):
                if error:
                    self.errors[sid] = error
                else:
                    self.series[sid], self.meta[sid] = series, meta

        sid = "CANPROINDMISMEI"
        if sid in self.series and (self.as_of-self.series[sid].index[-1].date()).days > CANADA_IP_AGE:
            try:
                old = self.series[sid]
                fresh,checks = canadian_industry(old,download(OECD_IP_URL),self.as_of)
                self.series[sid] = fresh
                self.meta[sid] = {"source":OECD_IP_URL,"originalMirror":self.meta[sid]["source"],
                                  "originalMirrorThrough":old.index[-1].date().isoformat(),
                                  "observationThrough":fresh.index[-1].date().isoformat(),**checks}
            except (OSError,InputError,ValueError,KeyError):
                pass  # If fresh series is unavailable, the GDP freshness gate withholds Canada.

        # Same geography, CPI basket, NSA basis and annual change; the BoC quotes one decimal.
        sid = "CPALTT01CAM659N"
        if sid in self.series and (self.as_of-self.series[sid].index[-1].date()).days > MONTHLY:
            link = "https://www.bankofcanada.ca/valet/observations/STATIC_TOTALCPICHANGE/json?recent=240"
            try:
                fresh, count, diff = canadian_cpi_series(self.series[sid],json.loads(download(link)))
                old = self.series[sid]
                extra = fresh[(fresh.index>old.index[-1]) & (fresh.index<=pd.Timestamp(self.as_of))]
                if not extra.empty:
                    self.series[sid] = pd.concat([old,extra])
                    if "releaseDate" in self.meta[sid]:
                        self.meta[sid]["originalSeriesReleaseDate"] = self.meta[sid].pop("releaseDate")
                    self.meta[sid].update(continuation=link,observationThrough=extra.index[-1].date().isoformat(),
                                          overlapMonths=count,maxOverlapDifferencePP=diff)
            except Exception:
                pass  # The original stale series stays visible and later fails freshness.

    def get(self, sid, max_age=MONTHLY, min_records=1):
        if sid not in self.series:
            raise InputError(self.errors.get(sid, f"{sid}: unavailable"))
        series = self.series[sid]
        last = series.index[-1].date()
        if (self.as_of - last).days > max_age:
            raise InputError(f"{sid} ends {last:%Y-%m-%d}")
        if len(series) < min_records:
            raise InputError(f"{sid}: insufficient history")
        return series

    def fetch_fred_series(self, sid, limit=20):
        # The policy calibration engine expects descending FRED observations.
        return [{"date": d.date().isoformat(), "value": str(v)}
                for d, v in self.get(sid, QUARTERLY, limit).tail(limit).items()][::-1]


def q_label(ts):
    ts = pd.Timestamp(ts)
    return f"{ts.year} Q{ts.quarter}"


def growth(country, sources):
    engine = GDPCastNowEngine(country)
    reference = q_label(sources.as_of)
    ids = list(engine.indicators) + [engine.gdp_id]
    # Keep the stock engine's 160-observation windows, transformations and factors.
    # Require all input series, rather than allowing a failed fetch to remove a predictor.
    def pull(sid, limit=160):
        series = sources.get(sid, QUARTERLY if sid == engine.gdp_id else CANADA_IP_AGE if sid=="CANPROINDMISMEI" else MONTHLY, 32)
        return series.tail(limit).rename("value").to_frame()
    for sid in ids:
        pull(sid)
    history = sources.series[engine.gdp_id]
    if history.index[-1].to_period("Q") >= pd.Timestamp(sources.as_of).to_period("Q"):
        raise InputError(f"{engine.gdp_id}: target GDP already released")
    if not any(q_label(sources.series[sid].index[-1]) == reference for sid in engine.indicators):
        raise InputError("No indicators released for the target quarter")
    engine.fetch_fred = pull
    # Only verified structured inputs enter public forecasts. In particular, a
    # monthly StatCan flash estimate is not a quarterly GDP measurement.
    engine.fetch_measurement_adjustment = lambda: 0.0
    engine.fetch_statcan_outlook = lambda: (None,None)
    out = engine.run_nowcast()
    if out["target_q"] != reference:
        raise InputError("The runtime returned a different target quarter")
    result = {
        "status": "available", "nowcast": round(float(out["final_val"]), 2),
        "calibratedNowcast": round(float(out["calibrated_val"]), 2),
        "structuralNowcast": round(float(out["quant_val"]), 2),
        "measurementAdj": round(float(out["measurement_adjustment"]), 2),
        "mlCalibrationAdj": round(float(out["ml_calibration_adjustment"]), 2),
        "targetQuarter": reference, "dataThrough": out["data_thru"],
        "indicatorCount": len(engine.indicators), "series": ids,
        "indicatorMonths":{name.replace("_"," "):sources.series[sid].index[-1].strftime("%Y-%m")
                           for sid,name in engine.indicators.items()},
        "measurementMode":"Verified series only; news and unverified flash adjustments are excluded.",
    }
    if not all(math.isfinite(result[k]) for k in ("nowcast","calibratedNowcast","measurementAdj","mlCalibrationAdj")):
        raise InputError("Non-finite GDP result")
    return result


def observed(country, s):
    if country == "US":
        sid = "DFF"
        values = s.get(sid, 8)
        return float(values.iloc[-1]), values.index[-1].date().isoformat(), s.meta[sid]["source"]
    url = "https://www.bankofcanada.ca/valet/observations/V39079/json?recent=12"
    items = json.loads(download(url))["observations"]
    rows = sorted((x["d"], float(x["V39079"]["v"])) for x in items
                  if x["d"] <= s.as_of.isoformat() and x.get("V39079", {}).get("v"))
    if not rows or (s.as_of - date.fromisoformat(rows[-1][0])).days > 8:
        raise InputError("BoC overnight target is missing or stale")
    stamp, value = rows[-1]
    return value, stamp, url


def policy(country, sources):
    actual, date_used, url = observed(country, sources)
    base = {"actualRate": actual, "date": date_used, "source": url,
            "actualLabel": "Effective federal funds rate" if country == "US" else "Target for the overnight rate"}
    model = PolicyRateEngine()
    model.fetcher = sources
    is_us = country == "US"
    try:
        gdp_id = "GDPC1" if is_us else "NGDPRSAXDCCAQ"
        gdp = sources.get(gdp_id, QUARTERLY, 21).tail(100)
        cycle, _ = hpfilter(np.log(gdp), lamb=1600)
        hp_gap = float(cycle.iloc[-1]) * 100
        if is_us:
            pce = sources.get("PCEPILFE", MONTHLY, 13)
            pi = (pce.iloc[-1] / pce.iloc[-13] - 1) * 100
            neutral = sources.get("FEDTARMDLR", QUARTERLY).iloc[-1] - 2
        else:
            pi = sources.get("CPALTT01CAM659N", MONTHLY).iloc[-1]
            # Verified 2026 BoC assessment. Do not extend a fixed assumption into another vintage.
            if not date(2026,4,29) <= sources.as_of < date(2027,4,28):
                raise InputError("BoC nominal neutral range needs a new published assessment")
            neutral = (2.25 + 3.25) / 2 - 2
        rule = float(PolicyOracle().models.taylor_nonlinear(neutral, pi, hp_gap, threshold=2.5, stress_multiplier=1.5))
        if not math.isfinite(rule):
            raise InputError("Non-finite structural policy rate")
        gap = (actual - rule) * 100
        base.update(baseTaylorRate=round(rule,2), bps=round(gap),
                    label="Restrictive" if gap>25 else "Accommodative" if gap< -25 else "Neutral")
        if not is_us:
            base["neutralSource"] = NEUTRAL_URL
            sources.get("LRHUTTTTCAM156S", MONTHLY, 120)
            sources.get("DEXCAUS", 14, 4)
            sources.get("DCOILWTICO", 21, 4)
            try:
                inputs = canada_taylor.load_policy_inputs(download, sources.series)
                rate, diagnostics = canada_taylor.live_diagnostic(inputs, sources.as_of, neutral, rule)
            except (OSError, KeyError, ArithmeticError, ValueError):
                base["reason"] = "Capacity survey inputs unavailable"
                return base
            base.update(dataEnhancedTaylorRate=round(rate, 2), enhancedBps=round((actual-rate)*100),
                        **diagnostics)
            return base

        unrate = sources.get("UNRATE").iloc[-1]
        natural = sources.get("NROU", QUARTERLY).iloc[-1]
        tcu = sources.get("TCU", MONTHLY, 121).tail(240)
        ncfi = sources.get("NFCI", 21).iloc[-1]
        claims = sources.get("ICSA", 21, 13).tail(20)
        features = {
            "activity_gap": float(np.median([-2*(unrate-natural), hp_gap, tcu.iloc[-1]-tcu.mean()])),
            "inflation_pressure": pi-2, "financial_conditions": ncfi, "external_pressure": 0.,
            "labor_cooling": (claims.iloc[-1]-claims.iloc[-13])/1000.,
        }
        sources.get("IRSTCI01USM156N")
        frame = model._build_policy_calibration_frame(country, neutral)
        if len(frame) < 8 or (pd.Timestamp(sources.as_of)-frame.index.max()).days>MONTHLY:
            raise InputError("Insufficient recent policy calibration data")
        rate, adj = model._data_enhanced_taylor_rate(rule, features, frame)
        if not math.isfinite(rate) or adj.get("n",0) < 8:
            raise InputError("Incomplete policy calibration")
        base.update(dataEnhancedTaylorRate=round(float(rate),2), enhancedBps=round((actual-rate)*100))
    except InputError as exc:
        base["reason"] = str(exc)
    return base


def refresh(old, sources):
    now = datetime.now(timezone.utc)
    live = {"policyStance": {}}
    for country, lens, bank in [("US","usGrowth","fed"),("Canada","canadaGrowth","boc")]:
        try:
            live[lens] = growth(country, sources)
        except InputError as exc:
            live[lens] = {"status":"unavailable","targetQuarter":q_label(sources.as_of),"reason":str(exc)}
        live["policyStance"][bank] = policy(country, sources)
    if not any(live[k]["status"] == "available" for k in ("usGrowth","canadaGrowth")):
        raise InputError("Both GDP forecasts are unavailable; the published snapshot is unchanged")
    for key in ("usGrowth", "canadaGrowth"):
        prior = old.get("liveSnapshot", {}).get(key, {})
        curr = live[key]
        if curr.get("status") == "unavailable" and prior.get("status") == "available" and prior.get("targetQuarter") == curr["targetQuarter"]:
            raise InputError(f"{key}: refusing to replace a current verified forecast with missing data")
    return {
        "asOf":sources.as_of.isoformat(), "generatedAt":now.isoformat(timespec="seconds"),
        "liveSnapshot":live, "backtest":old["backtest"], "sources":sources.meta,
        "notes":{"gdpUnit":"Quarter-over-quarter real GDP growth, not annualized.",
                 "vintage":"Latest published data available at run time. Historical observations can be revised.",
                 "backtest":"Previously published historical sample; not rerun with this snapshot."}
    }


def same_content(old,new):
    return {k:v for k,v in old.items() if k!="generatedAt"}=={k:v for k,v in new.items() if k!="generatedAt"}


def atomic_write(path,data):
    path = Path(path)
    body = json.dumps(data, indent=2, allow_nan=False)+"\n"
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",newline="\n",dir=path.parent,delete=False) as fh:
        fh.write(body)
        temp = fh.name
    try:
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=SNAPSHOT)
    parser.add_argument("--validate-canada", action="store_true", help="Run the frozen capacity-proxy comparisons without writing a snapshot")
    args=parser.parse_args()
    old=json.loads((args.output if args.output.exists() else SNAPSHOT).read_text(encoding="utf-8"))
    sources=Sources(datetime.now(pytz.timezone("America/Toronto")).date())
    sources.load()
    if args.validate_canada:
        inputs = canada_taylor.load_policy_inputs(download, sources.series, validation=True)
        print(json.dumps(canada_taylor.validate(inputs, sources.as_of, 0.75), indent=2))
        return
    data=refresh(old,sources)
    if not args.output.exists() or not same_content(old,data):
        atomic_write(args.output,data)
    for name in ["usGrowth","canadaGrowth"]:
        print(name,json.dumps(data["liveSnapshot"][name]))
    for bank,v in data["liveSnapshot"]["policyStance"].items():
        print(bank,json.dumps(v))
    print(f"Snapshot {data['asOf']}: {args.output}")


if __name__=="__main__":
    main()
