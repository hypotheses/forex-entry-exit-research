#!/usr/bin/env python3
"""Turn the Entry5 bot's log into a measured cost per trade.

    python ctrader/fill_report.py LOGFILE [more log files] [--csv out.csv] [--json out.json]

Reads the `E5|...` lines the cBot prints (format: ctrader/LOGFORMAT.md, version 1), pairs every FILL with
its PLAN and EXIT, runs the safety checks and prints what a round trip really cost next to what the
backtest (research/src/run_idx_robust.py) assumed. Standard library only, Python 3.9+.

Exit code: 0 if every safety check passes, 1 if any fails, 2 if no E5 line was found.

How the log is read
  * `E5|` is searched anywhere in a line; whatever precedes it (cTrader's date, "| Info |") is ignored.
  * CRLF, blank lines, other text, unknown extra fields and unknown versions are tolerated.
  * Every line except START carries `symbol=`, so the logs of two instances can be mixed in one paste.
    A line without it (logs of the first draft of the format) gets the symbol of the nearest earlier
    line that has one, else the nearest later one.
  * The same line seen twice for the same symbol (overlapping copies) counts once. The bot never repeats
    an identical line on purpose.
  * Gaps are recomputed from the logged prices (fill - ref, signed so that positive = worse for the
    trader) rather than taken from the 2-decimal gap_pts/gap_bp fields; the logged fields are the
    fallback when a price is missing.

How a FILL finds its EXIT
  * An EXIT belongs to the earliest FILL of the same symbol and day that is at or before it, has the same
    side (EXIT side = side of the position being closed) and has no EXIT yet. So on a both-stops-filled
    day the EXIT reason=both_filled (side of the second position) goes to the second FILL and the
    session EXIT to the first. A FILL with no EXIT that day takes the next later-day EXIT of its side
    (reason=stale) if no FILL of a later day comes before it.
  * An EXIT with no FILL is reported as "entry not in this log" (after START recovered=position the FILL
    belongs to an earlier run). It fails no check unless it is after 16:00:59, or its reason is stale,
    both_filled or late_fill, which are faults whatever the entry was.

What is measured and what is left out
  * Fault trades are listed separately and are in none of the cost figures: a trade whose EXIT reason is
    both_filled or late_fill, a FILL at or after 15:55:00, and any FILL after the first good one of a day
    ("extra_fill"). They still fail their safety check (one fill per day / no fill after 15:55).
  * An EXIT with reason stale or stop_requested was not the normal session close: the trade's entry gap
    and entry spread count, its exit gap and exit spread do not, and it is not in the confidence interval.
  * session and early_close exits are measured.
  * A FILL the bot could not match to a plan has empty kind, level, ref, gap_pts and gap_bp. It is a trade
    for every safety check, but with no reference price it has no entry gap, so it is left out of the
    entry-gap statistics and of all the cost and confidence figures; it is counted as "entries_unattributed".

WARN codes. "Critical" (the safety check fails, dates shown) = money was or could have been at risk:
    close_failed        a position stayed open past the moment the bot wanted it closed
    both_filled         a second, unplanned position was open against the first
    late_fill           a position opened outside the entry window
    position_left_open  the bot stopped and left a position that nothing will close
    cancel_failed       the bot's own pending orders stayed live when it wanted them gone
    closed_externally   a position was closed by something else (manual close, stop-out, netting)
    exception           the bot's code threw; its state after that is not known
  Everything else is shown as a count only, because no position or order was left outside the plan:
    order_rejected, partial_fill (position smaller than planned, rest cancelled), orphan_order_cancelled
    (a stray order was found and removed within a second; had it filled it would show as late_fill or
    both_filled), wrong_timeframe, late_start, live_account, bad_parameters, volume_below_min,
    broker_early_close, foreign_position, calendar_out_of_range (all: no entries made), and the
    one-bar codes no_atr, bad_quote, market_closed, late_bar (no orders for that bar) and stale_bar (the
    last completed bar is not the one just before this bar; orders are placed from it all the same).
  A code this tool does not know is counted and mentioned under Notes.

Cost definition (basis points of price, 1 bp = 0.01 %)
  real cost per round trip = mean spread at entry / 2 + mean spread at exit / 2
                             + mean entry gap + mean exit gap
  backtest assumption      = median spread in the Dukascopy data (research/out/mg0/idx_info.csv)
                             + 2 x 0.1 index unit of slippage, in bp at the average fill price
"""
import argparse
import csv
import json
import math
import re
import sys

EVENTS = ("START", "PLAN", "FILL", "EXIT", "SKIP", "WARN")
# research/out/mg0/idx_info.csv: median spread in bp, and the unit the 0.1 slippage is expressed in
BACKTEST = {"NAS100": {"spread_bp": 1.27, "unit": 1.0},
            "SP500": {"spread_bp": 1.39, "unit": 0.1},
            "US30": {"spread_bp": 0.71, "unit": 1.0}}
