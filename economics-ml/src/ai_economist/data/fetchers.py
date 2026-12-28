from __future__ import annotations

import gzip
import io
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

from ai_economist.data.narratives import aggregate_quarterly_narratives
from ai_economist.data.panel_builder import (
    compute_predetermined_stress_weights,
    expanding_ridge_orthogonalize,
    one_sided_hp_gap,
)

DEFAULT_USER_AGENT = "AI-Economist-Skill/2.6 (+https://github.com/garroshub/ai-economist-skill)"
USER_AGENT = os.environ.get("AI_ECONOMIST_USER_AGENT", DEFAULT_USER_AGENT)
FRED_REQUEST_DELAY_SEC = float(os.environ.get("FRED_REQUEST_DELAY_SEC", "0.25"))

FRED_SERIES: List[str] = [
    "GDPC1",
    "PCEPILFE",
    "CPIAUCSL",
    "CUSR0000SAH1",
    "PPIACO",
    "UNRATE",
    "ICSA",
    "FEDFUNDS",
    "DGS2",
    "NFCI",
    "BAA10YM",
    "WTISPLC",
    "DEXCAUS",
    "PAYEMS",
    "T10Y2Y",
    "NASDAQCOM",
    "NGDPRSAXDCCAQ",
    "LRUNTTTTCAM156S",
    "IRSTCB01CAM156N",
]

BOC_SERIES: List[Tuple[str, bool]] = [
    ("CPI_TRIM", False),
    ("CPI_MEDIAN", False),
    ("V39079", True),
    ("BD.CDN.2YR.DQ.YLD", True),
]

JK_SHOCKS_URL = (
    "https://raw.githubusercontent.com/marekjarocinski/jkshocks_update_fed/main/shocks_fed_jk_m.csv"
)
BS2023_SHOCKS_URL = "https://kvasilopoulos.github.io/econdata/data/bs2023.csv"
FOMC_STATEMENTS_URL = (
    "https://raw.githubusercontent.com/vtasca/fed-statement-scraping/master/communications.csv"
)

_CURL_STATUS_MARKER = "\n__AI_ECON_HTTP_STATUS__:"


def _redact_url(url: str) -> str:
    return re.sub(r"(api_key=)[^&]+", r"\1***", url)


def _clean_snippet(raw: bytes | str, limit: int = 200) -> str:
    if isinstance(raw, bytes):
        if raw[:2] == b"\x1f\x8b":
            try:
                raw = gzip.decompress(raw)
            except Exception:
                pass
        text = raw.decode("utf-8", errors="replace")
    else:
        text = raw
    collapsed = re.sub(r"\s+", " ", text).strip()
    return collapsed[:limit]


def _format_http_error(exc: urllib.error.HTTPError) -> Tuple[str, float | None]:
    diag_headers: List[str] = []
    retry_after: float | None = None
    if exc.headers:
        for key in ("Server", "Content-Type", "Retry-After", "CF-Ray", "X-Location"):
            val = exc.headers.get(key)
            if val:
                diag_headers.append(f"{key}={val}")
        ra_raw = exc.headers.get("Retry-After")
        if ra_raw and ra_raw.strip().isdigit():
            retry_after = min(float(ra_raw.strip()), 30.0)
    snippet = ""
    try:
        snippet = _clean_snippet(exc.read(512))
    except Exception:
        pass
    parts = [f"HTTP {exc.code} {exc.reason}"]
    if diag_headers:
        parts.append(f"headers[{', '.join(diag_headers)}]")
    if snippet:
        parts.append(f"body='{snippet}'")
    return " | ".join(parts), retry_after


