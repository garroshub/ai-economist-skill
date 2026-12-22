"""Date-aligned Canadian Taylor diagnostics and capacity-source validation."""
import io
import json
import math
from dataclasses import dataclass
from datetime import date
from zipfile import ZipFile

import numpy as np
import pandas as pd
from statsmodels.tsa.filters.hp_filter import hpfilter

BOS_DATA = "https://www.bankofcanada.ca/publications/bos/business-outlook-survey-data/"
BOS_API = "https://www.bankofcanada.ca/valet/observations/CAPACITYSOME,CAPACITYSIGNIF/json"
OVERNIGHT_API = "https://www.bankofcanada.ca/valet/observations/V39079/json?start_date=2009-04-01"
BOS_CODES = {"CAPACITYSOME": "Some difficulty (% of firms)",
             "CAPACITYSIGNIF": "Significant difficulty (% of firms)"}
CANADA_SERIES = ("NGDPRSAXDCCAQ", "CPALTT01CAM659N", "LRHUTTTTCAM156S", "DEXCAUS", "DCOILWTICO")
CORE = ["activity_gap", "inflation_pressure", "external_pressure"]
CAPACITY = {"bos": "survey_pressure", "manufacturing": "manufacturing_capacity_gap",
            "industrial": "retired_industry_gap"}
# Actual published release dates in the validation window; older observations
# use a conservative next-month-end rule. 2027 dates follow the official calendar.
BOS_RELEASES = {
    "2023Q4": "2024-01-15", "2024Q1": "2024-04-01", "2024Q2": "2024-07-15", "2024Q3": "2024-10-11",
    "2024Q4": "2025-01-20", "2025Q1": "2025-04-07", "2025Q2": "2025-07-21", "2025Q3": "2025-10-20",
    "2025Q4": "2026-01-19", "2026Q1": "2026-04-20", "2026Q2": "2026-07-06", "2026Q3": "2026-10-19",
    "2026Q4": "2027-01-18", "2027Q1": "2027-04-19", "2027Q2": "2027-07-12", "2027Q3": "2027-10-18",
}
FIT_START = "2018-03-01"
DEVELOP_START = pd.Timestamp("2022-01-01")
HOLDOUT_START = pd.Timestamp("2024-01-01")
HOLDOUT_END = pd.Timestamp("2026-01-01")
POST_RETIREMENT_END = pd.Timestamp("2026-12-01")


class CapacityInputError(ValueError):
    pass


@dataclass(frozen=True)
class PolicyInputs:
    gdp: pd.Series
    inflation: pd.Series
    unemployment: pd.Series
    fx: pd.Series
    oil: pd.Series
    overnight: pd.Series
    bos: pd.Series
    mfg: pd.Series | None = None
    industrial: pd.Series | None = None
    old_mfg: pd.Series | None = None


def valet_series(payload, codes, limit):
    """Read percent observations with source identity, finite values and unique dates."""
    details = payload["seriesDetail"]
    if any(details[k]["label"] != label for k, label in codes.items()):
        raise CapacityInputError("Bank of Canada series definition changed")
    out = {}
    for row in payload["observations"]:
        entries = [row.get(k, {}).get("v") for k in codes]
        if any(v is None or v in ("", ".") for v in entries):
            continue
        stamp = pd.Timestamp(date.fromisoformat(row["d"]))
        values = [float(v) for v in entries]
        total = sum(values)
        low, high = limit
        if stamp in out or not all(math.isfinite(v) and low <= v <= high for v in values) or not low <= total <= high:
            raise CapacityInputError("Invalid Bank of Canada capacity or rate observation")
        out[stamp] = total
    if not out:
        raise CapacityInputError("No Bank of Canada observations")
    return pd.Series(out, dtype=float).sort_index()


