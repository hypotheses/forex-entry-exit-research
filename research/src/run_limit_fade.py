"""Fading moves with LIMIT orders, London-New York overlap, research period.

Levels are set from completed 5-minute bid bars and refreshed every 5 minutes; fills and exits are
simulated on 1-minute bid/ask bars (see limit_sim.py). mid = SMA(20), a = ATR(14) of the 5-minute bars.

  F1 band fade      buy limit at mid - k*a, sell limit at mid + k*a
  F2 step fade      buy limit at close - k*a, sell limit at close + k*a
  F3 range fade     buy limit at the lowest low, sell limit at the highest high, of the last 20 bars
Filters: none / only in the direction of the 1-hour EMA(10/40) trend (buy dips in an uptrend) /
only when the 1-hour ADX(14) is below 20.
Exits: 60 minutes; session end; or target at mid with a 3*a stop and a 60-minute limit.

Usage: python src/run_limit_fade.py [pair ...]     Results: out/limit_fade_<pairs>.csv
"""
import sys

import numpy as np
import pandas as pd

import config as cfg
import data
import indicators as ind
from limit_sim import run_limit
from run_all_entries import h1_trend

pd.set_option("display.width", 240)
pd.set_option("display.max_rows", 500)
COMMISSION = {"eurusd": 0.7, "gbpusd": 0.7, "eurgbp": 0.55}     # 7 USD per lot, in pips of the quote currency


def to_m1(m5_index, m1_index, **cols):
    """Give each 1-minute bar the values of the last 5-minute bar that had closed by its open."""
    right = pd.DataFrame({"t": m5_index + pd.Timedelta(minutes=5), **cols}).dropna(subset=["t"])
    left = pd.DataFrame({"t": m1_index})
    out = pd.merge_asof(left, right, on="t", direction="backward")
    return {k: out[k].to_numpy() for k in cols}


def st(tr):
    if len(tr) < 2:
        return {"trades": len(tr)}
    p = tr["pips"]
    y = p.groupby(tr["entry_time"].dt.year).sum()
    eq = p.cumsum()
    return {"trades": len(p), "win_%": round(100 * (p > 0).mean(), 1), "avg_pips": round(p.mean(), 2),
            "t_stat": round(p.mean() / (p.std() / np.sqrt(len(p))), 2),
            "pf": round(p[p > 0].sum() / -p[p < 0].sum(), 2), "long_avg": round(p[tr.side > 0].mean(), 2),
            "short_avg": round(p[tr.side < 0].mean(), 2), "yrs+": f"{int((y > 0).sum())}/{len(y)}",
            "total": round(p.sum()), "max_dd": round((eq.cummax() - eq).max())}


def main(pairs):
    rows = []
    for pair in pairs:
        m5, h1 = data.load_bars(pair)
        m1, _ = data.load_bars(pair, minutes=1)
        m1 = m1[data.overlap_mask(m1.index, 1)]
        C, H, L = m5["bc"], m5["bh"], m5["bl"]
        mid, a = ind.sma(C, 20), ind.atr(H, L, C, 14)
        trend = h1_trend(m5, h1)
        adx1 = data.align_h1_to_m5(ind.adx(h1["high"], h1["low"], h1["close"], 14), m5.index)
        f = to_m1(m5.index, m1.index, C=C.to_numpy(), mid=mid.to_numpy(), a=a.to_numpy(), trend=trend, adx=adx1,
                  lo=ind.lowest(L, 20).to_numpy(), hi=ind.highest(H, 20).to_numpy())
        Cc, md, at = f["C"], f["mid"], f["a"]
        print(f"{pair}: session minutes {len(m1):,}, median 5-min ATR {np.nanmedian(at) / cfg.PIP:.1f} pips, "
              f"median spread {((m1.ac - m1.bc) / cfg.PIP).median():.2f}", flush=True)

        levels = {}
        for k in (1.5, 2.5):
            levels[f"F1 band fade, {k} ATR from mid"] = (md - k * at, md + k * at)
        for k in (1, 2, 3):
            levels[f"F2 step fade, {k} ATR from close"] = (Cc - k * at, Cc + k * at)
        levels["F3 range fade, 20-bar low/high"] = (f["lo"], f["hi"])
        filters = {"none": (True, True), "with H1 trend": (f["trend"] > 0, f["trend"] < 0),
                   "H1 ADX < 20": (f["adx"] < 20, f["adx"] < 20)}
        exits = {"60 minutes": dict(max_min=60), "session end": dict(),
                 "target mid, 3 ATR stop, 60 min": dict(tgt_long=md, tgt_short=md, stop_dist=3 * at, max_min=60)}
        for ln, (b, s) in levels.items():
            b = np.where(b < Cc, b, np.nan)          # keep it a true limit: below the market for buys
            s = np.where(s > Cc, s, np.nan)
            for fn, (okl, oks) in filters.items():
                bb, ss = np.where(okl, b, np.nan), np.where(oks, s, np.nan)
                for en, kw in exits.items():
                    tr = run_limit(m1, bb, ss, commission=COMMISSION[pair], **kw)
                    rows.append({"pair": pair, "levels": ln, "filter": fn, "exit": en, **st(tr)})
        # sensitivity of the best-known style to the fill assumption
        b, s = np.where(md - 2.5 * at < Cc, md - 2.5 * at, np.nan), np.where(md + 2.5 * at > Cc, md + 2.5 * at, np.nan)
        for thr in (0.0, 0.2, 0.5):
            tr = run_limit(m1, b, s, commission=COMMISSION[pair], through=thr, max_min=60)
            rows.append({"pair": pair, "levels": f"F1 2.5 ATR, fill only {thr} pip through", "filter": "none",
                         "exit": "60 minutes", **st(tr)})

    r = pd.DataFrame(rows)
    r.to_csv(cfg.ROOT / "out" / f"limit_fade_{'_'.join(pairs)}.csv", index=False)
    ok = r[r.trades >= 100]
    print(f"\ncombinations with at least 100 trades: {len(ok)}; t > 2: {(ok.t_stat > 2).sum()}; "
          f"t < -2: {(ok.t_stat < -2).sum()}; positive: {(ok.avg_pips > 0).sum()}")
    for pair in pairs:
        print(f"\n=== {pair.upper()}\n{r[r.pair == pair].drop(columns='pair').to_string(index=False)}")


if __name__ == "__main__":
    main(sys.argv[1:] or cfg.PAIRS)