def _curl_get_text(url: str, timeout: int, user_agent: str) -> str:
    proc = subprocess.run(
        [
            "curl",
            "-sS",
            "-L",
            "--compressed",
            "--max-time",
            str(timeout),
            "-A",
            user_agent,
            "-H",
            "Accept: text/csv,application/json,text/plain,text/html;q=0.8,*/*;q=0.5",
            "-w",
            f"{_CURL_STATUS_MARKER}%{{http_code}}",
            url,
        ],
        capture_output=True,
        check=False,
    )
    stdout_text = proc.stdout.decode("utf-8", errors="replace")
    stderr_text = _clean_snippet(proc.stderr)
    status_code: int | None = None
    body = stdout_text
    if _CURL_STATUS_MARKER in stdout_text:
        body, _, code_str = stdout_text.rpartition(_CURL_STATUS_MARKER)
        code_str = code_str.strip()
        if code_str.isdigit():
            status_code = int(code_str)
    if proc.returncode != 0:
        raise RuntimeError(
            f"curl exit={proc.returncode}"
            + (f" HTTP {status_code}" if status_code else "")
            + (f" stderr='{stderr_text}'" if stderr_text else "")
        )
    if status_code is not None and status_code >= 400:
        snippet = _clean_snippet(body)
        raise RuntimeError(
            f"curl HTTP {status_code}" + (f" body='{snippet}'" if snippet else "")
        )
    return body


def http_get_text(url: str, timeout: int = 45, retries: int = 3) -> str:
    safe_url = _redact_url(url)
    user_agent = os.environ.get("AI_ECONOMIST_USER_AGENT", USER_AGENT)
    headers = {
        "User-Agent": user_agent,
        "Accept": "text/csv,application/json,text/plain,text/html;q=0.8,*/*;q=0.5",
        "Accept-Encoding": "gzip",
    }
    attempt_errors: List[str] = []
    for attempt in range(retries):
        retry_after: float | None = None
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip" or raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
                return raw.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            msg, retry_after = _format_http_error(exc)
            attempt_errors.append(f"attempt {attempt + 1} urllib: {msg}")
        except Exception as exc:
            attempt_errors.append(f"attempt {attempt + 1} urllib: {type(exc).__name__}: {exc}")

        if shutil.which("curl"):
            try:
                return _curl_get_text(url, timeout=timeout, user_agent=user_agent)
            except Exception as curl_exc:
                attempt_errors.append(f"attempt {attempt + 1} curl: {curl_exc}")

        if attempt < retries - 1:
            delay = retry_after if retry_after is not None else 1.5 * (2**attempt)
            time.sleep(delay)

    detail = "; ".join(attempt_errors[-4:])
    raise RuntimeError(f"HTTP fetch failed for {safe_url}: {detail}")


def _parse_fred_csv(text: str, series_id: str) -> pd.Series:
    head = text.lstrip()[:256].lower()
    if head.startswith("<!doctype") or head.startswith("<html"):
        raise ValueError(f"Expected CSV for {series_id}, got HTML: '{_clean_snippet(text, 120)}'")
    df = pd.read_csv(io.StringIO(text))
    if df.shape[1] < 2:
        raise ValueError(f"Unexpected CSV shape {df.shape} for {series_id}")
    date_col, val_col = df.columns[0], df.columns[1]
    df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
    df[val_col] = pd.to_numeric(df[val_col], errors="coerce")
    df = df.dropna(subset=[date_col, val_col]).sort_values(date_col)
    if df.empty:
        raise ValueError(f"FRED CSV returned 0 valid observations for {series_id}")
    return pd.Series(df[val_col].values, index=pd.DatetimeIndex(df[date_col]), name=series_id)


