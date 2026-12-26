"""The index opening-minute rule: simplified form on the research period, then a single holdout test.

  python src/run_idx_open.py research   simplified rule, 2016-2024
  python src/run_idx_open.py holdout    ONE-OFF: rules fixed below, 2025-01-01 onward

Simplified rule: at the close of minute k after 09:30 New York, go long if the index is above its 09:30
open and short if below; hold to 16:00. One trade a day. Costs: spread from the data plus slippage.
"""
import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

import config as cfg
import data
import run_idx_robust as rb

pd.set_option("display.width", 250)


def simple(m1, dys, pip, k=1, exit_min=960, min_move_bp=0.0, ref="open"):
    A = {c: m1[c].to_numpy() for c in ("bo", "bc", "ao", "ac")}
    mins = m1.mins.to_numpy()
    slip = cfg.SLIPPAGE_PIPS_PER_SIDE * pip
    rows = []
    for d, ix in dys:
        if mins[ix[0]] != 570 or len(ix) <= k or mins[ix[k - 1]] != 570 + k - 1:
            continue
        i = ix[k - 1]
        base = A["bo"][ix[0]] if ref == "open" else A["bc"][ix[0] - 1]      # 09:30 open, or the last pre-open price
        mv = (A["bc"][i] - base) / base * 1e4
        if abs(mv) <= min_move_bp:
            continue
        side = 1 if mv > 0 else -1
        last = ix[mins[ix] < exit_min][-1]
        px = A["ac"][i] + slip if side > 0 else A["bc"][i] - slip
        ex = A["bc"][last] - slip if side > 0 else A["ac"][last] + slip
        lpx = A["ac"][i] + slip
        rows.append((d, side, side * (ex - px) / px * 1e4, (A["bc"][last] - slip - lpx) / lpx * 1e4, mins[i]))
    return pd.DataFrame(rows, columns=["date", "side", "bp", "long_same_time", "minute"])


def work(args):
    pair, mode = args
    pip = cfg.pip(pair)
    m1, _ = data.load_bars(pair, minutes=1, include_holdout=(mode == "holdout"))
    ny = m1.index.tz_convert(rb.NY)
    m1 = m1.assign(mins=ny.hour * 60 + ny.minute, date=ny.date, wd=ny.dayofweek < 5)
    lv = rb.e5_levels(m1)                       # ATR warm-up uses the earlier data; trades are only taken on `dys`
    dys = rb.days(m1)
    if mode == "holdout":
        dys = [x for x in dys if x[0] >= pd.Timestamp(cfg.HOLDOUT_START).date()]
    R = {}
    R["Entry #5 as tested (primary)"] = rb.sim(m1, dys, lv[0], lv[1], pip)
    R["Entry #5, fill at close of trigger minute"] = rb.sim(m1, dys, lv[0], lv[1], pip, fill="close")
    R["Simplified: direction of first minute"] = simple(m1, dys, pip, k=1)
    if mode == "research":
        for k in (2, 3, 5, 10, 15, 30):
            R[f"Simplified: direction of first {k} minutes"] = simple(m1, dys, pip, k=k)
        R["First minute vs last pre-open price"] = simple(m1, dys, pip, k=1, ref="prev")
        for mm in (2, 5, 10):
            R[f"First minute, move above {mm} bp only"] = simple(m1, dys, pip, k=1, min_move_bp=mm)
        for xm, lab in ((575, "09:35"), (600, "10:00"), (660, "11:00"), (780, "13:00")):
            R[f"First minute, exit {lab}"] = simple(m1, dys, pip, k=1, exit_min=xm)
    return pair, R


def main():
    mode = sys.argv[1]
    if mode == "holdout":
        print("HOLDOUT TEST, 2025-01-01 onward. Rules fixed in advance; nothing here was tuned on this data.\n"
              "Pass if the primary rule is positive pooled, positive on at least 2 of 3 indices, and averages at least 2 bp.\n"
              "With about two years of data the t-statistic is expected to be near 1.4 even if the research result is real.\n")
    with Pool(3) as p:
        res = dict(p.map(work, [(x, mode) for x in cfg.INDICES]))
    keys = list(next(iter(res.values())))
    r = pd.DataFrame([{"rule": k, **rb.summary({p: res[p][k] for p in res})} for k in keys])
    r.to_csv(cfg.ROOT / "out" / f"idx_open_{mode}.csv", index=False)
    print(r.to_string(index=False))
    for k in keys[:1] + keys[2:3]:
        t = pd.concat([res[p][k].assign(index=cfg.INDEX_NAMES[p]) for p in res])
        dt = pd.to_datetime(t.date)
        t["period"] = dt.dt.year if mode == "research" else dt.dt.to_period("Q").astype(str)
        print(f"\n{k}: average bp by {'year' if mode == 'research' else 'quarter'} and index\n" +
              t.pivot_table(index="period", columns="index", values="bp").assign(all=t.groupby("period").bp.mean()).round(2).to_string())
        if mode == "holdout":
            t["side"] = np.where(t.side > 0, "long", "short")
            print(t.groupby(["index", "side"]).bp.agg(["size", "mean"]).round(2).to_string())


if __name__ == "__main__":
    main()