SLIPPAGE_UNITS_PER_SIDE = 0.1          # research/src/config.py SLIPPAGE_PIPS_PER_SIDE
ALIASES = [("USATECHIDXUSD", "NAS100"), ("USA500IDXUSD", "SP500"), ("USA30IDXUSD", "US30"),
           ("NAS100", "NAS100"), ("USTECH", "NAS100"), ("USTEC", "NAS100"), ("US100", "NAS100"),
           ("NASDAQ", "NAS100"), ("NDX", "NAS100"),
           ("SPX500", "SP500"), ("US500", "SP500"), ("SP500", "SP500"), ("USA500", "SP500"),
           ("US30", "US30"), ("DJ30", "US30"), ("WS30", "US30"), ("USA30", "US30"), ("DJI", "US30")]
TRADES_PER_YEAR = 250
TARGET_HALF_WIDTH_BP = 0.25
MIN_TRADES_FOR_CI = 20
Z95 = 1.96
T_OPEN, T_LAST_ENTRY, T_EXIT_LIMIT = "09:30:00", "15:55:00", "16:00:59"
CRITICAL_WARNS = ("close_failed", "both_filled", "late_fill", "position_left_open", "cancel_failed",
                  "closed_externally", "exception")
OTHER_WARNS = ("order_rejected", "partial_fill", "orphan_order_cancelled", "wrong_timeframe", "late_start", "live_account",
               "bad_parameters", "volume_below_min", "broker_early_close", "foreign_position", "stale_bar",
               "calendar_out_of_range", "no_atr", "bad_quote", "market_closed", "late_bar")
FAULT_EXITS = ("both_filled", "late_fill")           # the trade is a fault: not in the cost measurement
UNMEASURED_EXITS = ("stale", "stop_requested")       # not a normal close: exit gap and spread left out
CHECKS = [("one_fill_per_day", "At most one FILL per day and symbol"),
          ("fill_has_exit", "Every FILL has an EXIT"),
          ("exit_by_1600", "Every EXIT by 16:00:59 New York, on the day of its FILL"),
          ("no_fill_on_skip_day", "No FILL on a SKIP day"),
          ("no_fill_after_1555", "No FILL at or after 15:55"),
          ("plan_in_window", "Every PLAN from 09:30 and before 15:55"),
          ("no_critical_warn", "No WARN that means money was or could have been at risk")]
TRADE_COLS = ["date", "symbol", "instrument", "side", "kind", "plan_time", "fill_time", "level", "ref", "fill",
              "entry_gap_pts", "entry_gap_bp", "entry_spread_pts", "entry_spread_bp", "vol_units",
              "exit_date", "exit_time", "exit_reason", "exit_ref", "exit", "exit_gap_pts", "exit_gap_bp",
              "exit_spread_pts", "exit_spread_bp", "total_gap_bp", "net", "ccy", "fault", "exit_measured", "entry_attributed",
              "plan_close", "plan_atr", "plan_buy", "plan_sell", "plan_bid", "plan_ask"]

_NUM = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?")
_EOL = re.compile(r"\r\n|\r|\n")


# ----------------------------------------------------------------------------------------- parsing
def num(s):
    """Invariant-culture number or None (empty / missing / not a number)."""
    if s is None:
        return None
    s = s.strip()
    return float(s) if _NUM.match(s) else None


def norm_time(s):
    m = _TIME.match((s or "").strip())
    if not m:
        return None
    return "%02d:%s:%s" % (int(m.group(1)), m.group(2), m.group(3) or "00")


def instrument(symbol):
    """Repo index name (NAS100 / SP500 / US30) for a broker symbol, or None."""
    s = re.sub(r"[^A-Z0-9]", "", (symbol or "").upper())
    for alias, inst in ALIASES:
        if s == alias:
            return inst
    for alias, inst in ALIASES:
        if s.startswith(alias):
            return inst
    for alias, inst in ALIASES:
        if alias in s:
            return inst
    return None