def _parse_fred_html_table(text: str, series_id: str) -> pd.Series:
    records: Dict[str, float] = {}
    m_table = re.search(
        r'id=["\']data-table-observations["\'](.*?)</table>', text, flags=re.S | re.I
    )
    if m_table:
        for d_str, v_str in re.findall(
            r"<th[^>]*>\s*(\d{4}-\d{2}-\d{2})\s*</th>\s*<td[^>]*>\s*([^<\s][^<]*?)\s*</td>",
            m_table.group(1),
            flags=re.S | re.I,
        ):
            val_clean = v_str.strip().replace(",", "")
            if val_clean and val_clean != ".":
                try:
                    records[d_str] = float(val_clean)
                except ValueError:
                    continue

    m_extra = re.search(r'id=["\']extra-rows["\'][^>]*>(.*?)</', text, flags=re.S | re.I)
    if m_extra:
        for d_str, v_str in re.findall(r"#(\d{4}-\d{2}-\d{2})\s*\|\s*([^\s#]+)", m_extra.group(1)):
            val_clean = v_str.strip().replace(",", "")
            if val_clean and val_clean != ".":
                try:
                    records[d_str] = float(val_clean)
                except ValueError:
                    continue

    if not records:
        raise ValueError(
            f"FRED HTML table returned 0 valid observations for {series_id}: '{_clean_snippet(text, 120)}'"
        )
    s = pd.Series(records, dtype=float, name=series_id)
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def _parse_fred_api_json(text: str, series_id: str) -> pd.Series:
    payload = json.loads(text)
    observations = payload.get("observations")
    if not isinstance(observations, list):
        raise ValueError(f"FRED API JSON missing observations for {series_id}")
    records: Dict[str, float] = {}
    for obs in observations:
        d_str = obs.get("date")
        v_str = obs.get("value")
        if d_str and v_str not in (None, "", "."):
            try:
                records[d_str] = float(v_str)
            except ValueError:
                continue
    if not records:
        raise ValueError(f"FRED API returned 0 valid observations for {series_id}")
    s = pd.Series(records, dtype=float, name=series_id)
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def fetch_fred_series(series_id: str) -> pd.Series:
    quoted = urllib.parse.quote(series_id)
    errors: List[str] = []

    api_key = os.environ.get("FRED_API_KEY", "").strip()
    if api_key:
        api_url = (
            "https://api.stlouisfed.org/fred/series/observations?"
            + urllib.parse.urlencode(
                {"series_id": series_id, "api_key": api_key, "file_type": "json"}
            )
        )
        try:
            return _parse_fred_api_json(http_get_text(api_url), series_id)
        except Exception as exc:
            errors.append(f"fred_api: {exc}")

    csv_url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={quoted}"
    try:
        return _parse_fred_csv(http_get_text(csv_url), series_id)
    except Exception as exc:
        errors.append(f"fredgraph_csv: {exc}")

    html_url = f"https://fred.stlouisfed.org/data/{quoted}"
    try:
        return _parse_fred_html_table(http_get_text(html_url), series_id)
    except Exception as exc:
        errors.append(f"fred_data_html: {exc}")

    raise RuntimeError(f"All FRED endpoints failed for {series_id}: " + " || ".join(errors))


def fetch_boc_series(series_id: str, chunked: bool = False, start_year: int = 2000) -> pd.Series:
    end_year = datetime.now(timezone.utc).year + 1
    records: List[Tuple[str, float]] = []
    if chunked:
        for y0 in range(start_year, end_year, 5):
            y1 = min(y0 + 4, end_year)
            url = (
                f"https://www.bankofcanada.ca/valet/observations/{series_id}/json"
                f"?start_date={y0}-01-01&end_date={y1}-12-31"
            )
            payload = json.loads(http_get_text(url))
            for obs in payload.get("observations", []):
                val_obj = obs.get(series_id)
                if val_obj and val_obj.get("v") not in (None, ""):
                    records.append((obs["d"], float(val_obj["v"])))
    else:
        url = (
            f"https://www.bankofcanada.ca/valet/observations/{series_id}/json"
            f"?start_date={start_year}-01-01"
        )
        payload = json.loads(http_get_text(url))
        for obs in payload.get("observations", []):
            val_obj = obs.get(series_id)
            if val_obj and val_obj.get("v") not in (None, ""):
                records.append((obs["d"], float(val_obj["v"])))
    if not records:
        raise RuntimeError(f"Bank of Canada returned no observations for {series_id}")
    dates = pd.to_datetime([r[0] for r in records])
    vals = [r[1] for r in records]
    s = pd.Series(vals, index=pd.DatetimeIndex(dates), name=series_id)
    return s[~s.index.duplicated(keep="last")].sort_index()


def to_quarterly_mean(series: pd.Series) -> pd.Series:
    q = series.copy()
    q.index = q.index.to_period("Q")
    return q.groupby(level=0).mean().sort_index()


