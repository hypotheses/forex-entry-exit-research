"""Robustness checks on the two index results that looked positive. Research period only (2016-2024).

  A. Book entry #5 (ATR-based breakout): stop orders one ATR(15) above and below the last 5-minute close,
     first fill of the US cash session, held to 16:00 New York.
  B. Opening-range breakout: break of the 09:30-10:30 range, held to 16:00.

Both are re-simulated here on 1-minute bid/ask bars, one trade a day, so that fills, bar boundaries and
parameters can be varied. Results are in basis points of price (bp) per trade after spread and slippage.
The t-statistic is on daily totals pooled over the three indices.

  python src/run_idx_robust.py
"""
from multiprocessing import Pool

import numpy as np
import pandas as pd

import config as cfg
import data
import indicators as ind
import run_universe as ru

NY = ru.NY
pd.set_option("display.width", 250)
OPEN, CLOSE = 570, 960


def load(pair):
    m1, _ = data.load_bars(pair, minutes=1)
    ny = m1.index.tz_convert(NY)
    m1 = m1.assign(mins=ny.hour * 60 + ny.minute, date=ny.date, wd=ny.dayofweek < 5)
    return m1


def e5_levels(m1, bar=5, off=0, n=15, k=1.0):
    """Buy and sell stop level for every 1-minute row: previous bar's close +/- k ATR(n)."""
    b = m1[["bo", "bh", "bl", "bc"]].resample(f"{bar}min", offset=f"{off}min", label="left", closed="left").agg(
        {"bo": "first", "bh": "max", "bl": "min", "bc": "last"}).dropna()
    a = ind.atr(b["bh"], b["bl"], b["bc"], n)
    buy, sell = (b["bc"] + k * a).shift(1), (b["bc"] - k * a).shift(1)
    key = (m1.index - pd.Timedelta(minutes=off)).floor(f"{bar}min") + pd.Timedelta(minutes=off)
    return buy.reindex(key).to_numpy(), sell.reindex(key).to_numpy(), a.shift(1).reindex(key).to_numpy()


def days(m1):
    """(date, slice) for each weekday with a nearly complete cash session."""
    s = m1[(m1.mins >= OPEN) & (m1.mins < CLOSE) & m1.wd]
    pos = np.flatnonzero(((m1.mins >= OPEN) & (m1.mins < CLOSE) & m1.wd).to_numpy())
    d = s.date.to_numpy()
    cut = np.flatnonzero(d[1:] != d[:-1]) + 1
    out = []
    for a, b in zip(np.r_[0, cut], np.r_[cut, len(d)]):
        if b - a >= 300:
            out.append((d[a], pos[a:b]))
    return out


def sim(m1, dys, buy, sell, pip, start=OPEN, last_entry=CLOSE - 5, fill="stop", stop=None, extra_bp=0.0, sides=(1, -1)):
    """One trade a day. buy/sell: per-row stop-entry levels (NaN = none). stop: per-row (long_stop, short_stop) or None.
    fill: 'stop' = at the level (or the minute's open if it gapped through); 'close' = at the close of the trigger minute."""
    A = {k: m1[k].to_numpy() for k in ("bo", "bh", "bl", "bc", "ao", "ah", "al", "ac")}
    mins = m1.mins.to_numpy()
    slip = cfg.SLIPPAGE_PIPS_PER_SIDE * pip
    rows = []
    for d, ix in dys:
        ok = (mins[ix] >= start) & (mins[ix] < last_entry)
        tl = ok & (A["ah"][ix] >= buy[ix]) if 1 in sides else np.zeros(len(ix), bool)
        ts = ok & (A["bl"][ix] <= sell[ix]) if -1 in sides else np.zeros(len(ix), bool)
        any_ = tl | ts
        if not any_.any():
            continue
        j = int(np.argmax(any_))
        i = ix[j]
        if tl[j] and ts[j]:
            side = 1 if abs(buy[i] - A["ao"][i]) <= abs(A["bo"][i] - sell[i]) else -1
        else:
            side = 1 if tl[j] else -1
        if side > 0:
            px = (max(buy[i], A["ao"][i]) if fill == "stop" else A["ac"][i]) + slip
        else:
            px = (min(sell[i], A["bo"][i]) if fill == "stop" else A["bc"][i]) - slip
        rest = ix[j + 1:]
        ex = (A["bc"][ix[-1]] - slip) if side > 0 else (A["ac"][ix[-1]] + slip)
        if stop is not None and len(rest):
            lv = stop[0][i] if side > 0 else stop[1][i]
            hit = (A["bl"][rest] <= lv) if side > 0 else (A["ah"][rest] >= lv)
            if hit.any():
                h = rest[int(np.argmax(hit))]
                ex = (min(lv, A["bo"][h]) - slip) if side > 0 else (max(lv, A["ao"][h]) + slip)
        bp = side * (ex - px) / px * 1e4 - extra_bp
        # always long from the same minute, same costs: what the entry time alone is worth
        lpx = A["ac"][i] + slip
        rows.append((d, side, bp, (A["bc"][ix[-1]] - slip - lpx) / lpx * 1e4, mins[i]))
    return pd.DataFrame(rows, columns=["date", "side", "bp", "long_same_time", "minute"])


