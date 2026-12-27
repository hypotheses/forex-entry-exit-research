"""Did the demo bot do what the backtest does? Entry #5 on the index CFDs, day by day.

  python src/run_idx_demo_compare.py LOG [more logs] [--map NAS100=usatechidxusd US500=usa500idxusd] [--csv out.csv]

LOG is the cTrader log of the Entry5 cBot (the `E5|...` lines, format ctrader/LOGFORMAT.md; read with
ctrader/fill_report.py). For every day in the log this loads the Dukascopy 1-minute bid/ask bars
INCLUDING THE HOLDOUT PERIOD (data.load_bars(pair, minutes=1, include_holdout=True)), runs the same
functions as the research (run_idx_robust.e5_levels / days / sim, nothing re-implemented) and prints

  backtest side / entry minute / entry price   next to   bot side / fill time / fill price

then the share of days with the same side, the same side and the same entry minute, the mean price
difference in bp, and the days on which one of the two traded and the other did not.

STATUS: THIS SCRIPT HAS ONLY BEEN RUN ON SYNTHETIC BARS (test_demo_compare.py, loader monkey-patched).
It has never been run on real Dukascopy data: the bars are not in the environment it was written in.
Read its first real output with that in mind.

Notes
  * Symbols are mapped with fill_report's alias table (NAS100/USTEC/US100 -> usatechidxusd, US500/SPX500
    -> usa500idxusd, US30/DJ30/WS30 -> usa30idxusd); --map overrides it.
  * The backtest's entry price includes its 0.1 unit of slippage. sim() does not return it, so it is
    backed out of the trade's result: bp = side * (exit - entry) / entry, with exit = the last session
    minute's bid close (long) or ask close (short) less slippage, exactly as sim() takes it.
  * The bot's trade of a day is its first FILL. If the fill report calls that trade a fault (a fill at or
    after 15:55, closed as late_fill) the day is marked "FAULT" in the match column; the backtest never
    enters that late, so such a day normally shows as "bot only".
  * Dukascopy's prices are not the broker's. Levels a few points apart, and therefore some days with a
    different entry minute or side, are expected; a systematic difference is what to look for.
  * "price difference" is signed so that positive = the bot's fill was worse than the backtest's entry
    (higher for a buy, lower for a sell), and is only defined on days when both took the same side.
"""
import argparse
import datetime as dt
import sys

import numpy as np
import pandas as pd

import config as cfg
import data
import run_idx_robust as rr

sys.path.insert(0, str(cfg.ROOT.parent / "ctrader"))
import fill_report as fr  # noqa: E402

PAIR_OF = {v: k for k, v in cfg.INDEX_NAMES.items()}        # NAS100 -> usatechidxusd ...
COLS = ["date", "symbol", "pair", "status", "bt_side", "bt_minute", "bt_price", "bot_side", "bot_time", "bot_minute",
        "bot_price", "same_side", "same_minute", "diff_bp", "bot_fault"]


def load(pair):
    """run_idx_robust.load(), but with the holdout period included."""
    m1, _ = data.load_bars(pair, minutes=1, include_holdout=True)
    ny = m1.index.tz_convert(rr.NY)
    return m1.assign(mins=ny.hour * 60 + ny.minute, date=ny.date, wd=ny.dayofweek < 5)


def backtest(pair, dates):
    """What the backtest does on these dates: ({date: side, minute, price}, set of dates that have a usable session)."""
    m1 = load(pair)
    buy, sell, _ = rr.e5_levels(m1)
    all_days = rr.days(m1)
    dys = [(d, ix) for d, ix in all_days if d in dates]
    pip = cfg.pip(pair)
    t = rr.sim(m1, dys, buy, sell, pip)
    slip = cfg.SLIPPAGE_PIPS_PER_SIDE * pip
    last = {d: ix[-1] for d, ix in dys}
    bc, ac = m1["bc"].to_numpy(), m1["ac"].to_numpy()
    out = {}
    for r in t.itertuples():
        ex = bc[last[r.date]] - slip if r.side > 0 else ac[last[r.date]] + slip
        out[r.date] = {"side": int(r.side), "minute": int(r.minute), "price": float(ex / (1 + r.side * r.bp / 1e4))}
    return out, {d for d, _ in dys}