def read_statcan_capacity(raw, table, vector, dimension, frequency):
    """Read one Statistics Canada vector, with explicit geography, units and frequency."""
    with ZipFile(io.BytesIO(raw)) as bundle:
        data = pd.read_csv(bundle.open(f"{table}.csv"), dtype=str, keep_default_na=False)
    rows = data[data["VECTOR"] == vector]
    name = "North American Industry Classification System (NAICS)"
    if rows.empty or set(rows["GEO"]) != {"Canada"} or set(rows[name]) != {dimension} or set(rows["UOM"]) != {"Percent"}:
        raise CapacityInputError(f"Unexpected dimensions for Statistics Canada vector {vector}")
    dates = pd.to_datetime(rows["REF_DATE"], format="%Y-%m")
    values = pd.Series(pd.to_numeric(rows["VALUE"], errors="raise").to_numpy(), index=dates).sort_index()
    if (not values.index.equals(pd.date_range(values.index[0], values.index[-1], freq=frequency))
            or not values.between(0, 100).all()):
        raise CapacityInputError(f"Invalid or missing periods in Statistics Canada vector {vector}")
    return values


def load_policy_inputs(get_bytes, series, validation=False):
    bos = valet_series(json.loads(get_bytes(BOS_API)), BOS_CODES, (0, 100))
    if not bos.index.equals(pd.date_range(bos.index[0], bos.index[-1], freq="QS")):
        raise CapacityInputError("A quarter is missing in the capacity survey")
    target = valet_series(json.loads(get_bytes(OVERNIGHT_API)),
                          {"V39079": "Target for the overnight rate (business daily)"}, (-10, 25))
    values = [series[k] for k in CANADA_SERIES]
    if not validation:
        return PolicyInputs(*values, target, bos)
    url = "https://www150.statcan.gc.ca/n1/tbl/csv/{}-eng.zip"
    monthly = get_bytes(url.format("16100012"))
    retired = get_bytes(url.format("16100109"))
    return PolicyInputs(
        *values, target, bos,
        read_statcan_capacity(monthly, "16100012", "v122804837", "Manufacturing [31-33]", "MS"),
        read_statcan_capacity(retired, "16100109", "v4331081", "Total industrial", "QS"),
        read_statcan_capacity(retired, "16100109", "v4331088", "Manufacturing [31-33]", "QS"),
    )


def survey_at(series, cutoff):
    available = []
    for reference, value in series.items():
        quarter = str(reference.to_period("Q"))
        default = reference + pd.offsets.QuarterEnd(startingMonth=3) + pd.offsets.MonthEnd(1)
        publication = pd.Timestamp(BOS_RELEASES[quarter]) if quarter in BOS_RELEASES else default
        if publication <= cutoff:
            available.append((reference, value, publication))
    if len(available) < 9:
        raise CapacityInputError("Insufficient published capacity survey history")
    reference, value, publication = available[-1]
    if (cutoff - publication).days > 125:
        raise CapacityInputError("Capacity survey data are stale")
    prior = [v for _, v, _ in available[-21:-1]]
    return float(value - np.mean(prior)), {
        "source": BOS_DATA, "api": BOS_API, "indicator": "Some or significant difficulty meeting demand",
        "referenceQuarter": str(reference.to_period("Q")), "published": publication.date().isoformat(),
        "shareOfFirms": float(value),
    }


def _prior_month(series, cutoff):
    return series.loc[:cutoff.to_period("M").start_time - pd.offsets.MonthBegin(1)]


def _quarterly_available(series, cutoff, lag):
    dates = series.index + pd.offsets.QuarterEnd(startingMonth=3) + pd.Timedelta(days=lag)
    return series[dates <= cutoff]