def parse(text):
    """Text of one log -> {"events": [...], "errors": [...]}. Events keep file order."""
    events, errors = [], []
    for ln, line in enumerate(_EOL.split(text), 1):
        i = line.find("E5|")
        if i < 0:
            continue
        body = line[i:].strip()
        parts = body.split("|")
        ev = parts[1].strip() if len(parts) > 1 else ""
        if ev not in EVENTS:
            errors.append({"line": ln, "text": body, "error": "unknown event"})
            continue
        version, rest = "", parts[2:]
        if rest and "=" not in rest[0]:
            version, rest = rest[0].strip(), rest[1:]
        fields, last = {}, None
        for p in rest:
            if "=" in p:
                k, v = p.split("=", 1)
                last = k.strip()
                fields[last] = v.strip()
            elif last is not None and p.strip():
                fields[last] += "|" + p.strip()      # a stray pipe inside free text
        date, time = None, None
        if ev != "START":
            date, time = (fields.get("date") or "").strip(), norm_time(fields.get("time"))
            if not _DATE.match(date) or time is None:
                errors.append({"line": ln, "text": body, "error": "missing or bad date/time"})
                continue
        if version != "v1":
            errors.append({"line": ln, "text": body, "error": "version is not v1 (line used anyway)"})
        events.append({"event": ev, "version": version, "symbol": (fields.get("symbol") or "").strip() or None,
                       "date": date, "time": time, "fields": fields, "line": ln, "text": body})
    ctx = None
    for e in events:                                   # symbol from the nearest earlier line that has one
        if e["symbol"]:
            ctx = e["symbol"]
        else:
            e["symbol"] = ctx
    ctx = None
    for e in reversed(events):                         # ... or the nearest later one
        if e["symbol"]:
            ctx = e["symbol"]
        else:
            e["symbol"] = ctx
    for e in events:
        if not e["symbol"]:
            e["symbol"] = "UNKNOWN"
    return {"events": dedupe(events), "errors": errors}


def dedupe(events):
    seen, out = set(), []
    for e in events:
        key = e["symbol"] + "\x00" + e["text"]
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out