def compare(events, mapping=None):
    """Events from fill_report.parse / parse_files -> one row per logged symbol and day."""
    mapping = mapping or {}
    trades, by, _ = fr.build_trades(events)
    rows = []
    for sym in sorted(by):
        pair = mapping.get(sym) or PAIR_OF.get(fr.instrument(sym))
        dates = sorted({e["date"] for k in ("PLAN", "FILL", "EXIT", "SKIP", "WARN") for e in by[sym][k]})
        if not dates:
            continue
        if pair is None:
            print(f"{sym}: no repo instrument for this symbol, give one with --map {sym}=<pair>; skipped")
            continue
        first = {}
        for t in trades:                                   # the day's first fill (trades are in time order)
            if t["symbol"] == sym:
                first.setdefault(t["date"], t)
        bt, have = backtest(pair, {dt.date.fromisoformat(d) for d in dates})
        for d in dates:
            day, b, f = dt.date.fromisoformat(d), None, first.get(d)
            b = bt.get(day)
            row = dict.fromkeys(COLS, np.nan)
            row.update(date=d, symbol=sym, pair=pair, bot_time="", bot_fault="")
            if day not in have:
                row["status"] = "no bars"
            else:
                row["status"] = {(True, True): "both", (True, False): "backtest only", (False, True): "bot only",
                                 (False, False): "neither"}[(b is not None, f is not None)]
            if b:
                row.update(bt_side=b["side"], bt_minute=b["minute"], bt_price=b["price"])
            if f:
                sg = 1 if f["side"] == "BUY" else -1
                row.update(bot_side=sg, bot_time=f["fill_time"], bot_price=f["fill"], bot_fault=f.get("fault") or "",
                           bot_minute=int(f["fill_time"][:2]) * 60 + int(f["fill_time"][3:5]))
            if b and f:
                row["same_side"] = row["bot_side"] == b["side"]
                row["same_minute"] = bool(row["same_side"] and row["bot_minute"] == b["minute"])
                if row["same_side"] and f["fill"] is not None:
                    row["diff_bp"] = b["side"] * (f["fill"] - b["price"]) / b["price"] * 1e4
            rows.append(row)
    return pd.DataFrame(rows, columns=COLS)


def summarise(r):
    both = r[r.status == "both"]
    n = len(both)
    return {"days": len(r), "both_traded": n, "neither_traded": int((r.status == "neither").sum()),
            "same_side_share": float(both.same_side.astype(bool).mean()) if n else None,
            "same_side_and_minute_share": float(both.same_minute.astype(bool).mean()) if n else None,
            "mean_diff_bp": float(both.diff_bp.astype(float).mean()) if both.diff_bp.notna().any() else None,
            "mean_abs_diff_bp": float(both.diff_bp.astype(float).abs().mean()) if both.diff_bp.notna().any() else None,
            "backtest_only": [f"{x.date} {x.symbol}" for x in r[r.status == "backtest only"].itertuples()],
            "bot_only": [f"{x.date} {x.symbol}" for x in r[r.status == "bot only"].itertuples()],
            "no_bars": [f"{x.date} {x.symbol}" for x in r[r.status == "no bars"].itertuples()]}


def _hm(m):
    return "" if pd.isna(m) else "%02d:%02d" % (int(m) // 60, int(m) % 60)


def _side(s):
    return "" if pd.isna(s) else ("BUY" if s > 0 else "SELL")


def _px(p):
    return "" if p is None or pd.isna(p) else "%.2f" % p


def format_report(r):
    L = ["Entry #5: backtest on Dukascopy bars (holdout included) against the bot's log", "",
         "%-10s %-8s %-14s | %-4s %-5s %10s | %-4s %-8s %10s | %-9s %8s" % (
             "date", "symbol", "status", "bt", "min", "bt price", "bot", "time", "bot price", "match", "diff bp")]
    for x in r.itertuples():
        match = "" if x.status != "both" else ("side+min" if x.same_minute else "side" if x.same_side else "OTHER SIDE")
        match = "FAULT" if x.bot_fault else match
        L.append("%-10s %-8s %-14s | %-4s %-5s %10s | %-4s %-8s %10s | %-9s %8s" % (
            x.date, x.symbol, x.status, _side(x.bt_side), _hm(x.bt_minute), _px(x.bt_price),
            _side(x.bot_side), x.bot_time, _px(x.bot_price), match, "" if pd.isna(x.diff_bp) else "%+.2f" % x.diff_bp))
    s = summarise(r)
    pct = lambda v: "n/a" if v is None else "%.0f%%" % (100 * v)
    num = lambda v: "n/a" if v is None else "%+.2f bp" % v
    L += ["", "Days in the log (per symbol): %d; both traded on %d; neither traded on %d" % (s["days"], s["both_traded"], s["neither_traded"]),
          "Of the days both traded: same side %s; same side and same entry minute %s" % (
              pct(s["same_side_share"]), pct(s["same_side_and_minute_share"])),
          "Mean price difference on same-side days: %s (positive = bot's fill worse); mean absolute %s" % (
              num(s["mean_diff_bp"]), num(s["mean_abs_diff_bp"])),
          "Backtest traded, bot did not: " + (", ".join(s["backtest_only"]) or "none"),
          "Bot traded, backtest did not: " + (", ".join(s["bot_only"]) or "none"),
          "No usable session in the bars (holiday, half day or data not downloaded yet): " + (", ".join(s["no_bars"]) or "none")]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Compare the Entry5 bot's log with the backtest, day by day.")
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--map", nargs="*", default=[], metavar="SYMBOL=pair",
                    help="broker symbol -> repo instrument, e.g. USTEC=usatechidxusd (default: fill_report's alias table)")
    ap.add_argument("--csv", help="write the per-day table here")
    a = ap.parse_args(argv)
    mapping = dict(m.split("=", 1) for m in a.map)
    for sym, pair in mapping.items():
        if pair not in cfg.INDICES:
            ap.error(f"--map {sym}={pair}: not one of {', '.join(cfg.INDICES)}")
    events, _ = fr.parse_files(a.logs)
    r = compare(events, mapping)
    print(format_report(r))
    if a.csv:
        r.to_csv(a.csv, index=False)


if __name__ == "__main__":
    main()
