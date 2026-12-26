"""US index CFDs (US30, NAS100, SP500): the same tests as on forex, adapted. Research period only.

  python src/run_indices.py controls   always long / always short over fixed daily windows (the benchmark)
  python src/run_indices.py entries5   book entries, 5-minute bars, US cash session (09:30-16:00 New York)
  python src/run_indices.py entries4h  book entries, 4-hour bars, any hour, with/without the daily trend
  python src/run_indices.py trend      breakout trend following with a trailing stop, no target
  python src/run_indices.py orb        opening-range breakout in the cash session

Costs: spread from the data, slippage 0.1 unit a side (1 point on US30/NAS100, 0.1 point on SP500 per unit),
no commission, and for overnight holds 1.25 bp a night on longs and 0.15 bp on shorts (assumed).
US indices rose strongly in 2016-2024, so read every result against the always-long control and look at
long and short trades separately.
"""
import itertools
import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import run_universe as ru

NY = ru.NY
E = bt.Exits
IDX = list(cfg.INDICES)


def cash_mask(index, bar_minutes=5):
    """Bars wholly inside the US cash session, 09:30-16:00 New York, Monday to Friday."""
    ny = index.tz_convert(NY)
    m = np.asarray(ny.hour * 60 + ny.minute)
    return (m >= 570) & (m + bar_minutes <= 960) & np.asarray(ny.dayofweek < 5)


ru.SESSION = cash_mask


# ---------------------------------------------------------------- controls
WINDOWS = {"cash session 09:30-16:00": (570, 960), "first hour 09:30-10:30": (570, 630), "morning 09:30-12:00": (570, 720),
           "afternoon 12:00-16:00": (720, 960), "last hour 15:00-16:00": (900, 960), "London morning 03:00-09:30": (180, 570)}


def w_controls(pair):
    pip = cfg.pip(pair)
    m5, _ = data.load_bars(pair)
    ny = m5.index.tz_convert(NY)
    mins, date = np.asarray(ny.hour * 60 + ny.minute), pd.Series(ny.date, index=m5.index)
    wd = np.asarray(ny.dayofweek < 5)
    slip = cfg.SLIPPAGE_PIPS_PER_SIDE * pip
    rows = []

    def add(name, o, c, fin_nights=0):
        """o, c: rows of the opening and closing bars (aligned by day)."""
        for side, lab in ((1, "always long"), (-1, "always short")):
            if side > 0:
                bp = (c["bc"].to_numpy() - slip - (o["ao"].to_numpy() + slip)) / o["ao"].to_numpy() * 1e4 - fin_nights * ru.IDX_FIN_LONG_BP
            else:
                bp = ((o["bo"].to_numpy() - slip) - (c["ac"].to_numpy() + slip)) / o["bo"].to_numpy() * 1e4 - fin_nights * ru.IDX_FIN_SHORT_BP
            s = pd.Series(bp, index=o.index)
            y = s.groupby(s.index.year).sum()
            rows.append({"index": cfg.INDEX_NAMES[pair], "window": name, "side": lab, "trades": len(s), "win_%": round(100 * (s > 0).mean(), 1),
                         "avg_bp": round(s.mean(), 2), "t": round(s.mean() / (s.std() / np.sqrt(len(s))), 2),
                         "bp_per_year": round(s.sum() / 9, 0), "yrs+": f"{int((y > 0).sum())}/{len(y)}"})

    for name, (a, b) in WINDOWS.items():
        inw = (mins >= a) & (mins + 5 <= b) & wd
        g = m5[inw].groupby(date[inw])
        ok = g.size() >= (b - a) / 5 * 0.8
        o, c = g.first()[ok], g.last()[ok]
        o.index = c.index = pd.to_datetime(o.index)
        add(name, o, c)
    # overnight: from the cash close to the next cash open
    inw = (mins >= 570) & (mins + 5 <= 960) & wd
    g = m5[inw].groupby(date[inw])
    ok = g.size() >= 60
    first, last = g.first()[ok], g.last()[ok]
    o = pd.DataFrame({"ao": last["ac"].iloc[:-1], "bo": last["bc"].iloc[:-1]})           # enter at the close
    c = pd.DataFrame({"bc": first["bo"].iloc[1:], "ac": first["ao"].iloc[1:]})           # exit at the next open
    c.index = o.index = pd.to_datetime(o.index)
    gap = (pd.to_datetime(first.index[1:]) - pd.to_datetime(last.index[:-1])).days
    add("overnight 16:00-09:30", o, c, fin_nights=np.asarray(gap))
    spread = ((m5["ac"] - m5["bc"]) / m5["bc"] * 1e4)[inw]
    return rows + [{"index": cfg.INDEX_NAMES[pair], "window": "__info__", "median_spread_bp": round(spread.median(), 2),
                    "median_spread_units": round(((m5["ac"] - m5["bc"])[inw]).median() / pip, 2), "unit": pip,
                    "median_price": round(m5["bc"].median(), 0), "days": int(ok.sum())}]


