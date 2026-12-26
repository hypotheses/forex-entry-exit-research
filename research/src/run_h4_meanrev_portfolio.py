"""4-hour mean reversion on EURUSD, GBPUSD and EURGBP as one portfolio. Research period only.

Entry: 4-hour close more than z standard deviations from its n-bar average -> fade at the next open.
Two entry settings fixed in advance from the earlier test: (n 50, z 2.0) and (n 20, z 2.5).
Factors varied, every combination reported:
  stop    none, or 2 / 3 / 4 / 6 x ATR(14, 4-hour) from entry
  filter  none | with the daily EMA(10/40) trend only | 4-hour ADX(14) below 25 | skip when |z| > 3.5
  exit    after 12 bars | when the close is back at the average (at most 24 bars)
Results are in R = profit divided by the 4-hour ATR at entry, so the three pairs are sized to equal risk.
Costs: spread from data, commission, slippage, and 0.5 pip per night financing against every trade.
Results: out/h4_meanrev_portfolio.csv
"""
import itertools
import sys

import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import indicators as ind
from run_e29_eurusd import nights
from run_entries_h4 import daily_trend

pd.set_option("display.width", 240)
pd.set_option("display.max_rows", 300)
PAIRS = {p: cfg.commission_pips(p) for p in (sys.argv[1:] or ["eurusd", "gbpusd", "eurgbp"])}
TAG = "" if len(PAIRS) == 3 else f"_{len(PAIRS)}pairs"
ENTRY = {"n50 z2.0": (50, 2.0), "n20 z2.5": (20, 2.5)}
STOPS = {"none": None, "2 ATR": 2, "3 ATR": 3, "4 ATR": 4, "6 ATR": 6}
FILTERS = ("none", "with daily trend", "ADX < 25", "skip |z| > 3.5")
EXITS = ("12 bars", "back at average")


def prep(pair):
    b, h1 = data.load_bars(pair, minutes=240)
    c = b["bc"]
    d = {"pip": cfg.pip(pair), "bars": b, "atr": ind.atr(b["bh"], b["bl"], c, 14).to_numpy(), "trend": daily_trend(h1, b.index),
         "adx": ind.adx(b["bh"], b["bl"], c, 14).to_numpy(), "z": {}}
    for name, (n, _) in ENTRY.items():
        d["z"][name] = ((c - ind.sma(c, n)) / c.rolling(n).std(ddof=0)).to_numpy()
    d["pos"] = pd.Series(np.arange(len(b)), index=b.index)
    return d


def trades(d, comm, entry, stop, filt, exit_):
    z, zt = d["z"][entry], ENTRY[entry][1]
    lg, sh = z < -zt, z > zt
    if filt == "with daily trend":
        lg, sh = lg & (d["trend"] > 0), sh & (d["trend"] < 0)
    elif filt == "ADX < 25":
        lg, sh = lg & (d["adx"] < 25), sh & (d["adx"] < 25)
    elif filt == "skip |z| > 3.5":
        lg, sh = lg & (z > -3.5), sh & (z < 3.5)
    sig = np.where(lg, 1, np.where(sh, -1, 0))
    kw = dict(exit_long=z >= 0, exit_short=z <= 0) if exit_ == "back at average" else {}
    ex = bt.Exits(max_bars=12 if exit_ == "12 bars" else 24, stop_atr=STOPS[stop])
    tr = bt.run(d["bars"], sig, np.ones(len(z), dtype=bool), atr=d["atr"], exits=ex, commission_pips=comm, pip=d["pip"], **kw)
    if tr.empty:
        return tr
    tr["pips"] -= 0.5 * nights(tr)
    a = d["atr"][d["pos"].reindex(tr["entry_time"]).to_numpy() - 1]
    tr["R"] = tr["pips"] * d["pip"] / a
    return tr


def port_stats(tr):
    tr = tr.sort_values("exit_time")
    r = tr["R"]
    m = r.groupby(tr["exit_time"].dt.to_period("M")).sum()
    m = m.reindex(pd.period_range("2016-01", "2024-12", freq="M"), fill_value=0.0)
    y = r.groupby(tr["exit_time"].dt.year).sum()
    eq = r.cumsum()
    return {"trades": len(r), "win_%": round(100 * (r > 0).mean(), 1), "avg_R": round(r.mean(), 3),
            "avg_pips": round(tr["pips"].mean(), 2), "t_stat": round(r.mean() / (r.std() / np.sqrt(len(r))), 2),
            "total_R": round(r.sum(), 1), "R_per_year": round(r.sum() / 9, 1), "max_dd_R": round((eq.cummax() - eq).max(), 1),
            "sharpe": round(m.mean() / m.std() * np.sqrt(12), 2), "worst_R": round(r.min(), 1), "yrs+": f"{int((y > 0).sum())}/9"}


