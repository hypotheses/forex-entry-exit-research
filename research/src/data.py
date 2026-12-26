"""Build and load M5 and H1 bars from the raw Dukascopy M1 bid/ask files.

Run `python src/data.py` once after downloading to build the parquet files.

Bar timestamps are the bar OPEN time in UTC. Signals are meant to be computed
on bid bars, because cTrader charts (and therefore a cBot's bars) are bid-based.
Ask bars are kept so that fills can pay the real spread.
"""
import sys
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import config as cfg

OHLC = {"open": "first", "high": "max", "low": "min", "close": "last"}


def _load_m1(pair: str, side: str) -> pd.DataFrame:
    files = sorted(cfg.RAW.glob(f"{pair}-m1-{side}-*.csv"))
    if not files:
        raise FileNotFoundError(f"no raw files for {pair} {side} in {cfg.RAW}")
    df = pd.concat((pd.read_csv(f) for f in files), ignore_index=True)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.drop_duplicates("timestamp").set_index("timestamp").sort_index()
    return df[["open", "high", "low", "close"]]


def _resample(m1: pd.DataFrame, rule: str) -> pd.DataFrame:
    return m1.resample(rule, label="left", closed="left").agg(OHLC).dropna()


def build(pair: str) -> None:
    bid, ask = _load_m1(pair, "bid"), _load_m1(pair, "ask")
    idx = bid.index.intersection(ask.index)
    bid, ask = bid.loc[idx], ask.loc[idx]

    # Dukascopy pads closed-market time (Sundays before the open, some holidays) with flat
    # bars at the last price. Drop every clock hour in which the bid never moved.
    hour = idx.floor("h")
    dead = ((bid["high"] == bid["low"]).groupby(hour).transform("all")
            & (bid["close"].groupby(hour).transform("nunique") == 1)).to_numpy()
    print(f"{pair}: dropped {int(dead.sum()):,} flat filler minutes ({100 * dead.mean():.1f}%)")
    bid, ask, idx = bid[~dead], ask[~dead], idx[~dead]

    cfg.BARS.mkdir(parents=True, exist_ok=True)
    for minutes in (1, 5, 15, 60, 240):
        m = _resample(bid, f"{minutes}min").add_prefix("b").join(_resample(ask, f"{minutes}min").add_prefix("a"))
        m.columns = ["bo", "bh", "bl", "bc", "ao", "ah", "al", "ac"]
        m.to_parquet(cfg.BARS / f"{pair}-m{minutes}.parquet")
        if minutes == 5:
            m5 = m
    h1 = _resample(bid, "1h")
    _resample(bid, "4h").to_parquet(cfg.BARS / f"{pair}-h4.parquet")     # 4-hour bars on UTC boundaries
    h1.to_parquet(cfg.BARS / f"{pair}-h1.parquet")
    spread = (m5["ac"] - m5["bc"]) / cfg.pip(pair)
    print(f"{pair}: M1 {len(idx):,}  M5 {len(m5):,}  H1 {len(h1):,}  "
          f"{m5.index[0]:%Y-%m-%d} to {m5.index[-1]:%Y-%m-%d}  "
          f"median spread {spread.median():.2f} pips")


def load_bars(pair: str, include_holdout: bool = False, minutes: int = 5):
    """Return (execution bars of `minutes` length, h1). The holdout period is cut off unless explicitly requested."""
    m5 = pd.read_parquet(cfg.BARS / f"{pair}-m{minutes}.parquet")
    h1 = pd.read_parquet(cfg.BARS / f"{pair}-h1.parquet")
    lo = pd.Timestamp(cfg.RESEARCH_START, tz="UTC")
    hi = None if include_holdout else pd.Timestamp(cfg.HOLDOUT_START, tz="UTC")
    cut = lambda d: d[(d.index >= lo) & ((d.index < hi) if hi is not None else True)]
    return cut(m5), cut(h1)


def overlap_mask(index: pd.DatetimeIndex, bar_minutes: int = 5) -> np.ndarray:
    """True for bars that lie wholly inside the London-New York overlap.

    A bar qualifies when it opens at or after 08:00 New York time and closes at
    or before 17:00 London time, Monday to Friday. Normally that is 4 hours
    (13:00-17:00 UTC in winter, 12:00-16:00 UTC in summer); it is 5 hours in the
    few weeks each spring and autumn when only one of the two has changed clocks.
    """
    ny = index.tz_convert(ZoneInfo("America/New_York"))
    ldn = index.tz_convert(ZoneInfo("Europe/London"))
    ny_open_min = ny.hour * 60 + ny.minute
    ldn_open_min = ldn.hour * 60 + ldn.minute
    # New York has opened (and it is still the New York morning/early afternoon)
    after_ny_open = (ny_open_min >= cfg.NY_OPEN_HOUR * 60) & (ny_open_min < 17 * 60)
    # London has not closed: the bar must end by 17:00 London, and London's day has started
    before_ldn_close = (ldn_open_min + bar_minutes <= cfg.LONDON_CLOSE_HOUR * 60) & (ldn_open_min >= 8 * 60)
    weekday = ny.dayofweek < 5
    return np.asarray(after_ny_open & before_ldn_close & weekday)


def load_h4(pair: str, include_holdout: bool = False) -> pd.DataFrame:
    h4 = pd.read_parquet(cfg.BARS / f"{pair}-h4.parquet")
    lo = pd.Timestamp(cfg.RESEARCH_START, tz="UTC")
    h4 = h4[h4.index >= lo]
    return h4 if include_holdout else h4[h4.index < pd.Timestamp(cfg.HOLDOUT_START, tz="UTC")]


def align_h1_to_m5(h1_feature: pd.Series, m5_index: pd.DatetimeIndex, bar_minutes: int = 5,
                   higher_hours: int = 1) -> np.ndarray:
    """Value of an H1 feature that is known at the CLOSE of each M5 bar.

    An H1 bar opened at T is complete at T+1h. An M5 bar opened at t closes at
    t+5m. Only H1 bars with T+1h <= t+5m are used, so there is no look-ahead.
    """
    feat = h1_feature.copy()
    feat.index = feat.index + pd.Timedelta(hours=higher_hours)
    left = pd.DataFrame({"t": m5_index + pd.Timedelta(minutes=bar_minutes)})
    right = pd.DataFrame({"t": feat.index, "v": feat.values})
    return pd.merge_asof(left, right, on="t", direction="backward")["v"].to_numpy()


if __name__ == "__main__":
    for p in (sys.argv[1:] or cfg.PAIRS):
        build(p)
