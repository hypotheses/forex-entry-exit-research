"""Tests across every downloaded pair (run on mg0). Research period only.

  python src/run_universe.py entries5   book entries, 5-minute bars, London-New York overlap
  python src/run_universe.py entries4h  book entries, 4-hour bars, any hour, with/without the daily trend
  python src/run_universe.py trend      breakout trend following with a trailing stop, no target
  python src/run_universe.py asian      break of the Asian range at the London open

Profit is reported in basis points of price (bp; 1 bp = 0.01 %), which is comparable across pairs:
on EURUSD 1 pip is about 0.9 bp, on USDJPY about 0.7 bp. Costs: spread from the data, slippage,
7 USD per lot commission converted per quote currency, and for multi-day holds 0.5 pip a night.
The pooled t-statistic is computed on daily totals across all pairs, not on single trades.
"""
import itertools
import sys
from multiprocessing import Pool
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import entries as en
import indicators as ind

pd.set_option("display.width", 250)
pd.set_option("display.max_rows", 400)
NY, LDN = ZoneInfo("America/New_York"), ZoneInfo("Europe/London")
E = bt.Exits
SESSION = data.overlap_mask            # run_indices.py swaps in the US cash session
IDX_FIN_LONG_BP, IDX_FIN_SHORT_BP = 1.25, 0.15   # assumed: (2 % rate + 2.5 % markup) / 360 and (2.5 % - 2 %) / 360


def daily_trend(h1, idx, bar_minutes):
    ny = h1.index.tz_convert(NY)
    day = pd.Series((ny + pd.Timedelta(hours=7)).date, index=h1.index)
    close = h1["close"].groupby(day).last()
    done = pd.Series(h1.index, index=h1.index).groupby(day).last() + pd.Timedelta(hours=1)
    feat = pd.DataFrame({"t": pd.DatetimeIndex(done.values, tz="UTC").as_unit("ns"),
                         "v": np.sign(ind.ema(close, 10) - ind.ema(close, 40)).to_numpy()}).sort_values("t")
    left = pd.DataFrame({"t": (idx + pd.Timedelta(minutes=bar_minutes)).as_unit("ns")})
    return pd.merge_asof(left, feat, on="t", direction="backward")["v"].to_numpy()


def nights(tr):
    roll = lambda t: (t.dt.tz_convert(NY) - pd.Timedelta(hours=17)).dt.tz_localize(None).dt.normalize()
    return (roll(tr["exit_time"]) - roll(tr["entry_time"])).dt.days


def pack(key, pair, tr, pip, financing=False, atr_pos=None):
    """Reduce one run to what the pooled summary needs."""
    if len(tr) < 2:
        return None
    if financing and pair in cfg.INDICES:     # index CFD financing in bp a night: longs pay rate + markup, shorts markup - rate
        pips = tr["pips"] - nights(tr) * np.where(tr["side"] > 0, IDX_FIN_LONG_BP, IDX_FIN_SHORT_BP) * tr["entry"] / pip / 1e4
    else:
        pips = tr["pips"] - (0.5 * nights(tr) if financing else 0.0)
    bp = pips * pip / tr["entry"] * 1e4
    lg = tr["side"].to_numpy() > 0
    d = bp.groupby(tr["exit_time"].dt.floor("D")).sum()
    out = {"key": key, "pair": pair, "n": len(bp), "sum_bp": bp.sum(), "wins": int((bp > 0).sum()),
           "t": bp.mean() / (bp.std() / np.sqrt(len(bp))), "daily": d,
           "n_long": int(lg.sum()), "long_bp": bp[lg].sum(), "short_bp": bp[~lg].sum()}
    if atr_pos is not None:
        atr, pos = atr_pos
        r = pips * pip / atr[pos.reindex(tr["entry_time"]).to_numpy() - 1]
        out["sum_R"], out["worst_R"] = r.sum(), r.min()
    return out


def en_pip(pair):
    """The 'one pip' used inside two book entries: about 1 bp of price on an index."""
    if pair in cfg.INDICES:
        return float(data.load_h4(pair)["close"].median()) * 1e-4
    return cfg.pip(pair)


def apply_trend(spec, trend):
    out = dict(spec)
    if "sig" in spec:
        s = spec["sig"]
        out["sig"] = np.where(((s > 0) & (trend > 0)) | ((s < 0) & (trend < 0)), s, 0)
    if "buy_stop" in spec:
        out["buy_stop"] = np.where(trend > 0, spec["buy_stop"], np.nan)
        out["sell_stop"] = np.where(trend < 0, spec["sell_stop"], np.nan)
    return out


