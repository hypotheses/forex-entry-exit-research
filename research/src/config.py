"""Project-wide settings. Change values here, not inside the other modules."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"          # Dukascopy M1 CSVs, one per pair/side/year
BARS = ROOT / "data" / "bars"        # built M5 and H1 parquet files

PAIRS = ["eurusd", "gbpusd"]
PIP = 0.0001                          # default pip (pairs not quoted in JPY)


# Index CFDs (Dukascopy names). "Pip" here is the unit results are reported in: 1 index point
# for the Dow and Nasdaq 100, 0.1 point for the S&P 500. No commission; the cost is the spread.
INDICES = {"usa30idxusd": 1.0, "usatechidxusd": 1.0, "usa500idxusd": 0.1}
INDEX_NAMES = {"usa30idxusd": "US30", "usatechidxusd": "NAS100", "usa500idxusd": "SP500"}


def pip(pair: str) -> float:
    """Pip size: 0.01 for pairs quoted in yen, 0.0001 otherwise; see INDICES for index CFDs."""
    if pair.lower() in INDICES:
        return INDICES[pair.lower()]
    return 0.01 if pair.lower().endswith("jpy") else 0.0001


# Round-trip commission of 7 USD per standard lot, expressed in pips of the quote currency.
# Approximate, from typical 2016-2024 exchange rates; confirm on the account.
_COMMISSION_BY_QUOTE = {"usd": 0.7, "gbp": 0.55, "chf": 0.65, "jpy": 0.85, "cad": 0.95, "aud": 1.05, "nzd": 1.15}


def commission_pips(pair: str) -> float:
    if pair.lower() in INDICES:
        return 0.0
    return _COMMISSION_BY_QUOTE[pair.lower()[3:]]


def all_pairs() -> list[str]:
    """Every forex pair that has raw files for both sides."""
    return sorted({f.name.split("-")[0] for f in RAW.glob("*-m1-bid-*.csv")} & {f.name.split("-")[0] for f in RAW.glob("*-m1-ask-*.csv")} - set(INDICES))

# Data split. Everything is developed on the research period. The holdout is
# only for a final check of a finished strategy; load_bars() refuses to return
# it unless asked explicitly.
RESEARCH_START = "2016-01-01"
RESEARCH_END = "2024-12-31"
HOLDOUT_START = "2025-01-01"

# London-New York overlap, defined in local exchange time so that the weeks
# when the two cities are on different daylight-saving rules are handled.
NY_OPEN_HOUR = 8                      # 08:00 New York
LONDON_CLOSE_HOUR = 17                # 17:00 London

# Costs. Spread comes from the data (bid and ask bars). Commission is the
# Pepperstone Razor/cTrader figure, which their own pages quote as 6 or 7 USD
# per standard lot round trip -- the higher one is used. Confirm on the account.
COMMISSION_USD_PER_LOT_RT = 7.0
LOT_UNITS = 100_000
COMMISSION_PIPS_RT = COMMISSION_USD_PER_LOT_RT / LOT_UNITS / PIP   # 0.7 pip
SLIPPAGE_PIPS_PER_SIDE = 0.1