def fetch_jk_shocks() -> pd.DataFrame:
    text = http_get_text(JK_SHOCKS_URL)
    df = pd.read_csv(io.StringIO(text))
    df["date"] = pd.to_datetime(df[["year", "month"]].assign(day=1))
    df["quarter"] = df["date"].dt.to_period("Q")
    mp_col = next((c for c in ["MP_median", "MP_pm"] if c in df.columns), df.columns[2])
    cbi_col = next((c for c in ["CBI_median", "CBI_pm"] if c in df.columns), mp_col)
    pc1_col = next((c for c in ["pc1_hf", "pc1", "FF4", mp_col] if c in df.columns), mp_col)
    q = pd.DataFrame(
        {
            "mp_jk": df.groupby("quarter")[mp_col].sum(),
            "cbi_jk": df.groupby("quarter")[cbi_col].sum(),
            "pc1_hf": df.groupby("quarter")[pc1_col].sum(),
        }
    )
    return q


def fetch_bs2023_shocks() -> pd.Series:
    text = http_get_text(BS2023_SHOCKS_URL)
    df = pd.read_csv(io.StringIO(text))
    date_col = "date" if "date" in df.columns else df.columns[0]
    df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
    df = df.dropna(subset=[date_col])
    df["quarter"] = df[date_col].dt.to_period("Q")
    col = "MPS_ORTH" if "MPS_ORTH" in df.columns else df.columns[1]
    return df.groupby("quarter")[col].sum().rename("bs_mps_orth")


def fetch_fomc_narratives() -> Tuple[pd.DataFrame, int]:
    text = http_get_text(FOMC_STATEMENTS_URL)
    df = pd.read_csv(io.StringIO(text))
    if "Type" in df.columns:
        df = df[df["Type"].astype(str).str.lower().str.contains("statement", na=False)].copy()
    date_col = "Date" if "Date" in df.columns else df.columns[0]
    text_col = "Text" if "Text" in df.columns else df.columns[-1]
    out = pd.DataFrame({"Date": pd.to_datetime(df[date_col], errors="coerce"), "Text": df[text_col]}).dropna()
    out["q"] = out["Date"].dt.to_period("Q")
    q_narr = aggregate_quarterly_narratives(out)
    return q_narr, int(len(out))