# ---------------------------------------------------------------- workers (one pair each)
def w_entries5(pair):
    pip, comm = cfg.pip(pair), cfg.commission_pips(pair)
    en.PIP = en_pip(pair)
    m5, h1 = data.load_bars(pair)
    sess = SESSION(m5.index)
    x = en.Ctx(m5)
    trend = data.align_h1_to_m5(np.sign(ind.ema(h1["close"], 10) - ind.ema(h1["close"], 40)), m5.index)
    keep = sess | np.append(sess[1:], False)
    cut = lambda a: None if a is None else np.asarray(a)[keep]
    b, sm, dk = m5[keep], sess[keep], x.day.astype(str).to_numpy()[keep]
    res = []
    for name, fn in en.ENTRIES.items():
        spec = fn(x)
        for variant, s in (("raw", spec), ("with H1 trend", apply_trend(spec, trend))):
            for en_, ex in (("12 bars", E(max_bars=12)), ("session end", E(max_bars=None))):
                tr = bt.run(b, cut(s.get("sig")), sm, exits=ex, commission_pips=comm, pip=pip, buy_stop=cut(s.get("buy_stop")),
                            sell_stop=cut(s.get("sell_stop")), day_id=dk, max_per_day=s.get("max_per_day"),
                            serial_wait=s.get("serial_wait"))
                res.append(pack((name, variant, en_), pair, tr, pip))
    return res


def w_entries4h(pair):
    pip, comm = cfg.pip(pair), cfg.commission_pips(pair)
    en.PIP = en_pip(pair)
    b, h1 = data.load_bars(pair, minutes=240)
    x = en.Ctx(b, 240)
    trend = daily_trend(h1, b.index, 240)
    every, dk = np.ones(len(b), dtype=bool), x.day.astype(str).to_numpy()
    res = []
    for name, fn in en.ENTRIES.items():
        spec = fn(x)
        for variant, s in (("raw", spec), ("with daily trend", apply_trend(spec, trend))):
            for en_, ex in (("6 bars (1 day)", E(max_bars=6)), ("30 bars (5 days)", E(max_bars=30))):
                tr = bt.run(b, s.get("sig"), every, exits=ex, commission_pips=comm, pip=pip, buy_stop=s.get("buy_stop"),
                            sell_stop=s.get("sell_stop"), day_id=dk, max_per_day=s.get("max_per_day"),
                            serial_wait=s.get("serial_wait"))
                res.append(pack((name, variant, en_), pair, tr, pip, financing=True))
    return res


def w_trend(pair):
    pip, comm = cfg.pip(pair), cfg.commission_pips(pair)
    _, h1 = data.load_bars(pair)
    res = []
    for label, mins, n_break, higher in (("1-hour breakout, 4-hour trend", 60, 20, "h4"), ("4-hour breakout, daily trend", 240, 20, "d"),
                                         ("4-hour breakout (55 bars), daily trend", 240, 55, "d"), ("4-hour breakout, no trend filter", 240, 20, None)):
        b, _ = data.load_bars(pair, minutes=mins)
        if higher == "h4":
            h4 = data.load_h4(pair)
            trend = data.align_h1_to_m5(np.sign(ind.ema(h4["close"], 10) - ind.ema(h4["close"], 40)), b.index, mins, 4)
        elif higher == "d":
            trend = daily_trend(h1, b.index, mins)
        else:
            trend = None
        c = b["bc"]
        up, dn = c > ind.highest(b["bh"], n_break).shift(1), c < ind.lowest(b["bl"], n_break).shift(1)
        if trend is not None:
            up, dn = up & (trend > 0), dn & (trend < 0)
        sig = np.where(up, 1, np.where(dn, -1, 0))
        atr = ind.atr(b["bh"], b["bl"], c, 14).to_numpy()
        pos = pd.Series(np.arange(len(b)), index=b.index)
        for k in (2, 3, 5, 8):
            tr = bt.run(b, sig, np.ones(len(b), dtype=bool), atr=atr, exits=E(max_bars=None, trail_atr=k), commission_pips=comm, pip=pip)
            res.append(pack((label, f"trail {k} ATR"), pair, tr, pip, financing=True, atr_pos=(atr, pos)))
    return res


