"""EURGBP 4-hour mean reversion: robustness. Research period. Commission 0.55 pip.

Rule: when the 4-hour close is more than z standard deviations from its n-bar average, fade it at the
next open and hold a fixed number of bars. Checks: holding period, z and n, where the 4-hour bars
start, entries only on weekdays, costs and a financing charge, by year, and EURUSD/GBPUSD for comparison.
"""
import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import indicators as ind
from run_e29_eurusd import h4_bars, nights, st

pd.set_option("display.width", 240)
COMM = {"eurgbp": 0.55, "eurusd": 0.7, "gbpusd": 0.7}


def sig(b, n, z):
    c = b["bc"]
    s = (c - ind.sma(c, n)) / c.rolling(n).std(ddof=0)
    return np.where(s < -z, 1, np.where(s > z, -1, 0))


def run(b, n, z, hold, comm, extra=0.0):
    tr = bt.run(b, sig(b, n, z), np.ones(len(b), dtype=bool), exits=bt.Exits(max_bars=hold), commission_pips=comm)
    tr["pips"] -= extra
    return tr


def show(rows, title):
    print(f"\n=== {title}\n{pd.DataFrame(rows).to_string(index=False)}")


def main():
    m1, _ = data.load_bars("eurgbp", minutes=1)
    utc, c = h4_bars(m1), COMM["eurgbp"]
    show([{"n": n, "z": z, "hold": h, **st(run(utc, n, z, h, c))}
          for n in (10, 20, 30, 50, 100) for z in (1.5, 2.0, 2.5) for h in (12,)], "1. Lookback and threshold (hold 12 bars)")
    show([{"n": n, "z": 2.0, "hold": h, **st(run(utc, n, 2.0, h, c))} for n in (20, 50) for h in (3, 6, 9, 12, 18, 24, 36)],
         "2. Holding period (z = 2)")
    rows = []
    for name, b in [(f"UTC +{k}h", h4_bars(m1, k)) for k in (0, 1, 2, 3)] + [("New York close", h4_bars(m1, ny_aligned=True))]:
        for n, z in ((20, 2.5), (50, 2.0)):
            rows.append({"bars": name, "n": n, "z": z, **st(run(b, n, z, 12, c))})
    show(rows, "3. Where the 4-hour bars start (hold 12 bars)")
    base = run(utc, 50, 2.0, 12, c)
    fin = base.copy(); fin["pips"] -= nights(base) * 0.5
    show([{"costs": "as modelled", **st(base)}, {"costs": "+1 pip per trade", **st(run(utc, 50, 2.0, 12, c, 1.0))},
          {"costs": "+2 pips per trade", **st(run(utc, 50, 2.0, 12, c, 2.0))},
          {"costs": "0.5 pip per night financing, both sides", **st(fin)}], "4. Costs (n 50, z 2, hold 12)")
    print(f"average nights held: {nights(base).mean():.2f}")
    for n, z in ((50, 2.0), (20, 2.5)):
        tr = run(utc, n, z, 12, c)
        g = tr.groupby(tr["entry_time"].dt.year)["pips"]
        print(f"\n=== 5. By year (n {n}, z {z}, hold 12)\n" + pd.DataFrame({"trades": g.size(), "avg": g.mean().round(2), "total": g.sum().round(0)}).T.to_string())
        p = tr["pips"].sort_values(); k = max(1, len(p) // 100)
        print(f"total {p.sum():.0f}; without best 1% {p.iloc[:-k].sum():.0f}; without best 5% {p.iloc[:-5*k].sum():.0f}; largest win {p.max():.0f}; largest loss {p.min():.0f}")
    rows = []
    for pair in ("eurusd", "gbpusd"):
        b, _ = data.load_bars(pair, minutes=240)
        for n, z in ((20, 2.5), (50, 2.0)):
            rows.append({"pair": pair, "n": n, "z": z, **st(run(b, n, z, 12, COMM[pair]))})
    show(rows, "6. Same rule on EURUSD and GBPUSD (UTC bars, hold 12)")


if __name__ == "__main__":
    main()