def features_at(data, cutoff, neutral_real, live=False):
    """One feature pipeline for estimation and live use; only prior releases enter."""
    cutoff = pd.Timestamp(cutoff)
    prices = _prior_month(data.inflation, cutoff)
    labor = _prior_month(data.unemployment, cutoff).tail(60)
    # Live GDP is already publication-vintage filtered upstream. Historical
    # releases are approximated by a 62-day lag on the revised series.
    gdp = (data.gdp.loc[:cutoff] if live else _quarterly_available(data.gdp, cutoff, 62)).tail(100)
    if len(prices) < 1 or len(labor) < 24 or len(gdp) < 21 or (gdp <= 0).any():
        raise CapacityInputError("Insufficient Canadian macro history")
    pi = float(prices.iloc[-1])
    cycle, _ = hpfilter(np.log(gdp), lamb=1600)
    hp_gap = float(cycle.iloc[-1]) * 100
    external = []
    for observations, weight in [(data.fx, 100), (data.oil, 10)]:
        months = _prior_month(observations.resample("MS").mean().dropna(), cutoff).tail(4)
        if (len(months) != 4 or months.iloc[0] <= 0
                or not months.index.equals(pd.date_range(months.index[0], periods=4, freq="MS"))):
            raise CapacityInputError("Insufficient consecutive FX or oil history")
        external.append((months.iloc[-1] / months.iloc[0] - 1) * weight)
    pi_gap = pi - 2.0
    structural = neutral_real + pi + (0.75 if pi > 2.5 else 0.5) * pi_gap + hp_gap
    out = {"base": structural, "activity_gap": -2 * (labor.iloc[-1] - labor.mean()),
           "inflation_pressure": pi_gap, "external_pressure": sum(external)}
    meta = {}
    try:
        out["survey_pressure"], meta = survey_at(data.bos, cutoff)
    except CapacityInputError:
        out["survey_pressure"] = np.nan
    if data.mfg is not None:
        published = _prior_month(data.mfg, cutoff - pd.DateOffset(months=1))
        out["manufacturing_capacity_gap"] = (published - published.shift(12)).tail(3).mean()
    if data.industrial is not None:
        levels = _quarterly_available(data.industrial, cutoff, 78)
        out["retired_industry_gap"] = np.nan
        if not levels.empty and (cutoff - levels.index[-1]).days <= 270:
            out["retired_industry_gap"] = (levels - levels.shift(4)).iloc[-1]
    return out, meta


def calibration_frame(data, as_of, neutral_real, start=FIT_START):
    """Use complete months; the live target month is never a training outcome."""
    last_complete_month = pd.Timestamp(as_of).to_period("M").start_time - pd.Timedelta(days=1)
    actual = data.overnight.resample("ME").last().dropna().loc[start:last_complete_month]
    rows = []
    stamps = []
    for d, rate in actual.items():
        try:
            x, _ = features_at(data, d, neutral_real)
        except CapacityInputError:
            continue
        x["actual"] = float(rate)
        stamps.append(d)
        rows.append(x)
    return pd.DataFrame(rows, index=pd.DatetimeIndex(stamps))


def estimate(sample, point, extra=None):
    """Fit a standardized ridge adjustment with unpenalized intercept."""
    cols = CORE + ([extra] if extra else [])
    train = sample.dropna(subset=cols + ["base", "actual"])
    if len(train) < 30 or not all(math.isfinite(float(point[c])) for c in cols + ["base"]):
        raise CapacityInputError("Insufficient aligned Canadian Taylor observations")
    X = train[cols].to_numpy(dtype=float)
    target = (train["actual"] - train["base"]).to_numpy(dtype=float)
    mean, scale = X.mean(axis=0), X.std(axis=0)
    scale[scale == 0] = 1.0
    design = np.column_stack([np.ones(len(train)), (X - mean) / scale])
    beta = np.linalg.solve(design.T @ design + np.diag([0.0] + [4.0] * len(cols)), design.T @ target)
    row = np.r_[1.0, (np.array([point[c] for c in cols]) - mean) / scale]
    adjustment = float(np.clip(row @ beta, -np.max(np.abs(target)), np.max(np.abs(target))))
    return float(point["base"]) + adjustment, len(train)