def summary(trs):
    """trs: dict index -> trades. Pooled line."""
    t = pd.concat(trs.values(), ignore_index=True)
    d = t.groupby("date").bp.sum()
    y = d.groupby(pd.to_datetime(d.index).year).sum()
    lg = t.side > 0
    out = {"trades": len(t), "win_%": round(100 * (t.bp > 0).mean(), 1), "avg_bp": round(t.bp.mean(), 2),
           "t": round(d.mean() / (d.std() / np.sqrt(len(d))), 2), "yrs+": f"{int((y > 0).sum())}/{len(y)}",
           "long_%": round(100 * lg.mean()), "long_bp": round(t.bp[lg].mean(), 2), "short_bp": round(t.bp[~lg].mean(), 2),
           "long_same_time": round(t.long_same_time.mean(), 2)}
    for k, v in trs.items():
        out[cfg.INDEX_NAMES[k]] = round(v.bp.mean(), 2)
    return out


def work(pair):
    pip = cfg.pip(pair)
    m1 = load(pair)
    dys = days(m1)
    R = {}
    # ---------------- A. entry #5
    base = e5_levels(m1)
    R[("A0", "baseline: 5-min bars, ATR 15, 1.0 ATR, from 09:30")] = sim(m1, dys, base[0], base[1], pip)
    R[("A1 fill", "fill at close of trigger minute")] = sim(m1, dys, base[0], base[1], pip, fill="close")
    R[("A1 fill", "extra cost 1 bp a trade")] = sim(m1, dys, base[0], base[1], pip, extra_bp=1.0)
    for off in (1, 2, 3, 4):
        b = e5_levels(m1, off=off)
        R[("A2 bar shift", f"bars start {off} min later")] = sim(m1, dys, b[0], b[1], pip)
    for bar in (3, 10, 15):
        b = e5_levels(m1, bar=bar)
        R[("A3 bar size", f"{bar}-minute bars")] = sim(m1, dys, b[0], b[1], pip)
    for n in (10, 20, 30):
        b = e5_levels(m1, n=n)
        R[("A4 ATR length", f"ATR {n}")] = sim(m1, dys, b[0], b[1], pip)
    for k in (0.5, 0.75, 1.5, 2.0, 3.0):
        b = e5_levels(m1, k=k)
        R[("A5 ATR multiple", f"{k} ATR")] = sim(m1, dys, b[0], b[1], pip)
    for st, lab in ((575, "09:35"), (585, "09:45"), (600, "10:00"), (630, "10:30"), (720, "12:00")):
        R[("A6 first entry allowed", f"from {lab}")] = sim(m1, dys, base[0], base[1], pip, start=st)
    R[("A7 side", "long entries only")] = sim(m1, dys, base[0], base[1], pip, sides=(1,))
    R[("A7 side", "short entries only")] = sim(m1, dys, base[0], base[1], pip, sides=(-1,))
    nan = np.full(len(m1), np.nan)
    # ---------------- B. opening-range breakout
    mins, date = m1.mins.to_numpy(), m1.date

    def orb(length, start=OPEN):
        inr = (mins >= start) & (mins < start + length) & m1.wd.to_numpy()
        g = m1[inr].groupby(date[inr])
        day = pd.DataFrame({"hi": g["bh"].max(), "lo": g["bl"].min(), "n": g.size()})
        day = day[day.n >= length - 2]
        return date.map(day.hi).to_numpy(dtype=float), date.map(day.lo).to_numpy(dtype=float), start + length

    def run_orb(name, length=60, start=OPEN, **kw):
        hi, lo, s = orb(length, start)
        stop = (lo, hi) if kw.pop("far_stop", True) else None
        R[name] = sim(m1, dys, hi, lo, pip, start=s, last_entry=kw.pop("last_entry", 840), stop=stop, **kw)

    run_orb(("B0", "baseline: 09:30-10:30 range, stop at far side, entries to 14:00"))
    run_orb(("B1 fill", "fill at close of trigger minute"), fill="close")
    run_orb(("B1 fill", "extra cost 1 bp a trade"), extra_bp=1.0)
    for L in (30, 45, 50, 55, 65, 70, 75, 90, 120):
        run_orb(("B2 range length", f"{L} minutes"), length=L)
    for s, lab in ((560, "09:20"), (565, "09:25"), (575, "09:35"), (580, "09:40"), (585, "09:45")):
        run_orb(("B3 range start (60 min)", f"starts {lab}"), start=s)
    run_orb(("B4 stop", "no stop"), far_stop=False)
    for le, lab in ((720, "12:00"), (900, "15:00")):
        run_orb(("B5 last entry", f"entries to {lab}"), last_entry=le)
    run_orb(("B6 side", "long entries only"), sides=(1,))
    run_orb(("B6 side", "short entries only"), sides=(-1,))
    return pair, R