# ---------------------------------------------------------------- opening-range breakout
ORB = {"range": {"first 15 min": 15, "first 30 min": 30, "first 60 min": 60},
       "stop": {"no stop": None, "stop at mid-range": 0.5, "stop at far side": 1.0},
       "target": {"no target": None, "target 1 range": 1.0},
       "filter": ("none", "with daily trend", "long only", "narrow range", "wide range")}


def w_orb(pair):
    pip = cfg.pip(pair)
    m5, h1 = data.load_bars(pair)
    ny = m5.index.tz_convert(NY)
    mins, date = np.asarray(ny.hour * 60 + ny.minute), pd.Series(ny.date, index=m5.index)
    wd = np.asarray(ny.dayofweek < 5)
    trend = ru.daily_trend(h1, m5.index, 5)
    hold = cash_mask(m5.index)
    keep = hold | np.append(hold[1:], False)
    b, dk = m5[keep], date.astype(str).to_numpy()[keep]
    res = []
    for rn, rmin in ORB["range"].items():
        inr = (mins >= 570) & (mins < 570 + rmin) & wd
        g = m5[inr].groupby(date[inr])
        day = pd.DataFrame({"hi": g["bh"].max(), "lo": g["bl"].min(), "n": g.size()})
        day = day[day.n == rmin // 5]
        day["rng"] = day.hi - day.lo
        med = day.rng.rolling(20).median().shift(1)
        day["narrow"], day["wide"] = day.rng < med, day.rng > med
        hi, lo, rng = (date.map(day[k]).to_numpy(dtype=float) for k in ("hi", "lo", "rng"))
        narrow, wide = (date.map(day[k]).fillna(False).to_numpy(dtype=bool) for k in ("narrow", "wide"))
        live = mins >= 570 + rmin - 5                      # the order rests from the close of the range's last bar
        hi, lo = np.where(live, hi, np.nan), np.where(live, lo, np.nan)
        entry = (mins >= 570 + rmin) & (mins < 840) & wd   # new entries until 14:00
        for fn in ORB["filter"]:
            okb = oks = np.ones(len(m5), dtype=bool)
            if fn == "with daily trend":
                okb, oks = trend > 0, trend < 0
            elif fn == "long only":
                oks = np.zeros(len(m5), dtype=bool)
            elif fn == "narrow range":
                okb = oks = narrow
            elif fn == "wide range":
                okb = oks = wide
            bs, ss = np.where(okb, hi, np.nan)[keep], np.where(oks, lo, np.nan)[keep]
            for (sn, sv), (tn, tv) in itertools.product(ORB["stop"].items(), ORB["target"].items()):
                tr = bt.run(b, None, hold[keep], atr=rng[keep], exits=E(max_bars=None, stop_atr=sv, target_atr=tv), commission_pips=0.0,
                            pip=pip, buy_stop=bs, sell_stop=ss, day_id=dk, max_per_day=1, entry_mask=entry[keep])
                res.append(ru.pack((rn, fn, sn, tn), pair, tr, pip))
    return res


def main():
    what = sys.argv[1]
    pairs = sys.argv[2:] or IDX
    pd.set_option("display.width", 250)
    if what == "controls":
        with Pool(len(pairs)) as p:
            rows = [r for rs in p.map(w_controls, pairs) for r in rs]
        info = pd.DataFrame([r for r in rows if r["window"] == "__info__"]).drop(columns=["window"]).dropna(axis=1, how="all")
        r = pd.DataFrame([r for r in rows if r["window"] != "__info__"]).dropna(axis=1, how="all")
        r.to_csv(cfg.ROOT / "out" / "idx_controls.csv", index=False)
        info.to_csv(cfg.ROOT / "out" / "idx_info.csv", index=False)
        print("Spread in the cash session (unit = the size results are quoted in)\n" + info.to_string(index=False))
        print("\nAlways long / always short, one trade a day, after costs\n" + r.to_string(index=False))
        return
    worker = {"entries5": ru.w_entries5, "entries4h": ru.w_entries4h, "trend": ru.w_trend, "orb": w_orb}[what]
    with Pool(len(pairs)) as p:
        results = [r for rs in p.map(worker, pairs) for r in rs]
    names = {"entries5": ["entry", "variant", "exit"], "entries4h": ["entry", "variant", "exit"], "trend": ["system", "trail"],
             "orb": ["range", "filter", "stop", "target"]}[what]
    r, pp = ru.pool(results, names, has_R=(what == "trend"))
    pp["pair"] = pp["pair"].map(cfg.INDEX_NAMES)
    pp = pp.rename(columns={"pair": "index"})
    w = pp.pivot_table(index=names, columns="index", values=["avg_bp", "t", "long_avg_bp", "short_avg_bp"], sort=False)
    w.columns = [f"{i}_{v.replace('_avg_bp', '').replace('avg_bp', 'bp')}" for v, i in w.columns]
    r = r.drop(columns=["pairs_t>2", "pairs_t<-2"]).merge(w.round(2).reset_index(), on=names)
    r.to_csv(cfg.ROOT / "out" / f"idx_{what}.csv", index=False)
    pp.to_csv(cfg.ROOT / "out" / f"idx_{what}_by_index.csv", index=False)
    print(f"{what}: {len(pairs)} indices, {len(r)} configurations; avg_bp > 0: {(r.avg_bp > 0).sum()}; "
          f"pooled t > 2: {(r.t_pooled > 2).sum()}; pooled t < -2: {(r.t_pooled < -2).sum()}; "
          f"positive on all three: {(r['pairs+'] == '3/3').sum()}")
    show = names + ["trades", "win_%", "avg_bp", "t_pooled", "pairs+", "yrs+"] + [c for c in r.columns if c.endswith(("_bp", "_t", "_long", "_short")) and c != "avg_bp"]
    for f in names:
        g = r.groupby(f, sort=False)
        if g.ngroups <= 12:
            print(f"\n--- effect of {f}\n" + pd.DataFrame({"mean_avg_bp": g.avg_bp.mean().round(2), "configs_positive": g.avg_bp.apply(lambda s: int((s > 0).sum())),
                                                          "t>2": g.t_pooled.apply(lambda s: int((s > 2).sum())), "configs": g.size()}).to_string())
    s = r[r.trades >= 300].sort_values("t_pooled", ascending=False)
    print("\nTop 25 by pooled t (at least 300 trades)\n" + s.head(25)[show].to_string(index=False))
    print("\nBottom 5\n" + s.tail(5)[show].to_string(index=False))
    lg = pp[pp.trades >= 100]
    print("\nLong and short trades separately, mean over configurations\n" +
          lg.groupby("index")[["avg_bp", "long_avg_bp", "short_avg_bp"]].mean().round(2).to_string())


if __name__ == "__main__":
    main()