def live_diagnostic(data, as_of, neutral_real, structural):
    features, capacity = features_at(data, as_of, neutral_real, live=True)
    if not capacity:
        raise CapacityInputError("Published capacity survey unavailable")
    if round(features["base"], 2) != round(structural, 2):
        raise CapacityInputError("Canadian Taylor inputs use different reference periods")
    sample = calibration_frame(data, as_of, neutral_real)
    est, count = estimate(sample, features, CAPACITY["bos"])
    return est, {"capacity": capacity, "calibrationMonths": count,
                 "lastCalibrationMonth": sample.index.max().strftime("%Y-%m")}


def _score(frame, fit_picker, optional_model=CAPACITY):
    predictions = []
    for dt, row in frame.iterrows():
        fit = fit_picker(dt)
        predictions.append({"actual": row["actual"], "base": row["base"],
                            "noCapacity": estimate(fit, row)[0],
                            **{k: estimate(fit, row, v)[0] for k, v in optional_model.items()}})
    data = pd.DataFrame(predictions, index=frame.index)
    errors = data.drop(columns="actual").sub(data["actual"], axis=0)
    return {name: {"mae": round(float(errors[name].abs().mean()), 4),
                   "rmse": round(float(np.sqrt((errors[name] ** 2).mean())), 4),
                   "quarterEndMae": round(float(errors.loc[errors.index.month.isin([3, 6, 9, 12]), name].abs().mean()), 4)}
            for name in errors}


def validate(data, as_of, neutral_real):
    panel = calibration_frame(data, as_of, neutral_real)
    hist = panel.dropna()
    before = hist.loc[hist.index < HOLDOUT_START]
    develop = before.loc[before.index >= DEVELOP_START]
    holdout = hist.loc[(hist.index >= HOLDOUT_START) & (hist.index < HOLDOUT_END)]
    if len(develop) != 24 or len(holdout) != 24:
        raise CapacityInputError("The matched 2022–2025 monthly validation panel is incomplete")
    dev = _score(develop, lambda stamp: before.loc[before.index < stamp])
    test = _score(holdout, lambda _: before)
    # Post-retirement sensitivity with locked model choice. The retired series
    # is excluded here; the fit uses matching proxy-complete months only.
    subset = CORE + ["base", "actual", CAPACITY["bos"], CAPACITY["manufacturing"]]
    panel = panel.dropna(subset=subset)
    post = panel.loc[(panel.index >= HOLDOUT_END) & (panel.index < POST_RETIREMENT_END)]
    modern = {k: CAPACITY[k] for k in ("bos", "manufacturing")}
    post_metrics = _score(post, lambda _: panel.loc[panel.index < HOLDOUT_END], modern) if len(post) >= 3 else {}
    predictors = pd.concat(
        [data.industrial.rename("retiredTotal"), data.old_mfg.rename("retiredMfg"),
         data.mfg.resample("QS").mean().rename("currentMfg"),
         data.bos.rename("bos")], axis=1,
    ).loc["2017":"2025"].dropna()
    # Direct survey percent and utilization percent measure different units.
    # Compare 4-quarter changes as a check of common cyclical content.
    changes = predictors.diff(4).dropna()
    return {
        "evaluation": "Lagged latest-vintage fit to observed month-end overnight target rates",
        "development": {"from": "2022-01", "through": "2023-12", "months": len(develop), "metrics": dev},
        "holdout": {"from": "2024-01", "through": "2025-12", "months": len(holdout),
                    "frozenTrainMonths": len(before), "metrics": test},
        "postRetirement": {"months":len(post),"from":None if post.empty else post.index[0].strftime("%Y-%m"),
                           "through":None if post.empty else post.index[-1].strftime("%Y-%m"),"metrics":post_metrics},
        "capacityOverlap": {"quarters": len(predictors), "changeQuarters": len(changes),
                            "changeCorrelations": changes.corr()["retiredTotal"].round(4).to_dict()},
    }