def main():
    D = {p: prep(p) for p in PAIRS}
    rows, keep = [], {}
    for entry, stop, filt, exit_ in itertools.product(ENTRY, STOPS, FILTERS, EXITS):
        parts = {p: trades(D[p], c, entry, stop, filt, exit_) for p, c in PAIRS.items()}
        allt = pd.concat(parts.values(), keys=parts.keys(), names=["pair"]).reset_index(level=0)
        key = (entry, stop, filt, exit_)
        keep[key] = allt
        rows.append({"entry": entry, "stop": stop, "filter": filt, "exit": exit_, **port_stats(allt),
                     **{f"{p}_R": round(t["R"].sum(), 1) if len(t) else 0.0 for p, t in parts.items()}})
    r = pd.DataFrame(rows)
    r.to_csv(cfg.ROOT / "out" / f"h4_meanrev_portfolio{TAG}.csv", index=False)
    print(f"configurations: {len(r)}; positive total: {(r.total_R > 0).sum()}; t > 2: {(r.t_stat > 2).sum()}; "
          f"Sharpe > 0.5: {(r.sharpe > 0.5).sum()}; median Sharpe {r.sharpe.median():.2f}")
    for f in ("entry", "stop", "filter", "exit"):
        g = r.groupby(f, sort=False)
        print(f"\n--- effect of {f} (average over all other settings)")
        print(pd.DataFrame({"trades": g.trades.mean().round(0), "avg_R": g.avg_R.mean().round(3), "R_per_year": g.R_per_year.mean().round(1),
                            "max_dd_R": g.max_dd_R.mean().round(1), "sharpe": g.sharpe.mean().round(2), "worst_R": g.worst_R.mean().round(1),
                            "share_positive": (g.total_R.apply(lambda s: (s > 0).mean()) * 100).round(0)}).to_string())
    print("\n--- all configurations with exit after 12 bars and the n50 z2.0 entry")
    print(r[(r.exit == "12 bars") & (r.entry == "n50 z2.0")].drop(columns=["entry", "exit"]).to_string(index=False))
    print("\n--- top 8 and bottom 4 by Sharpe")
    s = r.sort_values("sharpe", ascending=False)
    print(pd.concat([s.head(8), s.tail(4)]).to_string(index=False))

    for label, key in (("FIXED IN ADVANCE: n50 z2.0, 3 ATR stop, ADX < 25, 12 bars", ("n50 z2.0", "3 ATR", "ADX < 25", "12 bars")),):
        t = keep[key]
        print(f"\n--- {label}")
        print("portfolio:", port_stats(t))
        pp = pd.DataFrame({p: port_stats(t[t.pair == p]) for p in PAIRS}).T
        print(pp.sort_values("total_R", ascending=False).to_string())
        print(f"pairs with positive total: {(pp.total_R > 0).sum()} of {len(pp)}")
        yr = t.groupby(t.exit_time.dt.year)["R"].agg(["size", "sum"]).round(1)
        print(yr.T.to_string())
        m = t.pivot_table(index=t.exit_time.dt.to_period("M"), columns="pair", values="R", aggfunc="sum").fillna(0)
        cm = m.corr().to_numpy()
        print(f"average monthly correlation between pairs: {cm[np.triu_indices_from(cm, 1)].mean():.2f}")
        r_ = t.sort_values("exit_time")["R"]
        k = max(1, len(r_) // 100)
        srt = r_.sort_values()
        print(f"total {r_.sum():.0f} R; without best 1% of trades {srt.iloc[:-k].sum():.0f}; without best 5% {srt.iloc[:-5 * k].sum():.0f}")
        open_ = pd.concat([pd.Series(1, index=t.entry_time), pd.Series(-1, index=t.exit_time)]).sort_index().cumsum()
        print(f"positions open at once: average {open_.mean():.1f}, maximum {open_.max()}")
    if len(PAIRS) > 3:
        return
    base = keep[("n50 z2.0", "none", "none", "12 bars")]
    print("\n--- baseline (n50 z2.0, no stop, no filter, 12 bars): per pair and by year")
    print(pd.DataFrame({p: port_stats(base[base.pair == p]) for p in PAIRS}).T.to_string())
    yr = base.pivot_table(index=base.exit_time.dt.year, columns="pair", values="R", aggfunc="sum").round(1)
    yr["portfolio"] = yr.sum(axis=1)
    print(yr.T.to_string())
    m = base.pivot_table(index=base.exit_time.dt.to_period("M"), columns="pair", values="R", aggfunc="sum").fillna(0)
    print("monthly correlation between pairs\n" + m.corr().round(2).to_string())


if __name__ == "__main__":
    main()
