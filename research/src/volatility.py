"""Volatility measures and low/mid/high regime tags, all known at the close of each M5 bar.

Three measures (all in pips or ratios, computed on bid bars):
  atr5     Wilder ATR(14) of the M5 bars: conditions right now.
  sessrng  Average high-low range of the previous 20 overlap sessions: the broader regime.
           Constant through the day, known before the session opens.
  relvol   Mean true range of the last 6 bars (30 min) divided by the average of that
           same quantity at the same New York clock time over the previous 20 days:
           is the market unusually active or quiet for this time of day?

Buckets are terciles, with the cut-offs taken from a TRAILING window of about 60
sessions that ends before the bar being tagged. Nothing from the future, and
nothing from the whole sample, goes into a tag.
"""
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import config as cfg
import data
import indicators as ind

SESSIONS_BACK = 60          # window for the tercile cut-offs
AVG_DAYS = 20               # window for the session-range and time-of-day averages
LABELS = np.array(["low", "mid", "high"])


def _bucket(value: pd.Series, lo: pd.Series, hi: pd.Series) -> np.ndarray:
    b = np.where(value <= lo, 0, np.where(value <= hi, 1, 2))
    out = LABELS[b].astype(object)
    out[(value.isna() | lo.isna() | hi.isna()).to_numpy()] = None
    return out


def _trailing_terciles(session_values: pd.Series, window: int, full_index) -> tuple[pd.Series, pd.Series]:
    """Tercile cut-offs from the previous `window` in-session values, mapped onto every bar."""
    r = session_values.rolling(window, min_periods=window // 2)
    lo, hi = r.quantile(1 / 3).shift(1), r.quantile(2 / 3).shift(1)
    return lo.reindex(full_index).ffill(), hi.reindex(full_index).ffill()


def tags(m5: pd.DataFrame) -> pd.DataFrame:
    idx = m5.index
    sess = data.overlap_mask(idx)
    ny = idx.tz_convert(ZoneInfo("America/New_York"))
    out = pd.DataFrame(index=idx)

    # 1. M5 ATR
    atr5 = ind.atr(m5["bh"], m5["bl"], m5["bc"], 14) / cfg.PIP
    bars_per_session = 48
    lo, hi = _trailing_terciles(atr5[sess], SESSIONS_BACK * bars_per_session, idx)
    out["atr5"], out["atr5_bucket"] = atr5, _bucket(atr5, lo, hi)

    # 2. Average range of the previous overlap sessions (one value per day)
    day = pd.Series(ny.date, index=idx)
    s = m5[sess]
    sday = day[sess]
    rng = (s["bh"].groupby(sday).max() - s["bl"].groupby(sday).min()) / cfg.PIP
    feat = rng.rolling(AVG_DAYS).mean().shift(1)                 # known before today's session
    r = feat.rolling(SESSIONS_BACK, min_periods=SESSIONS_BACK // 2)
    lo_d, hi_d = r.quantile(1 / 3).shift(1), r.quantile(2 / 3).shift(1)
    sessrng = day.map(feat)
    out["sessrng"] = sessrng
    out["sessrng_bucket"] = _bucket(sessrng, day.map(lo_d), day.map(hi_d))

    # 3. Time-of-day relative volatility
    tr6 = ind.true_range(m5["bh"], m5["bl"], m5["bc"]).rolling(6).mean()
    slot = pd.Series(ny.hour * 60 + ny.minute, index=idx)
    usual = tr6.groupby(slot).transform(lambda x: x.rolling(AVG_DAYS, min_periods=AVG_DAYS // 2).mean().shift(1))
    relvol = tr6 / usual
    lo, hi = _trailing_terciles(relvol[sess], SESSIONS_BACK * bars_per_session, idx)
    out["relvol"], out["relvol_bucket"] = relvol, _bucket(relvol, lo, hi)
    return out


def tag_trades(trades: pd.DataFrame, m5: pd.DataFrame, t: pd.DataFrame) -> pd.DataFrame:
    """Attach the tags of the SIGNAL bar (the bar before the entry fill) to each trade."""
    pos = m5.index.get_indexer(trades["entry_time"]) - 1
    return pd.concat([trades.reset_index(drop=True), t.iloc[pos].reset_index(drop=True)], axis=1)