def build_live_macro_panel(start_quarter: str = "2002Q1") -> Tuple[pd.DataFrame, Dict]:
    health: Dict[str, Dict] = {}
    q_fred: Dict[str, pd.Series] = {}
    for idx, sid in enumerate(FRED_SERIES):
        if idx > 0 and FRED_REQUEST_DELAY_SEC > 0:
            time.sleep(FRED_REQUEST_DELAY_SEC)
        s = fetch_fred_series(sid)
        health[f"FRED:{sid}"] = {
            "status": "PASS",
            "count": int(len(s)),
            "latest": s.index.max().strftime("%Y-%m-%d"),
        }
        q_fred[sid] = to_quarterly_mean(s)

    q_boc: Dict[str, pd.Series] = {}
    for sid, chunked in BOC_SERIES:
        s = fetch_boc_series(sid, chunked=chunked, start_year=2000)
        health[f"BOC:{sid}"] = {
            "status": "PASS",
            "count": int(len(s)),
            "latest": s.index.max().strftime("%Y-%m-%d"),
        }
        q_boc[sid] = to_quarterly_mean(s)

    jk_q = fetch_jk_shocks()
    health["JK:shocks_fed_jk_m"] = {
        "status": "PASS",
        "count": int(len(jk_q)),
        "latest": str(jk_q.index.max()),
    }
    bs_q = fetch_bs2023_shocks()
    health["BS2023:MPS_ORTH"] = {
        "status": "PASS",
        "count": int(len(bs_q)),
        "latest": str(bs_q.index.max()),
    }
    narr_q, n_statements = fetch_fomc_narratives()
    health["FOMC:statements"] = {
        "status": "PASS",
        "count": n_statements,
        "latest": str(narr_q.index.max()),
    }

    # Splice Canada policy rate: OECD/FRED historical pre-2009Q2 + BoC V39079 live
    ca_rate = q_fred["IRSTCB01CAM156N"].copy()
    ca_rate = ca_rate.combine_first(q_boc["V39079"])
    ca_rate.update(q_boc["V39079"])

    # Determine latest common quarter across core US and Canada macro series
    core_series = [
        q_fred["GDPC1"],
        q_fred["PCEPILFE"],
        q_fred["UNRATE"],
        q_fred["FEDFUNDS"],
        q_fred["DGS2"],
        q_fred["NFCI"],
        q_fred["NGDPRSAXDCCAQ"],
        q_fred["LRUNTTTTCAM156S"],
        q_boc["CPI_TRIM"],
        ca_rate,
        q_boc["BD.CDN.2YR.DQ.YLD"],
    ]
    end_q = min(s.index.max() for s in core_series)
    full_span = pd.period_range("2000Q1", end_q, freq="Q")
    span = pd.period_range(start_quarter, end_q, freq="Q")

    def yoy(s: pd.Series) -> pd.Series:
        al = s.reindex(full_span).ffill()
        return ((al / al.shift(4)) - 1.0) * 100.0

    def log_yoy(s: pd.Series) -> pd.Series:
        al = s.reindex(full_span).ffill().clip(lower=1e-6)
        return np.log(al / al.shift(4)) * 100.0

    us_log_gdp = np.log(q_fred["GDPC1"].reindex(full_span).ffill())
    ca_log_gdp = np.log(q_fred["NGDPRSAXDCCAQ"].reindex(full_span).ffill())
    us_gap = one_sided_hp_gap(us_log_gdp, lam=1600.0, min_obs=12)
    ca_gap = one_sided_hp_gap(ca_log_gdp, lam=1600.0, min_obs=12)

    nfci = q_fred["NFCI"].reindex(full_span).ffill()
    stress_w = compute_predetermined_stress_weights(nfci, gamma=1.5)
    baa = q_fred["BAA10YM"].reindex(full_span).ffill()
    wti_yoy = log_yoy(q_fred["WTISPLC"])
    fx_yoy = log_yoy(q_fred["DEXCAUS"])
    icsa_chg = np.log(q_fred["ICSA"].reindex(full_span).ffill().clip(lower=1.0)).diff(1) * 100.0

    # Shared US external / narrative features
    narr_al = narr_q.reindex(full_span).fillna(0.0)
    jk_al = jk_q.reindex(full_span).fillna(0.0)
    bs_al = bs_q.reindex(full_span)

    # Expanding-window ridge orthogonalization of live HF shocks (zero look-ahead)
    pred_df = pd.DataFrame(index=span)
    pred_df["payems_1q_l1"] = (q_fred["PAYEMS"].pct_change(1) * 100.0).shift(1).reindex(span)
    pred_df["payems_4q_l1"] = (q_fred["PAYEMS"].pct_change(4) * 100.0).shift(1).reindex(span)
    pred_df["eq_1q_l1"] = (q_fred["NASDAQCOM"].pct_change(1) * 100.0).shift(1).reindex(span)
    pred_df["slope_l1"] = q_fred["T10Y2Y"].shift(1).reindex(span)
    pred_df["slope_chg_l1"] = q_fred["T10Y2Y"].diff(1).shift(1).reindex(span)
    pred_df["wti_1q_l1"] = (q_fred["WTISPLC"].pct_change(1) * 100.0).shift(1).reindex(span)
    pred_df["baa_l1"] = baa.shift(1).reindex(span)
    pred_df["nfci_l1"] = nfci.shift(1).reindex(span)
    pred_df["fomc_demand_inf"] = narr_al["fomc_demand_inf"].reindex(span)
    pred_df["fomc_supply_inf"] = narr_al["fomc_supply_inf"].reindex(span)
    pred_df["fomc_growth_sent"] = narr_al["fomc_growth_sent"].reindex(span)
    pred_df = pred_df.ffill().bfill().fillna(0.0)

    live_orth_s = expanding_ridge_orthogonalize(
        jk_al["pc1_hf"].reindex(span).fillna(0.0),
        pred_df,
        min_window=20,
        ridge_alpha=0.5,
    )
    bs_span = bs_al.reindex(span)
    overlap = bs_span.dropna().index
    scale = float(bs_span.loc[overlap].std() / (live_orth_s.loc[overlap].std() + 1e-8))
    spliced_shock = bs_span.copy()
    spliced_shock.loc[spliced_shock.isna()] = live_orth_s.loc[spliced_shock.isna()] * scale

    rows: List[pd.DataFrame] = []
    for country in ("US", "Canada"):
        is_us = country == "US"
        core_inf = yoy(q_fred["PCEPILFE"]) if is_us else q_boc["CPI_TRIM"].reindex(full_span).ffill()
        headline_inf = yoy(q_fred["CPIAUCSL"]) if is_us else q_boc["CPI_MEDIAN"].reindex(full_span).ffill()
        shelter_inf = yoy(q_fred["CUSR0000SAH1"]) if is_us else q_boc["CPI_MEDIAN"].reindex(full_span).ffill()
        ppi_inf = yoy(q_fred["PPIACO"])
        unrate = (
            q_fred["UNRATE"].reindex(full_span).ffill()
            if is_us
            else q_fred["LRUNTTTTCAM156S"].reindex(full_span).ffill()
        )
        gdp_yoy = yoy(q_fred["GDPC1"]) if is_us else yoy(q_fred["NGDPRSAXDCCAQ"])
        y_gap = us_gap if is_us else ca_gap
        policy_rate = q_fred["FEDFUNDS"].reindex(full_span).ffill() if is_us else ca_rate.reindex(full_span).ffill()
        y2 = (
            q_fred["DGS2"].reindex(full_span).ffill()
            if is_us
            else q_boc["BD.CDN.2YR.DQ.YLD"].reindex(full_span).ffill()
        )

        df_c = pd.DataFrame(
            {
                "quarter": [str(q) for q in span],
                "country": country,
                "core_inf": core_inf.reindex(span).values,
                "headline_inf": headline_inf.reindex(span).values,
                "shelter_inf": shelter_inf.reindex(span).values,
                "ppi_inf": ppi_inf.reindex(span).values,
                "unrate": unrate.reindex(span).values,
                "icsa_chg": icsa_chg.reindex(span).values,
                "gdp_yoy": gdp_yoy.reindex(span).values,
                "log_gdp": (us_log_gdp if is_us else ca_log_gdp).reindex(span).values,
                "y_gap": y_gap.reindex(span).values,
                "policy_rate": policy_rate.reindex(span).values,
                "y2": y2.reindex(span).values,
                "nfci": nfci.reindex(span).values,
                "nfci_l1": nfci.shift(1).reindex(span).values,
                "F_tight": stress_w["F_tight"].reindex(span).values,
                "F_normal": stress_w["F_normal"].reindex(span).values,
                "baa": baa.reindex(span).values,
                "wti_yoy": wti_yoy.reindex(span).values,
                "fx_yoy": fx_yoy.reindex(span).values,
                "mp_jk": jk_al["mp_jk"].reindex(span).values,
                "cbi_jk": jk_al["cbi_jk"].reindex(span).values,
                "pc1_hf": jk_al["pc1_hf"].reindex(span).values,
                "bs_mps_orth": bs_span.values,
                "mp_spliced_orth": spliced_shock.values,
                "fomc_demand_inf": narr_al["fomc_demand_inf"].reindex(span).values,
                "fomc_supply_inf": narr_al["fomc_supply_inf"].reindex(span).values,
                "fomc_hawkish": narr_al["fomc_hawkish"].reindex(span).values,
                "fomc_growth_sent": narr_al["fomc_growth_sent"].reindex(span).values,
            }
        )
        rows.append(df_c)

    panel = pd.concat(rows, ignore_index=True)
    meta = {
        "start_quarter": str(span[0]),
        "latest_quarter": str(span[-1]),
        "n_quarters": int(len(span)),
        "fomc_statement_count": n_statements,
        "feeds_passed": int(len(health)),
        "feeds_failed": 0,
        "series_health": health,
    }
    return panel, meta
