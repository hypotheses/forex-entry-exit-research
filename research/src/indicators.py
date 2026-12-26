"""Indicators on pandas Series. All use only the current and earlier bars."""
import numpy as np
import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def true_range(h: pd.Series, l: pd.Series, c: pd.Series) -> pd.Series:
    pc = c.shift(1)
    return pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)


def atr(h, l, c, n: int = 14) -> pd.Series:
    """Wilder's average true range."""
    return true_range(h, l, c).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def adx(h, l, c, n: int = 14) -> pd.Series:
    """Wilder's ADX."""
    up, dn = h.diff(), -l.diff()
    plus_dm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=h.index)
    minus_dm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=h.index)
    w = dict(alpha=1 / n, adjust=False, min_periods=n)
    tr = true_range(h, l, c).ewm(**w).mean()
    plus_di = 100 * plus_dm.ewm(**w).mean() / tr
    minus_di = 100 * minus_dm.ewm(**w).mean() / tr
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di)
    return dx.ewm(**w).mean()


def highest(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).max()


def lowest(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).min()


def rsi(c: pd.Series, n: int = 14) -> pd.Series:
    """Wilder's RSI."""
    d = c.diff()
    w = dict(alpha=1 / n, adjust=False, min_periods=n)
    up, dn = d.clip(lower=0).ewm(**w).mean(), (-d.clip(upper=0)).ewm(**w).mean()
    return 100 - 100 / (1 + up / dn)


def stochastic(h, l, c, length: int, smooth1: int, smooth2: int):
    """Slow %K and %D: fast %K smoothed twice with simple averages."""
    ll, hh = lowest(l, length), highest(h, length)
    fast_k = 100 * (c - ll) / (hh - ll).replace(0, np.nan)
    slow_k = sma(fast_k, smooth1)
    return slow_k, sma(slow_k, smooth2)


def cci(h, l, c, n: int = 14) -> pd.Series:
    tp = (h + l + c).to_numpy()
    out = np.full(len(tp), np.nan)
    win = np.lib.stride_tricks.sliding_window_view(tp, n)
    mean = win.mean(axis=1)
    mad = np.abs(win - mean[:, None]).mean(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        out[n - 1:] = (tp[n - 1:] - mean) / (0.015 * mad)
    return pd.Series(out, index=c.index)


def ultimate_osc(h, l, c, a: int = 7, b: int = 14, d: int = 28) -> pd.Series:
    pc = c.shift(1)
    bp = c - np.minimum(l, pc)
    tr = np.maximum(h, pc) - np.minimum(l, pc)
    avg = lambda n: bp.rolling(n).sum() / tr.rolling(n).sum()
    return 100 * (4 * avg(a) + 2 * avg(b) + avg(d)) / 7


def crosses_over(a: pd.Series, b) -> pd.Series:
    b1 = b.shift(1) if isinstance(b, pd.Series) else b
    return (a > b) & (a.shift(1) <= b1)


def crosses_under(a: pd.Series, b) -> pd.Series:
    b1 = b.shift(1) if isinstance(b, pd.Series) else b
    return (a < b) & (a.shift(1) >= b1)
