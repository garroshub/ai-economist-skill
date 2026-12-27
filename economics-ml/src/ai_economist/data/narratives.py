from __future__ import annotations

import re
from typing import List
import pandas as pd

DEMAND_PATTERNS: List[str] = [
    r"\bstrong\s+(?:consumer\s+)?demand\b",
    r"\baggregate\s+demand\b",
    r"\bdemand\s+(?:imbalances?|pressures?|exceeds?|outstrip|robust|solid)\b",
    r"\btight(?:ening)?\s+labor\s+market\b",
    r"\blabor\s+market\s+(?:tight|strong|robust|imbalances?)\b",
    r"\bwage\s+(?:pressures?|growth|gains?|increases?)\b",
    r"\bsolid\s+(?:household\s+)?spending\b",
    r"\boverheating\b",
]

SUPPLY_PATTERNS: List[str] = [
    r"\bsupply\s+(?:chain|bottlenecks?|constraints?|disruptions?|imbalances?|shocks?|shortages?)\b",
    r"\benergy\s+prices?\b",
    r"\boil\s+prices?\b",
    r"\bcommodity\s+prices?\b",
    r"\bfood\s+and\s+energy\b",
    r"\bimport\s+prices?\b",
    r"\btransitory\b",
    r"\bpandemic(?:-related)?\b",
    r"\btariffs?\b",
]

GROWTH_POS_PATTERNS: List[str] = [
    r"\beconomic\s+activity\s+(?:has\s+been\s+)?(?:expanding|rising|growing|solid|strong|robust|moderate)\b",
    r"\bjob\s+gains?\s+(?:have\s+been\s+)?(?:strong|solid|robust|substantial)\b",
    r"\bunemployment\s+rate\s+(?:has\s+)?(?:declined|remained\s+low|fallen)\b",
]

GROWTH_NEG_PATTERNS: List[str] = [
    r"\beconomic\s+activity\s+(?:has\s+)?(?:slowed|contracted|weakened|declined|moderated)\b",
    r"\bdownside\s+risks?\s+to\s+(?:economic\s+)?(?:growth|activity|employment)\b",
    r"\bunemployment\s+rate\s+(?:has\s+)?(?:risen|increased|moved\s+up|elevated)\b",
]

HAWKISH_PATTERNS: List[str] = [
    r"\bdecided\s+to\s+raise\s+the\s+target\s+range\b",
    r"\binflation\s+(?:remains|is)\s+(?:elevated|above|somewhat\s+elevated|high)\b",
    r"\bupside\s+risks?\s+to\s+inflation\b",
    r"\bsufficiently\s+restrictive\b",
]

DOVISH_PATTERNS: List[str] = [
    r"\bdecided\s+to\s+lower\s+the\s+target\s+range\b",
    r"\baccommodative\s+(?:stance|monetary\s+policy)\b",
    r"\basset\s+purchases?\b",
    r"\bsupport\s+the\s+(?:economy|flow\s+of\s+credit|recovery)\b",
]


def _count(text: str, patterns: List[str]) -> int:
    return sum(len(re.findall(p, text, flags=re.IGNORECASE)) for p in patterns)


def score_statement(text: str) -> dict:
    # Normalize counts per 500 words
    scale = 500.0 / max(len(text.split()), 50)
    dem = _count(text, DEMAND_PATTERNS) * scale
    sup = _count(text, SUPPLY_PATTERNS) * scale
    gp = _count(text, GROWTH_POS_PATTERNS) * scale
    gn = _count(text, GROWTH_NEG_PATTERNS) * scale
    hk = _count(text, HAWKISH_PATTERNS) * scale
    dv = _count(text, DOVISH_PATTERNS) * scale
    return {
        "fomc_demand_inf": dem,
        "fomc_supply_inf": sup,
        "fomc_demand_share": dem / (dem + sup + 0.25),
        "fomc_growth_sent": gp - gn,
        "fomc_hawkish": hk - dv,
    }


def aggregate_quarterly_narratives(stmts: pd.DataFrame, start_q: str = "2000Q1", end_q: str = "2026Q3") -> pd.DataFrame:
    rows = []
    for _, row in stmts.iterrows():
        scores = score_statement(str(row["Text"]))
        scores["q"] = pd.Period(row["q"], freq="Q")
        rows.append(scores)
    df = pd.DataFrame(rows).groupby("q").mean()
    idx = pd.period_range(start_q, end_q, freq="Q")
    return df.reindex(idx).ffill(limit=1).fillna(0.0)