def main():
    with Pool(3) as p:
        res = dict(p.map(work, list(cfg.INDICES)))
    keys = list(next(iter(res.values())))
    rows = [{"check": k[0], "variant": k[1], **summary({p: res[p][k] for p in res})} for k in keys]
    r = pd.DataFrame(rows)
    r.to_csv(cfg.ROOT / "out" / "idx_robust.csv", index=False)
    for part, title in (("A", "A. Entry #5, ATR-based breakout, held to 16:00"), ("B", "B. Opening-range breakout, held to 16:00")):
        print(f"\n{title}\n" + r[r.check.str.startswith(part)].to_string(index=False))
        k0 = next(k for k in keys if k[0] == part + "0")
        t = pd.concat([res[p][k0].assign(index=cfg.INDEX_NAMES[p]) for p in res])
        t["year"] = pd.to_datetime(t.date).dt.year
        t["side"] = np.where(t.side > 0, "long", "short")
        print("\n  baseline, average bp by year and index\n" + t.pivot_table(index="year", columns="index", values="bp").round(2).to_string())
        print("\n  baseline, by year and side (all three indices)\n" +
              t.pivot_table(index="year", columns="side", values="bp", aggfunc=["mean", "size"]).round(2).to_string())
        if part == "A":
            t["entry"] = pd.cut(t.minute, [569, 570, 574, 584, 599, 659, 959], labels=["09:30", "09:31-34", "09:35-44", "09:45-59", "10:00-10:59", "11:00 on"])
            print("\n  baseline, by entry minute\n" + t.groupby("entry", observed=True).agg(trades=("bp", "size"), avg_bp=("bp", "mean"),
                  long_same_time=("long_same_time", "mean"), long_share=("side", lambda s: (s == "long").mean())).round(2).to_string())


if __name__ == "__main__":
    main()
