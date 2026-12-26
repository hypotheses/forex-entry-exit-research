"""The book's entries (index.html) as M5 signals, with the book's default parameters.

Each function takes a context `x` and returns a dict with any of:
  sig        +1 / -1 / 0 array: market order at the next bar's open
  buy_stop   price array (NaN = none): buy stop live for the next bar
  sell_stop  likewise
  max_per_day, serial_wait   passed through to the backtester

Adaptations to 5-minute forex bars are listed in NOTES. "Day" means the forex
trading day, which rolls at 17:00 New York. Times are New York clock times.
"""
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import config as cfg
import indicators as ind

PIP = cfg.PIP
NAN = np.nan


class Ctx:
    def __init__(self, m5: pd.DataFrame, bar_minutes: int = 5):
        self.O, self.H, self.L, self.C = m5["bo"], m5["bh"], m5["bl"], m5["bc"]
        idx = m5.index
        ny = idx.tz_convert(ZoneInfo("America/New_York"))
        close_ny = (idx + pd.Timedelta(minutes=bar_minutes)).tz_convert(ZoneInfo("America/New_York"))
        self.t935 = {1: 935, 5: 935, 15: 930, 60: 1000}.get(bar_minutes, -1)   # nearest bar close to 9:35
        self.hhmm = pd.Series(close_ny.hour * 100 + close_ny.minute, index=idx)   # bar CLOSE time
        self.dow = pd.Series(ny.dayofweek, index=idx)                             # Mon=0 .. Fri=4
        self.month = pd.Series(ny.month, index=idx)
        day = pd.Series((ny + pd.Timedelta(hours=7)).date, index=idx)             # 17:00 NY roll
        self.day = day
        g = m5.groupby(day)
        d = pd.DataFrame({"o": g["bo"].first(), "h": g["bh"].max(), "l": g["bl"].min(), "c": g["bc"].last()})
        d["rng"] = d["h"] - d["l"]
        d["tr"] = ind.true_range(d["h"], d["l"], d["c"])
        m = lambda s: day.map(s)
        self.pdh, self.pdl, self.pdc = m(d["h"].shift(1)), m(d["l"].shift(1)), m(d["c"].shift(1))
        self.prng, self.prng2 = m(d["rng"].shift(1)), m(d["rng"].shift(2))
        self.avg_tr10 = m(d["tr"].rolling(10).mean().shift(1))
        self.day_open = m(d["o"])
        self.day_low = self.L.groupby(day).cummin()          # today's low so far


def _sig(long, short):
    return {"sig": np.where(long, 1, np.where(short, -1, 0))}


def _stops(buy, sell, **kw):
    return {"buy_stop": np.asarray(buy, dtype=float), "sell_stop": np.asarray(sell, dtype=float), **kw}


def _where(cond, s):
    return np.where(cond, s, NAN)


def e01(x):
    return _sig(x.C > x.C.shift(1), x.C < x.C.shift(1))


def e02(x):
    fri = x.dow == 4
    return _sig(fri & (x.C >= ind.highest(x.C, 25)), fri & (x.C <= ind.lowest(x.C, 25)))


def e03(x):
    s, l = ind.sma(x.C, 5), ind.sma(x.C, 10)
    return _sig(ind.crosses_under(s, l) & (x.C < s), ind.crosses_over(s, l) & (x.C > s))


def e04(x):
    ok = ind.adx(x.H, x.L, x.C, 15) < 20
    return _stops(_where(ok, ind.highest(x.H, 10)), _where(ok, ind.lowest(x.L, 10)))


def e05(x):
    a = ind.atr(x.H, x.L, x.C, 15)
    return _stops(x.C + a, x.C - a)


def e06(x):
    a = ind.adx(x.H, x.L, x.C, 14)
    ok = (a > 20) & (a < 30)
    r = x.C.rolling(25)
    return _sig(ok & (x.C > r.quantile(0.75)), ok & (x.C < r.quantile(0.25)))


def _e07_ok(x):
    return (x.hhmm >= 945) & (x.hhmm <= 1045) & (ind.adx(x.H, x.L, x.C, 10) >= 20)


def e07(x, extra=True):
    ok = _e07_ok(x) & extra
    return _stops(_where(ok, x.pdh + PIP), _where(ok, x.pdl - PIP), max_per_day=1)


def e08(x):
    return e07(x, extra=x.prng > x.prng2)


def e09(x, long_extra=True, short_extra=True):
    t = x.hhmm == x.t935
    return _stops(_where(t & (x.dow == 2) & long_extra, x.pdh), _where(t & (x.dow == 3) & short_extra, x.pdl))


def e10(x):
    return e09(x, x.C > x.C.shift(10), x.C < x.C.shift(10))


def e11(x):
    return _stops(_where(x.dow != 2, x.pdh), _where(x.dow != 3, x.pdl))


def e12(x):
    r, a = ind.rsi(x.C, 5), ind.sma(x.C, 5)
    return _sig((r < 80) & (x.C > a), (r > 20) & (x.C < a))