ASIAN = {"window": {"enter 08-10, exit 12:00": (10, 12), "enter 08-10, exit 17:00": (10, 17), "enter 08-12, exit 17:00": (12, 17)},
         "stop": {"no stop": None, "stop at mid-range": 0.5, "stop at far side": 1.0},
         "target": {"no target": None, "target 1 range": 1.0},
         "filter": ("none", "narrow range", "wide range", "with daily trend")}


def w_asian(pair):
    pip, comm = cfg.pip(pair), cfg.commission_pips(pair)
    m5, h1 = data.load_bars(pair)
    ldn = m5.index.tz_convert(LDN)
    mins = np.asarray(ldn.hour * 60 + ldn.minute)
    date = pd.Series(ldn.date, index=m5.index)
    wd = np.asarray(ldn.dayofweek < 5)
    asia = mins < 480
    g = m5[asia].groupby(date[asia])
    day = pd.DataFrame({"hi": g["bh"].max(), "lo": g["bl"].min(), "n": g.size()})
    day = day[day.n >= 60]
    day["rng"] = day.hi - day.lo
    day["narrow"] = day.rng < day.rng.rolling(20).median().shift(1)
    day["wide"] = day.rng > day.rng.rolling(20).median().shift(1)
    hi, lo, rng = (date.map(day[k]).to_numpy(dtype=float) for k in ("hi", "lo", "rng"))
    narrow, wide = (date.map(day[k]).fillna(False).to_numpy(dtype=bool) for k in ("narrow", "wide"))
    trend = daily_trend(h1, m5.index, 5)
    live = mins >= 475
    hi, lo = np.where(live, hi, np.nan), np.where(live, lo, np.nan)
    dk = date.astype(str).to_numpy()
    res = []
    for wn, (e_end, x_end) in ASIAN["window"].items():
        hold = (mins >= 480) & (mins + 5 <= x_end * 60) & wd
        entry = (mins >= 480) & (mins < e_end * 60) & wd
        keep = hold | np.append(hold[1:], False)
        b = m5[keep]
        for fn in ASIAN["filter"]:
            okb = oks = np.ones(len(m5), dtype=bool)
            if fn == "narrow range":
                okb = oks = narrow
            elif fn == "wide range":
                okb = oks = wide
            elif fn == "with daily trend":
                okb, oks = trend > 0, trend < 0
            bs, ss = np.where(okb, hi, np.nan)[keep], np.where(oks, lo, np.nan)[keep]
            for (sn, sv), (tn, tv) in itertools.product(ASIAN["stop"].items(), ASIAN["target"].items()):
                tr = bt.run(b, None, hold[keep], atr=rng[keep], exits=E(max_bars=None, stop_atr=sv, target_atr=tv), commission_pips=comm,
                            pip=pip, buy_stop=bs, sell_stop=ss, day_id=dk[keep], max_per_day=1, entry_mask=entry[keep])
                res.append(pack((wn, fn, sn, tn), pair, tr, pip))
    med = np.nanmedian(day.rng) / pip
    return res + [{"key": ("__info__",), "pair": pair, "asian_range_pips": med, "days": len(day)}]


# ---------------------------------------------------------------- pooling
def pool(results, names, has_R=False):
    rows, per_pair = [], []
    by_key = {}
    for r in results:
        if r is not None and "n" in r:
            by_key.setdefault(r["key"], []).append(r)
    for key, rs in by_key.items():
        n, s = sum(r["n"] for r in rs), sum(r["sum_bp"] for r in rs)
        d = pd.concat([r["daily"] for r in rs], axis=1).sum(axis=1)
        y = d.groupby(d.index.year).sum()
        row = dict(zip(names, key))
        row.update({"trades": n, "win_%": round(100 * sum(r["wins"] for r in rs) / n, 1), "avg_bp": round(s / n, 2),
                    "t_pooled": round(d.mean() / (d.std() / np.sqrt(len(d))), 2),
                    "pairs+": f"{sum(r['sum_bp'] > 0 for r in rs)}/{len(rs)}", "pairs_t>2": sum(r["t"] > 2 for r in rs),
                    "pairs_t<-2": sum(r["t"] < -2 for r in rs), "yrs+": f"{int((y > 0).sum())}/{len(y)}"})
        if has_R:
            row.update({"R_per_year": round(sum(r["sum_R"] for r in rs) / 9, 1), "worst_R": round(min(r["worst_R"] for r in rs), 1)})
        rows.append(row)
        for r in rs:
            per_pair.append({**dict(zip(names, key)), "pair": r["pair"], "trades": r["n"], "avg_bp": round(r["sum_bp"] / r["n"], 2),
                             "t": round(r["t"], 2), **({"R": round(r["sum_R"], 1)} if has_R else {}),
                             "long_trades": r["n_long"], "long_avg_bp": round(r["long_bp"] / max(1, r["n_long"]), 2),
                             "short_avg_bp": round(r["short_bp"] / max(1, r["n"] - r["n_long"]), 2)})
    return pd.DataFrame(rows), pd.DataFrame(per_pair)


