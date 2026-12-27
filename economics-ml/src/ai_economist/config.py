from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class PanelConfig:
    start_quarter: str = "2002Q1"
    end_quarter: str = "2026Q3"
    min_train_quarters: int = 36
    gdp_lag_quarters: int = 1
    covid_quarters: tuple = ("2020Q1", "2020Q2", "2020Q3", "2020Q4", "2021Q1")
    lockbox_start: str = "2016Q1"
    nfci_gamma: float = 1.5
    dm_alpha: float = 0.10


FRED_SERIES: List[str] = [
    "GDPC1", "PCEPILFE", "CPIAUCSL", "CUSR0000SAH1", "PPIACO",
    "UNRATE", "ICSA", "FEDFUNDS", "NFCI", "BAA10YM", "WTISPLC",
    "DEXCAUS", "NGDPRSAXDCCAQ", "LRUNTTTTCAM156S", "IRSTCB01CAM156N",
    "DGS2", "PAYEMS", "T10Y2Y", "NASDAQCOM",
]

BOC_SERIES: Dict[str, dict] = {
    "CPI_TRIM": {"chunked": False, "start_year": 2000},
    "CPI_MEDIAN": {"chunked": False, "start_year": 2000},
    "V39079": {"chunked": True, "start_year": 2009},
    "BD.CDN.2YR.DQ.YLD": {"chunked": True, "start_year": 2000},
}

EXTERNAL_URLS: Dict[str, str] = {
    "jk_shocks": "https://raw.githubusercontent.com/marekjarocinski/jkshocks_update_fed/main/shocks_fed_jk_m.csv",
    "bs2023_shocks": "https://kvasilopoulos.github.io/econdata/data/bs2023.csv",
    "fomc_statements": "https://raw.githubusercontent.com/vtasca/fed-statement-scraping/master/communications.csv",
}