def e13(x):
    f, s = ind.sma(x.C, 10), ind.sma(x.C, 20)
    return _sig(ind.crosses_over(f, s) & (x.C < x.L.shift(1) + 3 * PIP),
                ind.crosses_under(f, s) & (x.C > x.H.shift(1) - 3 * PIP))


def _split_week(x, days):
    d = x.dow.isin(days)
    return _sig(d & (x.H >= ind.highest(x.H, 15)) & (x.C >= ind.highest(x.C, 15)),
                d & (x.L <= ind.lowest(x.L, 15)) & (x.C <= ind.lowest(x.C, 15)))


def e14(x):
    return _split_week(x, [1, 2, 3])


def e15(x):
    return _split_week(x, [4, 0])


def e16(x):
    return {**_sig(x.C <= ind.lowest(x.C, 15), x.C >= ind.highest(x.C, 15)), "serial_wait": (5, 20)}


def e17(x):
    H, L = x.H, x.L
    return _sig((H.shift(3) < L) & (L < H.shift(1)) & (H < H.shift(2)) & (H.shift(1) < H.shift(2)),
                (L.shift(3) > H) & (H > L.shift(1)) & (L > L.shift(2)) & (L.shift(1) > L.shift(2)))


def e18(x):
    ll, hh = np.minimum(x.L, x.L.shift(1)), np.maximum(x.H, x.H.shift(1))
    p = (x.C - ll) / (hh - ll + 1e-6)
    return _sig(p <= 0.5, p > 0.5)


def e19(x):
    f, s = ind.ema(x.C, 10), ind.ema(x.C, 40)
    return _stops(_where(ind.crosses_over(f, s), x.H), _where(ind.crosses_under(f, s), x.L))


def e20(x):
    ok = x.hhmm < 1300
    return _stops(_where(ok, x.day_open + 0.1 * x.avg_tr10), _where(ok, x.day_open - 0.1 * x.avg_tr10))


def e21(x):
    tri = ind.sma(ind.sma(x.day_low, 6), 6)             # triangular average, length 10
    return _stops(_where(tri >= x.L.shift(12), x.C), x.day_low)


def e22(x):
    return _stops(_where(x.day_open >= x.pdc, x.day_open), x.day_low)


def e23(x):
    k, d = ind.stochastic(x.H, x.L, x.C, 8, 23, 22)
    return _sig(ind.crosses_over(k, d), ind.crosses_under(k, d))


def _bands(x, lower, upper):
    return _sig(ind.crosses_over(x.C, lower) & (x.C > x.C.shift(10)),
                ind.crosses_under(x.C, upper) & (x.C < x.C.shift(10)))


def e25(x):
    m, sd = ind.sma(x.C, 20), x.C.rolling(20).std(ddof=0)
    return _bands(x, m - 2 * sd, m + 2 * sd)


def e26(x):
    m, a = ind.sma(x.C, 20), ind.atr(x.H, x.L, x.C, 20)
    return _bands(x, m - 2 * a, m + 2 * a)


def e27(x):
    ok, r = ind.adx(x.H, x.L, x.C, 14) > 25, ind.rsi(x.C, 14)
    return _sig(ok & (r < 50) & (x.C < x.C.shift(20)) & (x.C > x.C.shift(10)),
                ok & (r > 50) & (x.C > x.C.shift(20)) & (x.C < x.C.shift(10)))


def e28(x):
    ok = ind.adx(x.H, x.L, x.C, 14) > 20
    return _sig(ok & (x.C > x.C.shift(20)), ok & (x.C < x.C.shift(20)))


def e29(x):
    O, H, L, C = x.O, x.H, x.L, x.C
    return _sig((O.shift(1) > H) & (O > C.shift(1)) & (C.shift(1) > L.shift(1)) & (L.shift(1) > C),
                (O.shift(1) < L) & (O < C.shift(1)) & (C.shift(1) < H.shift(1)) & (H.shift(1) < C))


def e30(x):
    H, L, C = x.H, x.L, x.C
    return _sig((L.shift(3) > H) & (H > L.shift(1)) & (L.shift(1) > L.shift(2)) & (C > C.shift(1)),
                (H.shift(3) < L) & (L < H.shift(1)) & (H.shift(1) < H.shift(2)) & (C < C.shift(1)))


def e31(x):
    C = x.C
    return _sig((C.shift(1) > C.shift(3)) & (C > C.shift(2)) & (C.shift(2) > C.shift(1)),
                (C.shift(1) < C.shift(3)) & (C < C.shift(2)) & (C.shift(2) < C.shift(1)))


def e32(x):
    setup = (x.H.shift(2) > x.H.shift(1)) & (x.L.shift(2) < x.L.shift(1))
    return _sig(setup & (x.C > x.H.shift(2)), setup & (x.C < x.L.shift(2)))


def e33(x):
    c1, c2, c3, c4, c5 = (x.C.shift(k) for k in (1, 2, 3, 4, 5))
    return _sig((c1 < c2) & (c2 < c5) & (c5 < c3) & (c3 < c4), (c1 > c2) & (c2 > c5) & (c5 > c3) & (c3 > c4))


