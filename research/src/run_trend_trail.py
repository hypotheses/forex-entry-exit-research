"""Trend following with no profit target: enter with the trend, exit only on a trailing stop.

The stop trails k x ATR behind the best price since entry (ATR fixed at entry), moved once per bar.
Positions are held overnight and over weekends until stopped. Financing (swap) is NOT modelled.

  S1  5-minute entries in the London-New York overlap: 1-hour EMA(10/40) trend + break of the prior
      10-bar high/low. Trail in multiples of the 1-HOUR ATR(14).
      "overlap only" also closes at session end, for comparison.
  S2  1-hour bars: close breaks the prior 20-bar high/low, in the direction of the 4-hour EMA(10/40)
      trend. Entries in the overlap only, or at any hour. Trail in multiples of the 1-hour ATR.
  S3  4-hour bars: close breaks the prior 20-bar high/low, in the direction of the daily EMA(10/40)
      trend. Trail in multiples of the 4-hour ATR.
Research period only. Results: out/trend_trail.csv
"""
import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import indicators as ind
import run_baseline as rb
from run_entries_h4 import daily_trend

pd.set_option("display.width", 240)


def st(tr):
    if len(tr) < 2:
        return {"trades": len(tr)}
    p = tr["pips"]
    eq = p.cumsum()
    y = p.groupby(tr["entry_time"].dt.year).sum()
    hold = (tr["exit_time"] - tr["entry_time"]).dt.total_seconds() / 3600
    return {"trades": len(p), "win_%": round(100 * (p > 0).mean(), 1), "avg_pips": round(p.mean(), 2),
            "avg_win": round(p[p > 0].mean(), 1), "avg_loss": round(p[p <= 0].mean(), 1),
            "best": round(p.max()), "t_stat": round(p.mean() / (p.std() / np.sqrt(len(p))), 2),
            "total": round(p.sum()), "max_dd": round((eq.cummax() - eq).max()),
            "yrs+": f"{int((y > 0).sum())}/{len(y)}", "median_hold_h": round(hold.median(), 1)}


def breakout(b, n, trend):
    c = b["bc"]
    up = c > ind.highest(b["bh"], n).shift(1)
    dn = c < ind.lowest(b["bl"], n).shift(1)
    return np.where(up & (trend > 0), 1, np.where(dn & (trend < 0), -1, 0))


def main():
    rows = []
    for pair in cfg.PAIRS:
        m5, h1 = data.load_bars(pair)
        h1x, _ = data.load_bars(pair, minutes=60)
        h4x, _ = data.load_bars(pair, minutes=240)
        h4 = data.load_h4(pair)
        every = lambda b: np.ones(len(b), dtype=bool)

        # S1
        sess5 = data.overlap_mask(m5.index)
        sig = rb.signals(m5, h1)
        atr_h1_on_m5 = data.align_h1_to_m5(ind.atr(h1["high"], h1["low"], h1["close"], 14), m5.index)
        for k in (1, 2, 3, 5):
            ex = bt.Exits(max_bars=None, trail_atr=k)
            rows.append({"pair": pair, "system": "S1 5-min entry, 1-hour trend", "hold": "overlap only", "trail": f"{k} x H1 ATR",
                         **st(bt.run(m5, sig, sess5, atr=atr_h1_on_m5, exits=ex))})
            rows.append({"pair": pair, "system": "S1 5-min entry, 1-hour trend", "hold": "until stopped", "trail": f"{k} x H1 ATR",
                         **st(bt.run(m5, sig, every(m5), atr=atr_h1_on_m5, exits=ex, entry_mask=sess5))})

        # S2
        t4 = data.align_h1_to_m5(np.sign(ind.ema(h4["close"], 10) - ind.ema(h4["close"], 40)), h1x.index, 60, 4)
        sig = breakout(h1x, 20, t4)
        atr1 = ind.atr(h1x["bh"], h1x["bl"], h1x["bc"], 14).to_numpy()
        sess60 = data.overlap_mask(h1x.index, 60)
        for k in (2, 3, 5):
            ex = bt.Exits(max_bars=None, trail_atr=k)
            rows.append({"pair": pair, "system": "S2 1-hour breakout, 4-hour trend", "hold": "until stopped, overlap entries", "trail": f"{k} x H1 ATR",
                         **st(bt.run(h1x, sig, every(h1x), atr=atr1, exits=ex, entry_mask=sess60))})
            rows.append({"pair": pair, "system": "S2 1-hour breakout, 4-hour trend", "hold": "until stopped, any hour", "trail": f"{k} x H1 ATR",
                         **st(bt.run(h1x, sig, every(h1x), atr=atr1, exits=ex))})

        # S3
        sig = breakout(h4x, 20, daily_trend(h1, h4x.index))
        atr4 = ind.atr(h4x["bh"], h4x["bl"], h4x["bc"], 14).to_numpy()
        for k in (2, 3, 5):
            rows.append({"pair": pair, "system": "S3 4-hour breakout, daily trend", "hold": "until stopped, any hour", "trail": f"{k} x H4 ATR",
                         **st(bt.run(h4x, sig, every(h4x), atr=atr4, exits=bt.Exits(max_bars=None, trail_atr=k)))})
        print(f"{pair}: median ATR in pips  H1 {np.nanmedian(atr1) / cfg.PIP:.1f}  H4 {np.nanmedian(atr4) / cfg.PIP:.1f}", flush=True)

    r = pd.DataFrame(rows)
    r.to_csv(cfg.ROOT / "out" / "trend_trail.csv", index=False)
    for pair in cfg.PAIRS:
        print(f"\n=== {pair.upper()}\n{r[r.pair == pair].drop(columns='pair').to_string(index=False)}")


if __name__ == "__main__":
    main()