def read_text(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


def parse_files(paths):
    events, errors = [], []
    for p in paths:
        r = parse(read_text(p))
        for x in r["events"] + r["errors"]:
            x["source"] = str(p)
        events += r["events"]
        errors += r["errors"]
    return dedupe(events), errors


# ----------------------------------------------------------------------------------------- statistics
def _sum(xs):
    s = 0.0
    for x in xs:
        s += x
    return s


def mean(xs):
    return _sum(xs) / len(xs) if xs else None


def quantile(xs, q):
    """Linear interpolation between order statistics (numpy's default)."""
    if not xs:
        return None
    s = sorted(xs)
    pos = (len(s) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def sd(xs):
    if len(xs) < 2:
        return None
    m = mean(xs)
    return math.sqrt(_sum([(x - m) * (x - m) for x in xs]) / (len(xs) - 1))


def _dist(xs, full):
    d = {"mean": mean(xs), "median": quantile(xs, 0.5)}
    if full:
        d["p90"] = quantile(xs, 0.9)
        d["worst"] = max(xs) if xs else None
    return d


def stats(rows, pts_key, bp_key, full=True):
    pts = [r[pts_key] for r in rows if r[pts_key] is not None]
    bp = [r[bp_key] for r in rows if r[bp_key] is not None]
    return {"n": len(bp), "pts": _dist(pts, full), "bp": _dist(bp, full)}


# ----------------------------------------------------------------------------------------- pairing
def _ts(e):
    return e["date"] + " " + e["time"]


def build_trades(events):
    """Pair FILL with PLAN and EXIT. Returns (trades, by_symbol, orphan_exits)."""
    dated = [e for e in events if e["event"] != "START"]
    order = sorted(range(len(dated)), key=lambda i: (dated[i]["date"], dated[i]["time"], i))
    by = {}
    for e in events:
        by.setdefault(e["symbol"], {"START": [], "PLAN": [], "FILL": [], "EXIT": [], "SKIP": [], "WARN": []})
    for i in order:
        by[dated[i]["symbol"]][dated[i]["event"]].append(dated[i])
    for e in events:
        if e["event"] == "START":
            by[e["symbol"]]["START"].append(e)
    trades, orphans = [], []
    for sym in sorted(by):
        fills, exits = by[sym]["FILL"], by[sym]["EXIT"]
        used = [False] * len(exits)
        match = [None] * len(fills)
        for k, f in enumerate(fills):                  # an exit on the same day, at or after the fill, same side
            for j, x in enumerate(exits):
                if not used[j] and x["date"] == f["date"] and x["time"] >= f["time"] and _same_side(f, x):
                    used[j], match[k] = True, x
                    break
        for k, f in enumerate(fills):                  # else an exit on a later day, before the next day's fill
            if match[k] is not None:
                continue
            nxt = None
            for g in fills[k + 1:]:
                if g["date"] > f["date"]:
                    nxt = _ts(g)
                    break
            for j, x in enumerate(exits):
                if not used[j] and x["date"] > f["date"] and (nxt is None or _ts(x) <= nxt) and _same_side(f, x):
                    used[j], match[k] = True, x
                    break
        orphans += [x for j, x in enumerate(exits) if not used[j]]
        good_day = set()                               # days that already have their one good fill
        for k, f in enumerate(fills):
            plan = None
            for p in by[sym]["PLAN"]:
                if p["date"] == f["date"] and p["time"] <= f["time"]:
                    plan = p
            t = _trade(sym, f, plan, match[k])
            if t["exit_reason"] in FAULT_EXITS:
                t["fault"] = t["exit_reason"]
            elif f["time"] >= T_LAST_ENTRY:
                t["fault"] = "late_fill"
            elif f["date"] in good_day:
                t["fault"] = "extra_fill"
            else:
                good_day.add(f["date"])
            t["entry_attributed"] = t["entry_gap_bp"] is not None
            t["exit_measured"] = (t["fault"] is None and t["entry_attributed"] and t["exit_time"] is not None
                                  and t["exit_reason"] not in UNMEASURED_EXITS)
            if not t["exit_measured"]:
                t["total_gap_bp"] = None
            trades.append(t)
    trades.sort(key=lambda t: (t["date"], t["fill_time"], t["symbol"]))
    return trades, by, orphans


def _same_side(f, x):
    a, b = _sign(f["fields"].get("side")), _sign(x["fields"].get("side"))
    return a is None or b is None or a == b


def _sign(side):
    s = (side or "").strip().upper()
    return 1 if s == "BUY" else -1 if s == "SELL" else None


def _bp(pts, px):
    return pts / px * 1e4 if pts is not None and px else None


def _trade(sym, f, plan, x):
    ff, pf, xf = f["fields"], (plan["fields"] if plan else {}), (x["fields"] if x else {})
    sg = _sign(ff.get("side"))
    fill, ref = num(ff.get("fill")), num(ff.get("ref"))
    if fill is not None and ref is not None and sg is not None:
        eg, egb = sg * (fill - ref), _bp(sg * (fill - ref), fill)
    else:
        eg, egb = num(ff.get("gap_pts")), num(ff.get("gap_bp"))
    es = num(ff.get("spread_pts"))
    t = {"date": f["date"], "symbol": sym, "instrument": instrument(sym),
         "side": (ff.get("side") or "").strip().upper() or None, "kind": (ff.get("kind") or "").strip().lower() or None,
         "plan_time": plan["time"] if plan else None, "fill_time": f["time"],
         "level": num(ff.get("level")), "ref": ref, "fill": fill,
         "entry_gap_pts": eg, "entry_gap_bp": egb, "entry_spread_pts": es, "entry_spread_bp": _bp(es, fill),
         "vol_units": num(ff.get("vol_units")),
         "exit_date": None, "exit_time": None, "exit_reason": None, "exit_ref": None, "exit": None,
         "exit_gap_pts": None, "exit_gap_bp": None, "exit_spread_pts": None, "exit_spread_bp": None,
         "total_gap_bp": None, "net": None, "ccy": None, "fault": None, "exit_measured": False,
         "entry_attributed": False}
    if x:
        xs = _sign(xf.get("side"))
        xs = sg if xs is None else xs
        ex, xref = num(xf.get("exit")), num(xf.get("ref"))
        if ex is not None and xref is not None and xs is not None:
            xg, xgb = xs * (xref - ex), _bp(xs * (xref - ex), ex)
        else:
            xg, xgb = num(xf.get("gap_pts")), num(xf.get("gap_bp"))
        sp = num(xf.get("spread_pts"))
        t.update({"exit_date": x["date"], "exit_time": x["time"], "exit_reason": (xf.get("reason") or "").strip() or None,
                  "exit_ref": xref, "exit": ex, "exit_gap_pts": xg, "exit_gap_bp": xgb,
                  "exit_spread_pts": sp, "exit_spread_bp": _bp(sp, ex),
                  "total_gap_bp": egb + xgb if egb is not None and xgb is not None else None,
                  "net": num(xf.get("net")), "ccy": (xf.get("ccy") or "").strip() or None})
    for k in ("close", "atr", "buy", "sell", "bid", "ask"):
        t["plan_" + k] = num(pf.get(k))
    return t


# ----------------------------------------------------------------------------------------- report
def _assumed(trades, inst):
    """What the backtest charges for a round trip on this instrument, at these trades' average fill price."""
    px = [t["fill"] for t in trades if t["fill"] is not None]
    if inst not in BACKTEST or not px:
        return None
    avg = mean(px)
    slip = SLIPPAGE_UNITS_PER_SIDE * BACKTEST[inst]["unit"] / avg * 1e4
    return {"spread_bp": BACKTEST[inst]["spread_bp"], "slip_bp_per_side": slip, "avg_fill_price": avg,
            "total_bp": BACKTEST[inst]["spread_bp"] + 2 * slip}


def _section(syms, by, trades, assumed, inst, orphans):
    every = [t for t in trades if t["symbol"] in syms]
    sound = [t for t in every if t["fault"] is None]
    tr = [t for t in sound if t["entry_attributed"]]       # the measured trades
    xr = [t for t in tr if t["exit_measured"]]             # ... whose exit is a normal close
    seen, traded, skipped, reasons, warns, crit = set(), set(), set(), {}, {}, {}
    exit_only = {x["symbol"] + " " + x["date"] for x in orphans if x["symbol"] in syms}
    for s in syms:
        for kind in ("PLAN", "FILL", "EXIT", "SKIP", "WARN"):
            for e in by[s][kind]:
                seen.add(s + " " + e["date"])
        for e in by[s]["FILL"]:
            traded.add(s + " " + e["date"])
        for e in by[s]["SKIP"]:
            skipped.add(s + " " + e["date"])
            reasons.setdefault((e["fields"].get("reason") or "").strip() or "unknown", set()).add(s + " " + e["date"])
        for e in by[s]["WARN"]:
            c = (e["fields"].get("code") or "").strip() or "unknown"
            warns[c] = warns.get(c, 0) + 1
            if c in CRITICAL_WARNS:
                crit[c] = crit.get(c, 0) + 1
    exit_only -= traded
    ent, exi = stats(tr, "entry_gap_pts", "entry_gap_bp"), stats(xr, "exit_gap_pts", "exit_gap_bp")
    se = stats(tr, "entry_spread_pts", "entry_spread_bp", full=False)
    sx = stats(xr, "exit_spread_pts", "exit_spread_bp", full=False)
    parts = [se["bp"]["mean"], sx["bp"]["mean"], ent["bp"]["mean"], exi["bp"]["mean"]]
    real = None if None in parts else parts[0] / 2 + parts[1] / 2 + parts[2] + parts[3]
    # backtest assumption: this symbol's, or the trade-weighted average over symbols for the overall section
    n_by = {s: len([t for t in tr if t["symbol"] == s]) for s in syms}
    live = [s for s in syms if n_by[s] > 0]
    a_total = a_spread = a_slip = a_px = None
    if live and all(assumed.get(s) for s in live):
        w = _sum([n_by[s] for s in live])
        a_total = _sum([n_by[s] * assumed[s]["total_bp"] for s in live]) / w
        a_spread = _sum([n_by[s] * assumed[s]["spread_bp"] for s in live]) / w
        a_slip = _sum([n_by[s] * assumed[s]["slip_bp_per_side"] for s in live]) / w
        a_px = assumed[live[0]]["avg_fill_price"] if len(live) == 1 else None
    diff = real - a_total if real is not None and a_total is not None else None
    tg = [t["total_gap_bp"] for t in tr if t["total_gap_bp"] is not None]
    s_, n = sd(tg), len(tg)
    half = Z95 * s_ / math.sqrt(n) if s_ is not None else None
    few = n < MIN_TRADES_FOR_CI
    q = Z95 * s_ / TARGET_HALF_WIDTH_BP if s_ is not None else None
    need = max(MIN_TRADES_FOR_CI, int(math.ceil(q * q))) if q is not None else None
    more = max(0, need - n) if need is not None else None
    return {
        "symbols": list(syms), "instrument": inst,
        "days_seen": len(seen), "days_traded": len(traded), "days_skipped": len(skipped),
        "days_no_fill": len(seen - traded - skipped - exit_only), "days_exit_only": len(exit_only),
        "skipped_by_reason": {k: len(v) for k, v in sorted(reasons.items())},
        "warnings_by_code": dict(sorted(warns.items())),
        "critical_warnings_by_code": dict(sorted(crit.items())),
        "trades": len(tr), "fault_trades": len(every) - len(sound), "entries_unattributed": len(sound) - len(tr),
        "exits_measured": len(xr),
        "exits_excluded": len([t for t in tr if t["exit_time"] is not None and not t["exit_measured"]]),
        "entry_gap": {"all": ent,
                      "stop": stats([t for t in tr if t["kind"] == "stop"], "entry_gap_pts", "entry_gap_bp"),
                      "market": stats([t for t in tr if t["kind"] == "market"], "entry_gap_pts", "entry_gap_bp")},
        "exit_gap": exi, "spread_entry": se, "spread_exit": sx,
        "cost": {"half_spread_entry_bp": parts[0] / 2 if parts[0] is not None else None,
                 "half_spread_exit_bp": parts[1] / 2 if parts[1] is not None else None,
                 "entry_gap_bp": parts[2], "exit_gap_bp": parts[3], "real_bp": real,
                 "assumed_bp": a_total, "assumed_spread_bp": a_spread, "assumed_slip_bp_per_side": a_slip,
                 "avg_fill_price": a_px, "diff_bp": diff, "trades_per_year": TRADES_PER_YEAR,
                 "diff_pct_per_year": diff * TRADES_PER_YEAR / 100 if diff is not None else None,
                 "diff_usd_per_100k_per_year": diff / 1e4 * TRADES_PER_YEAR * 100000 if diff is not None else None},
        "ci95": {"n": n, "mean_bp": mean(tg), "sd_bp": s_, "half_width_bp": half, "too_few": few,
                 "low_bp": None if few or half is None else mean(tg) - half,
                 "high_bp": None if few or half is None else mean(tg) + half,
                 "target_half_width_bp": TARGET_HALF_WIDTH_BP, "trades_needed": need, "more_trades_needed": more,
                 "more_days_needed": int(math.ceil(more / len(live))) if more is not None and live else None},
    }


def _checks(by, trades, orphans):
    off = {cid: [] for cid, _ in CHECKS}

    def add(cid, sym, date, detail):
        off[cid].append({"symbol": sym, "date": date, "detail": detail})

    for sym in sorted(by):
        b = by[sym]
        per_day = {}
        for f in b["FILL"]:
            per_day[f["date"]] = per_day.get(f["date"], 0) + 1
            if f["time"] >= T_LAST_ENTRY:
                add("no_fill_after_1555", sym, f["date"], "FILL at " + f["time"])
        for d in sorted(per_day):
            if per_day[d] > 1:
                add("one_fill_per_day", sym, d, str(per_day[d]) + " FILLs")
        for d in sorted(per_day):
            for s in b["SKIP"]:
                # already_traded is expected after the day's trade; a FILL after it is not
                r = (s["fields"].get("reason") or "").strip()
                if s["date"] == d and (r != "already_traded" or any(
                        f["date"] == d and f["time"] > s["time"] for f in b["FILL"])):
                    add("no_fill_on_skip_day", sym, d, "SKIP " + (r or "unknown") + " at " + s["time"])
                    break
        for p in b["PLAN"]:
            if p["time"] < T_OPEN or p["time"] >= T_LAST_ENTRY:
                add("plan_in_window", sym, p["date"], "PLAN at " + p["time"])
        for w in b["WARN"]:
            c = (w["fields"].get("code") or "").strip()
            if c in CRITICAL_WARNS:
                add("no_critical_warn", sym, w["date"], c + " at " + w["time"])
    for t in trades:
        if t["exit_time"] is None:
            add("fill_has_exit", t["symbol"], t["date"], "FILL at " + t["fill_time"] + " has no EXIT")
        elif t["exit_date"] > t["date"]:
            add("exit_by_1600", t["symbol"], t["date"], "EXIT on " + t["exit_date"] + " at " + t["exit_time"])
        elif t["exit_time"] > T_EXIT_LIMIT:
            add("exit_by_1600", t["symbol"], t["date"], "EXIT at " + t["exit_time"])
        if t["exit_reason"] == "late_fill" and t["fill_time"] < T_LAST_ENTRY:
            add("no_fill_after_1555", t["symbol"], t["date"], "FILL at " + t["fill_time"] + " closed as late_fill")
    for x in orphans:
        r = (x["fields"].get("reason") or "").strip()
        if x["time"] > T_EXIT_LIMIT:
            add("exit_by_1600", x["symbol"], x["date"], "EXIT at " + x["time"] + " (entry not in this log)")
        elif r == "stale":
            add("exit_by_1600", x["symbol"], x["date"], "stale EXIT at " + x["time"] + " (position from an earlier day; entry not in this log)")
        if r == "both_filled":
            add("one_fill_per_day", x["symbol"], x["date"], "EXIT both_filled at " + x["time"] + " (entry not in this log)")
        if r == "late_fill":
            add("no_fill_after_1555", x["symbol"], x["date"], "EXIT late_fill at " + x["time"] + " (entry not in this log)")
    for v in off.values():
        v.sort(key=lambda o: (o["date"], o["symbol"], o["detail"]))
    return [{"id": cid, "title": title, "pass": not off[cid], "offenders": off[cid]} for cid, title in CHECKS]


def report(events):
    """Events (from parse / parse_files) -> everything, as plain dicts. Same fields as the web page's E5Report.report."""
    trades, by, orphans = build_trades(events)
    syms = sorted(by)
    assumed = {s: _assumed([t for t in trades if t["symbol"] == s and t["fault"] is None and t["entry_attributed"]],
                           instrument(s)) for s in syms}
    checks = _checks(by, trades, orphans)
    notes = []
    for s in syms:
        if s == "UNKNOWN":
            notes.append("Some lines could not be given a symbol (no START/FILL/EXIT line in the same log).")
        elif instrument(s) is None:
            notes.append("Symbol " + s + " is not in the alias table: no backtest assumption to compare with.")
        for c in sorted({(w["fields"].get("code") or "").strip() for w in by[s]["WARN"]}):
            if c not in CRITICAL_WARNS and c not in OTHER_WARNS:
                notes.append("WARN code not known to this tool (counted, not treated as critical): " + s + " " + (c or "(empty)"))
    orphan_exits = []
    for x in orphans:
        rec = any((e["fields"].get("recovered") or "").strip() == "position" for e in by[x["symbol"]]["START"])
        orphan_exits.append({"symbol": x["symbol"], "date": x["date"], "time": x["time"],
                             "reason": (x["fields"].get("reason") or "").strip() or None, "recovered_position": rec})
        notes.append("EXIT " + x["symbol"] + " " + x["date"] + " " + x["time"] + ": entry not in this log" + (
            " (START says recovered=position: the FILL belongs to an earlier run)" if rec else ""))
    for t in trades:
        if t["plan_time"] is None:
            notes.append("FILL with no PLAN in the log: " + t["symbol"] + " " + t["date"] + " " + t["fill_time"])
    return {"format_version": 1, "events": len(events),
            "symbols": {s: _section([s], by, trades, assumed, instrument(s), orphans) for s in syms},
            "overall": _section(syms, by, trades, assumed, None, orphans), "checks": checks,
            "all_pass": all(c["pass"] for c in checks), "notes": notes, "trades": trades,
            "fault_trades": [t for t in trades if t["fault"] is not None], "orphan_exits": orphan_exits}


# ----------------------------------------------------------------------------------------- text output
def _f(x, nd=2, sign=False):
    if x is None:
        return "n/a"
    return ("%+.*f" if sign else "%.*f") % (nd, x)


def _gap_row(label, st):
    p, b = st["pts"], st["bp"]
    return "  %-18s %4d  %8s %8s %8s %8s   %7s %7s %7s %7s" % (
        label, st["n"], _f(p["mean"]), _f(p["median"]), _f(p.get("p90")), _f(p.get("worst")),
        _f(b["mean"]), _f(b["median"]), _f(b.get("p90")), _f(b.get("worst")))


def _spread_row(label, st):
    return "  %-18s %4d  %8s %8s %8s %8s   %7s %7s" % (
        label, st["n"], _f(st["pts"]["mean"]), _f(st["pts"]["median"]), "", "", _f(st["bp"]["mean"]), _f(st["bp"]["median"]))


def format_section(title, sec, checks, only_symbol=None, faults=()):
    L = ["", "=" * 100, title, "=" * 100]
    unit = "days" if only_symbol else "symbol-days"
    L.append("Days (%s): seen %d, traded %d, skipped %d, neither traded nor skipped %d%s" % (
        unit, sec["days_seen"], sec["days_traded"], sec["days_skipped"], sec["days_no_fill"],
        ", exit only (entry not in this log) %d" % sec["days_exit_only"] if sec["days_exit_only"] else ""))
    L.append("  skipped by reason: " + (", ".join("%s %d" % kv for kv in sec["skipped_by_reason"].items()) or "none"))
    L.append("  critical warnings: " + (", ".join("%s %d" % kv for kv in sec["critical_warnings_by_code"].items()) or "none"))
    L.append("  other warnings (counts only): " + (", ".join(
        "%s %d" % kv for kv in sec["warnings_by_code"].items() if kv[0] not in CRITICAL_WARNS) or "none"))
    L.append("Safety checks")
    for c in checks:
        offs = [o for o in c["offenders"] if only_symbol is None or o["symbol"] == only_symbol]
        L.append("  %s  %s" % ("FAIL" if offs else "PASS", c["title"]))
        for o in offs:
            L.append("        %s %s: %s" % (o["date"], o["symbol"], o["detail"]))
    L.append("Measurement: %d trade%s (gap = how much worse than the reference price; positive = worse)" % (
        sec["trades"], "" if sec["trades"] == 1 else "s"))
    if sec["fault_trades"]:
        L.append("  %d fault trade%s left out of every figure below:" % (sec["fault_trades"], "" if sec["fault_trades"] == 1 else "s"))
        for t in faults:
            L.append("        %s %s: %s, FILL %s at %s, EXIT %s" % (t["date"], t["symbol"], t["fault"], t["side"] or "?", t["fill_time"],
                     (t["exit_time"] + " reason " + (t["exit_reason"] or "?")) if t["exit_time"] else "none"))
    if sec["entries_unattributed"]:
        L.append("  %d trade%s with an entry the bot could not match to a plan (no reference price) left out of every figure below;"
                 " still counted in the safety checks" % (sec["entries_unattributed"], "" if sec["entries_unattributed"] == 1 else "s"))
    if sec["exits_excluded"]:
        L.append("  %d exit%s with reason stale / stop_requested left out of the exit gap, exit spread and confidence interval"
                 " (not a normal close); the entry is counted" % (sec["exits_excluded"], "" if sec["exits_excluded"] == 1 else "s"))
    L.append("  %-18s %4s  %8s %8s %8s %8s   %7s %7s %7s %7s" % (
        "", "n", "mean", "median", "90th", "worst", "mean", "median", "90th", "worst"))
    L.append("  %-18s %4s  %35s   %31s" % ("", "", "---------- price points ----------", "------- basis points -------"))
    L.append(_gap_row("entry gap, all", sec["entry_gap"]["all"]))
    L.append(_gap_row("entry gap, stop", sec["entry_gap"]["stop"]))
    L.append(_gap_row("entry gap, market", sec["entry_gap"]["market"]))
    L.append(_gap_row("exit gap", sec["exit_gap"]))
    L.append(_spread_row("spread at entry", sec["spread_entry"]))
    L.append(_spread_row("spread at exit", sec["spread_exit"]))
    c = sec["cost"]
    L.append("Real cost per round trip (bp of price)")
    L.append("  half the spread at entry %8s" % _f(c["half_spread_entry_bp"]))
    L.append("  half the spread at exit  %8s" % _f(c["half_spread_exit_bp"]))
    L.append("  mean entry gap           %8s" % _f(c["entry_gap_bp"]))
    L.append("  mean exit gap            %8s" % _f(c["exit_gap_bp"]))
    L.append("  REAL COST                %8s bp" % _f(c["real_bp"]))
    if c["assumed_bp"] is None:
        L.append("  backtest assumed              n/a (no trades, or symbol not in the alias table)")
    else:
        at = (" at average fill price %s" % _f(c["avg_fill_price"], 1)) if c["avg_fill_price"] is not None else ", trade-weighted over symbols"
        L.append("  backtest assumed         %8s bp  (spread %s + 2 x %s slippage%s)" % (
            _f(c["assumed_bp"]), _f(c["assumed_spread_bp"]), _f(c["assumed_slip_bp_per_side"], 3), at))
        L.append("  DIFFERENCE               %8s bp  (positive = real trading costs more than the backtest assumed)" % _f(c["diff_bp"], 2, True))
        if c["diff_bp"] is not None:
            L.append("  what that is worth over a year of %d trades: %s %% of the money traded = %s dollars per $100,000 traded" % (
                c["trades_per_year"], _f(c["diff_pct_per_year"], 2, True), _f(c["diff_usd_per_100k_per_year"], 0, True)))
    ci = sec["ci95"]
    L.append("How sure (entry gap + exit gap per trade, %d trades with both)" % ci["n"])
    if ci["too_few"]:
        L.append("  mean %s bp; too few trades (fewer than %d) for a 95%% confidence interval" % (_f(ci["mean_bp"]), MIN_TRADES_FOR_CI))
    else:
        L.append("  mean %s bp, 95%% confidence interval %s to %s bp (normal approximation)" % (
            _f(ci["mean_bp"]), _f(ci["low_bp"]), _f(ci["high_bp"])))
    if ci["trades_needed"] is None:
        L.append("  trades needed to pin the cost to +/-%.2f bp: unknown until there are at least 2 trades" % TARGET_HALF_WIDTH_BP)
    else:
        L.append("  to pin the cost to +/-%.2f bp: about %d trades in all, so %d more trading day%s%s" % (
            TARGET_HALF_WIDTH_BP, ci["trades_needed"], ci["more_days_needed"], "" if ci["more_days_needed"] == 1 else "s",
            " (rough: the spread of the gaps is itself uncertain on so few trades)" if ci["too_few"] else ""))
    return "\n".join(L)


def format_report(rep, errors=()):
    L = ["Entry5 fill report: %d E5 lines, %d trades measured, %d fault trades, symbols: %s" % (
        rep["events"], rep["overall"]["trades"], len(rep["fault_trades"]), ", ".join(rep["symbols"]) or "none")]
    for s, sec in rep["symbols"].items():
        inst = sec["instrument"]
        L.append(format_section("%s  (backtest instrument: %s)" % (s, inst or "unknown"), sec, rep["checks"], only_symbol=s,
                                faults=[t for t in rep["fault_trades"] if t["symbol"] == s]))
    L.append(format_section("OVERALL  (all symbols)", rep["overall"], rep["checks"], faults=rep["fault_trades"]))
    if rep["notes"] or errors:
        L += ["", "Notes"] + ["  " + n for n in rep["notes"]]
        L += ["  line %s: %s: %s" % (e.get("line"), e["error"], e["text"][:80]) for e in errors]
    L += ["", "SAFETY CHECKS: " + ("ALL PASS" if rep["all_pass"] else "FAIL (" + ", ".join(
        c["title"] for c in rep["checks"] if not c["pass"]) + ")")]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Measured cost per trade from the Entry5 bot's log.")
    ap.add_argument("logs", nargs="+", help="log file(s) copied from cTrader")
    ap.add_argument("--csv", help="write the per-trade table here")
    ap.add_argument("--json", help="write everything here")
    a = ap.parse_args(argv)
    events, errors = parse_files(a.logs)
    rep = report(events)
    print(format_report(rep, errors))
    if a.csv:
        with open(a.csv, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=TRADE_COLS)
            w.writeheader()
            for t in rep["trades"]:
                w.writerow({k: ("" if t[k] is None else t[k]) for k in TRADE_COLS})
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(dict(rep, errors=errors, sources=[str(p) for p in a.logs]), fh, indent=1)
    if not events:
        print("No E5 lines found in the input.", file=sys.stderr)
        return 2
    return 0 if rep["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