def main():
    what = sys.argv[1]
    pairs = sys.argv[2:] or cfg.all_pairs()
    worker = {"entries5": w_entries5, "entries4h": w_entries4h, "trend": w_trend, "asian": w_asian}[what]
    with Pool(min(14, len(pairs))) as p:
        results = [r for rs in p.map(worker, pairs) for r in rs]
    names = {"entries5": ["entry", "variant", "exit"], "entries4h": ["entry", "variant", "exit"], "trend": ["system", "trail"],
             "asian": ["window", "filter", "stop", "target"]}[what]
    r, pp = pool(results, names, has_R=(what == "trend"))
    r.to_csv(cfg.ROOT / "out" / f"u_{what}.csv", index=False)
    pp.to_csv(cfg.ROOT / "out" / f"u_{what}_by_pair.csv", index=False)
    print(f"{what}: {len(pairs)} pairs, {len(r)} configurations; avg_bp > 0: {(r.avg_bp > 0).sum()}; "
          f"pooled t > 2: {(r.t_pooled > 2).sum()}; pooled t < -2: {(r.t_pooled < -2).sum()}")
    if what.startswith("entries"):
        g = r.groupby(["variant", "exit"], sort=False)
        print(pd.DataFrame({"mean_avg_bp": g.avg_bp.mean().round(2), "entries_positive": g.avg_bp.apply(lambda s: int((s > 0).sum())),
                            "pooled_t>2": g.t_pooled.apply(lambda s: int((s > 2).sum()))}).to_string())
        print("\nTop 15 by pooled t\n" + r.sort_values("t_pooled", ascending=False).head(15).to_string(index=False))
        pq = pp.groupby("pair").agg(mean_avg_bp=("avg_bp", "mean"), positive=("avg_bp", lambda s: int((s > 0).sum())), t_above_2=("t", lambda s: int((s > 2).sum())), rows=("t", "size"))
        print("\nBy pair (all entries, variants and exits)\n" + pq.round(2).sort_values("mean_avg_bp", ascending=False).to_string())
    elif what == "trend":
        print(r.to_string(index=False))
        best = pp[(pp.system == "4-hour breakout, daily trend") & (pp.trail == "trail 3 ATR")].drop(columns=["system", "trail"])
        print("\n4-hour breakout with daily trend, 3 ATR trail, by pair\n" + best.sort_values("R", ascending=False).to_string(index=False))
    else:
        info = pd.DataFrame([x for x in results if x and x["key"] == ("__info__",)])[["pair", "asian_range_pips", "days"]]
        print("median Asian range (pips):", info.set_index("pair").asian_range_pips.round(0).astype(int).to_dict())
        for f in names:
            g = r.groupby(f, sort=False)
            print(f"\n--- effect of {f}\n" + pd.DataFrame({"mean_avg_bp": g.avg_bp.mean().round(2), "configs_positive": g.avg_bp.apply(lambda s: int((s > 0).sum())), "configs": g.size()}).to_string())
        print("\nTop 12 and bottom 4 by pooled t")
        s = r.sort_values("t_pooled", ascending=False)
        print(pd.concat([s.head(12), s.tail(4)]).to_string(index=False))
        k = ("enter 08-10, exit 17:00", "none", "stop at far side", "no target")
        one = pp[(pp.window == k[0]) & (pp["filter"] == k[1]) & (pp.stop == k[2]) & (pp.target == k[3])].drop(columns=names)
        print(f"\nPlain version ({', '.join(k)}), by pair\n" + one.sort_values("avg_bp", ascending=False).to_string(index=False))


if __name__ == "__main__":
    main()