def e34(x):
    d = 2 * ind.true_range(x.H, x.L, x.C).rolling(3).mean()
    return _stops(_where(x.C < x.C.shift(10), x.C + d), _where(x.C > x.C.shift(10), x.C - d))


def e35(x):
    a = ind.sma(ind.cci(x.H, x.L, x.C, 14), 9)
    return _sig(a <= -100, a >= 100)


def e36(x):
    O, H, L, C = x.O, x.H, x.L, x.C
    bull = ((C > O) & (O - L > C - O) & (H > H.shift(1))).rolling(10).sum()
    bear = ((C < O) & (H - O > O - C) & (L < L.shift(1))).rolling(10).sum()
    return _sig((bull > bear) & (bull > 5), (bull < bear) & (bear > 5))


def e37(x):
    C = x.C
    return _sig((C > ind.highest(x.H, 10).shift(1)) & (C > C.shift(1)) & (C > C.shift(3)) & (C.shift(1) > C.shift(2)),
                (C < ind.lowest(x.L, 10).shift(1)) & (C < C.shift(1)) & (C < C.shift(3)) & (C.shift(1) < C.shift(2)))


def e38(x):
    mid = (x.H + x.L) / 2
    ao = ind.sma(mid, 5) - ind.sma(mid, 7)
    p = (x.C - x.L) / (x.H - x.L + 1e-6)
    rising, falling = ao.shift(1) > ao.shift(2), ao.shift(1) < ao.shift(2)
    return _sig(falling & (x.L < x.L.shift(1)) & (p > 0.5), rising & (x.H > x.H.shift(1)) & (p < 0.5))


def e39(x):
    p = (x.C - x.L) / (x.H - x.L + 1e-6)
    return _sig((x.month <= 6) & (x.C >= ind.highest(x.C, 10)) & (p < 0.5),
                (x.month > 6) & (x.C <= ind.lowest(x.C, 10)) & (p > 0.5))


def e41(x):
    ok = x.prng < x.prng2
    return _sig(ok & (x.C >= ind.highest(x.C, 25)), ok & (x.C <= ind.lowest(x.C, 25)))


def b1(x):
    u = ind.ultimate_osc(x.H, x.L, x.C)
    return _sig(u <= ind.lowest(u, 10), u >= ind.highest(u, 10))


def b2(x):
    return _sig(x.dow == 4, x.dow == 0)


ENTRIES = {
    "1 Go with the flow": e01, "2 Everyone loves Friday": e02, "3 Books can be great": e03,
    "4 Breakout with a twist": e04, "5 ATR based breakout": e05, "6 Percent ranker": e06,
    "7 Intraday breakout": e07, "8 Intraday breakout, expanding range": e08,
    "9 Day of week": e09, "10 Enhanced day of week": e10, "11 Not day of week": e11,
    "12 RSI trigger": e12, "13 MA cross with a twist": e13, "14 Split week 1": e14,
    "15 Split week 2": e15, "16 Serial correlation": e16, "17 Back in style": e17,
    "18 Where you at?": e18, "19 Exponentially better": e19, "20 Range breakout": e20,
    "21 Asymmetric triple": e21, "22 Asymmetric again": e22, "23 Stochastic cross": e23,
    "25 Classic Bollinger": e25, "26 Classic Keltner": e26, "27 Three amigos": e27,
    "28 Two amigos": e28, "29 Pitter patter": e29, "30 Pitter patter 2": e30,
    "31 Closing pattern only": e31, "32 Quick pullback": e32, "33 Closing pattern only II": e33,
    "34 Breakdown dead ahead": e34, "35 CCI": e35, "36 Big tail bars": e36,
    "37 New high, consecutive highs": e37, "38 Awesome oscillator": e38, "39 Second verse": e39,
    "41 Filtered entry": e41, "B1 The Ultimate": b1, "B2 Day of week, with a twist": b2,
}

NOT_RUN = {
    "24 Show me the money (flow)": "needs volume, which was not downloaded with the price data",
    "40 It's about time!": "its entry times (03:00, 09:00, 21:30) fall outside the London-New York overlap",
}

NOTES = {
    "1": "Only the 'enter when flat' half; the reverse-on-open-loss rule is replaced by the common exit.",
    "2": "Applied to every Friday 5-minute bar, not only the daily close.",
    "7": "Offset set to 1 pip. Window 9:45-10:45 New York, one entry per day.",
    "13": "Threshold XX set to 3 pips (the book's 3 is in price units of a futures contract).",
    "14": "The $2,500 ATR ceiling never binds on 5-minute forex bars, so it has no effect.",
    "15": "Same as 14.",
    "20": "'Before 13:00' is always true inside the overlap.",
    "38": "Lookbacks set to 1 and 2 bars; the printed defaults (1 and 1) can never trigger.",
    "B2": "Long on Fridays, short on Mondays inside the overlap; the equity-based on/off switch is not modelled.",
}
