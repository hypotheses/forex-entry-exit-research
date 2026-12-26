"""Build docs/data.js for the results dashboard (GitHub Pages) from the result tables in out/.

Run from research/:  .venv/bin/python src/build_dashboard.py
Tables that were only printed during the research (not saved as CSV) are entered by hand below.
"""
import json
import math
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT, DOCS = ROOT / "out", ROOT.parent / "docs"
MAJ2 = "EURUSD, GBPUSD"
ALL28 = ("AUDCAD AUDCHF AUDJPY AUDNZD AUDUSD CADCHF CADJPY CHFJPY EURAUD EURCAD EURCHF EURGBP EURJPY EURNZD EURUSD "
         "GBPAUD GBPCAD GBPCHF GBPJPY GBPNZD GBPUSD NZDCAD NZDCHF NZDJPY NZDUSD USDCAD USDCHF USDJPY").replace(" ", ", ")
BOOK = "41 entries from Davey's book at their default parameters (see Strategy definitions)"
TREND_H1 = "1-hour EMA(10) vs EMA(40)"


def clean(v):
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return None
        return round(v, 3)
    if hasattr(v, "item"):
        return clean(v.item())
    return v


def table(df):
    return {"cols": list(df.columns), "rows": [[clean(v) for v in r] for r in df.itertuples(index=False, name=None)]}


def csv(name, drop=(), rename=None, where=None):
    df = pd.read_csv(OUT / name)
    if where is not None:
        df = where(df)
    df = df.drop(columns=[c for c in drop if c in df.columns])
    return df.rename(columns=rename or {})


def inline(cols, rows):
    return pd.DataFrame(rows, columns=cols)


DROP = ("profit_factor", "pf", "long_avg", "short_avg", "avg_abs_move", "total_pips", "total", "max_dd", "avg_win", "avg_loss", "best")
D = []


def add(id, group, name, strategy, params, pairs, bars, df, unit="pips", verdict="", session="London-New York overlap", min_trades=100):
    tcol = next((c for c in ("t_stat", "t_pooled", "t") if c in df.columns), None)
    acol = next((c for c in ("avg_R", "avg_pips", "avg_bp") if c in df.columns), None)
    ok = df[df["trades"] >= min_trades] if "trades" in df.columns else df
    s = {"n": int(len(ok))}
    if acol:
        s["pos"] = int((ok[acol] > 0).sum())
        s["med"] = clean(float(ok[acol].median()))
    if tcol:
        s["sigpos"], s["signeg"] = int((ok[tcol] > 2).sum()), int((ok[tcol] < -2).sum())
        s["best_t"] = clean(float(ok[tcol].max())) if len(ok) else None
    D.append({"id": id, "group": group, "name": name, "strategy": strategy, "params": params, "pairs": pairs, "bars": bars,
              "session": session, "unit": unit, "verdict": verdict, "tcol": tcol, "acol": acol, "min_trades": min_trades,
              "summary": s, **table(df)})


# ------------------------------------------------------------------ book entries on EURUSD and GBPUSD
add("book_m5", "Book entries", "Book entries, 5-minute bars", BOOK,
    f"Raw and filtered by {TREND_H1}. Exits: 12 bars; session end with no stop, 3 ATR stop or 6 ATR stop (ATR 14, 5-minute).",
    MAJ2, "5-minute", csv("all_entries_exits.csv", DROP),
    verdict="No entry profitable. Losses are about the cost of a trade.")
add("book_m1", "Book entries", "Book entries, 1-minute bars", BOOK,
    f"Raw and with {TREND_H1}. Exits: 12 bars, 60 bars, session end, session end with 3 ATR stop.",
    MAJ2, "1-minute", csv("all_entries_m1.csv", DROP), verdict="Worst timeframe: costs dominate a 5-pip move.")
add("book_m15", "Book entries", "Book entries, 15-minute bars", BOOK,
    f"Raw and with {TREND_H1}. Exits: 4 bars, 8 bars, session end, session end with 3 ATR stop.",
    MAJ2, "15-minute", csv("all_entries_m15.csv", DROP), verdict="Same as 5-minute: nothing significant.")
add("book_h1", "Book entries", "Book entries, 1-hour bars, 4-hour trend", BOOK,
    "Raw and with 4-hour EMA(10/40) trend. Overlap only (2 bars, session end, 3 ATR stop) and all day (4, 12, 24 bars; 24 bars with 3 ATR stop).",
    MAJ2, "1-hour", csv("all_entries_h1.csv", DROP), session="Overlap, and all day",
    verdict="A few isolated positives on one pair; none confirmed on the other.")
add("book_h4", "Book entries", "Book entries, 4-hour bars, daily trend", BOOK,
    "Raw and with daily EMA(10/40) trend. Holds of 1, 3, 6, 12 and 30 bars; 12 bars with 3 ATR stop. Any hour; financing not modelled.",
    MAJ2, "4-hour", csv("all_entries_h4.csv", DROP), session="All day",
    verdict="Entry #29 on EURUSD looked significant, then failed robustness checks (see case study).")
add("book_adx", "Book entries", "Book entries with an ADX filter", BOOK,
    f"ADX(14) band at the signal bar: below 20, 20-30, above 30; measured on 5-minute and on 1-hour bars. Raw and with {TREND_H1}. Exits: 12 bars, session end.",
    MAJ2, "5-minute", csv("all_entries_adx.csv", DROP), verdict="ADX sorts results in a sensible direction but creates no edge.")
add("book_28_m5", "Book entries", "Book entries on 28 pairs, 5-minute bars", BOOK,
    f"Raw and with {TREND_H1}. Exits: 12 bars, session end. Pooled across pairs; t-statistic on daily totals.",
    ALL28, "5-minute", csv("mg0/u_entries5.csv"), unit="bp", verdict="Every configuration negative; 162 of 164 significantly so.")
add("book_28_h4", "Book entries", "Book entries on 28 pairs, 4-hour bars", BOOK,
    "Raw and with daily EMA(10/40) trend. Holds of 6 and 30 bars, any hour, 0.5 pip a night financing.",
    ALL28, "4-hour", csv("mg0/u_entries4h.csv"), unit="bp", session="All day", verdict="Every configuration negative.")
add("eurgbp_book", "Book entries", "Book entries on EURGBP, 5-minute bars", BOOK,
    f"Raw and with {TREND_H1}. Exits: 12 bars, session end. Commission 0.55 pip.",
    "EURGBP", "5-minute", csv("eurgbp_entries.csv", DROP), verdict="None positive: EURGBP moves too little for its spread.")

# ------------------------------------------------------------------ baseline and direct trend
add("baseline", "Trend and baseline", "Baseline: 1-hour trend with 5-minute breakout",
    "Trade in the direction of the 1-hour trend when the 5-minute close breaks the prior 10-bar high or low",
    f"{TREND_H1}; 10-bar breakout; exit after 12 bars or at session end. Controls: no commission/slippage; random direction on the same bars.",
    MAJ2, "5-minute", inline(["pair", "run", "trades", "win_%", "avg_pips", "profit_factor", "max_dd_pips"], [
        ["eurusd", "baseline", 4095, 43.1, -1.83, 0.72, 7533], ["eurusd", "no commission or slippage", 4095, 46.3, -0.93, 0.84, 3921],
        ["eurusd", "random direction", 4095, 46.4, -0.74, 0.87, 3263], ["gbpusd", "baseline", 4005, 43.8, -1.70, 0.80, 7029],
        ["gbpusd", "no commission or slippage", 4005, 46.0, -0.80, 0.90, 3591], ["gbpusd", "random direction", 4005, 45.8, -1.25, 0.85, 5456]]),
    verdict="Loses about the cost of trading; no better than random direction.")
add("trend_direct", "Trend and baseline", "Higher-timeframe trend with no entry rule",
    "One trade a day: enter at the start of the overlap in the trend direction, close at the end",
    "Trend = EMA(10) vs EMA(40) on completed 1-hour or 4-hour bars. Controls: against the trend, always long, always short.",
    MAJ2, "5-minute", inline(["pair", "rule", "trades", "win_%", "avg_pips", "t_stat", "years_positive"], [
        ["eurusd", "with 1-hour trend", 2334, 48.8, -1.61, -2.38, "2/9"], ["eurusd", "with 4-hour trend", 2330, 47.0, -2.42, -3.59, "0/9"],
        ["eurusd", "both trends agree", 1700, 47.8, -2.32, -2.99, "2/9"], ["eurusd", "against 1-hour trend", 2334, 47.0, -0.73, -1.09, "4/9"],
        ["eurusd", "against 4-hour trend", 2330, 48.7, 0.08, 0.12, "4/9"], ["eurusd", "always long", 2336, 48.5, -0.74, -1.09, "2/9"],
        ["eurusd", "always short", 2336, 47.2, -1.60, -2.37, "2/9"], ["gbpusd", "with 1-hour trend", 2334, 48.2, -0.13, -0.14, "5/9"],
        ["gbpusd", "with 4-hour trend", 2330, 49.1, -0.37, -0.41, "3/9"], ["gbpusd", "both trends agree", 1675, 48.8, 0.31, 0.29, "5/9"],
        ["gbpusd", "against 1-hour trend", 2334, 47.2, -3.39, -3.74, "3/9"], ["gbpusd", "against 4-hour trend", 2330, 46.2, -3.14, -3.46, "1/9"],
        ["gbpusd", "always long", 2336, 47.9, -1.23, -1.36, "3/9"], ["gbpusd", "always short", 2336, 47.4, -2.28, -2.52, "1/9"]]),
    verdict="GBPUSD carries its trend through the overlap by about 1.5 pips, less than the cost. EURUSD leans the other way.")
add("trend_trail", "Trend and baseline", "Trend following with a trailing stop, no target",
    "S1: 5-minute breakout with 1-hour trend. S2: 1-hour close beyond the prior 20 bars with 4-hour trend. S3: 4-hour close beyond the prior 20 bars with daily trend",
    "Exit only on a trailing stop of 1 to 5 ATR behind the best price. Held overnight. Financing not modelled.",
    MAJ2, "5-minute, 1-hour, 4-hour", csv("trend_trail.csv", DROP), session="Entries in overlap or any hour; held until stopped",
    verdict="A third of trades win and winners are larger, but not enough to pay for the losers.")
add("trend_28", "Trend and baseline", "Trend following on 28 pairs",
    "Close beyond the prior 20 (or 55) bars in the direction of the higher-timeframe trend; exit only on a trailing stop",
    "1-hour breakout with 4-hour trend; 4-hour breakout with daily trend, with 55 bars, and with no trend filter. Trail 2, 3, 5, 8 ATR. 0.5 pip a night financing.",
    ALL28, "1-hour, 4-hour", csv("mg0/u_trend.csv"), unit="bp", session="All day",
    verdict="All 16 versions significantly negative; no version positive in more than 2 of 9 years.")

# ------------------------------------------------------------------ indicators
add("stoch", "Indicators", "Stochastic 30-10-10",
    "K crosses D; K crosses D from below 20 / above 80; K leaves the oversold / overbought zone",
    f"Stochastic(30, 10, 10). Raw and with {TREND_H1}. Exits: about 1-2 hours (12 / 4 / 2 bars), session end.",
    MAJ2, "5-minute, 15-minute, 1-hour", csv("stochastic_30_10_10.csv", DROP),
    verdict="Loses the cost of a trade on 5- and 15-minute bars. One 1-hour GBPUSD result at t = 2.0, not confirmed on EURUSD.")
add("macd_stoch", "Indicators", "MACD combined with stochastic",
    "A: MACD side + stochastic cross. B: A only at stochastic extremes. C: MACD and stochastic cross within 5 bars. D: 1-hour MACD side + stochastic cross at extremes",
    "MACD(12, 26, 9); stochastic 14-3-3 and 30-10-10. Exits: about 1-2 hours, session end.",
    MAJ2, "5-minute, 15-minute, 1-hour", csv("macd_stochastic.csv", DROP), verdict="No combination significantly profitable.")

# ------------------------------------------------------------------ exits and risk rules
add("trailing", "Exits and risk rules", "Trailing stop on every entry", "All 41 book entries with a trailing stop",
    f"Trail 2, 3, 5, 8 ATR (5-minute ATR at entry); also 3 ATR fixed then 5 ATR trail. Compared with 12 bars and session end. Raw and with {TREND_H1}.",
    MAJ2, "5-minute", csv("trailing_stop.csv", DROP), verdict="Makes losses smaller and more frequent; the average is unchanged.")
add("breakeven", "Exits and risk rules", "Move the stop to break-even", "All 41 book entries with a break-even stop",
    "Stop moved to the entry price after a move of 1, 2 or 3 ATR in favour; with and without a 3 ATR initial stop; 12-bar and session-end exits.",
    MAJ2, "5-minute", csv("breakeven.csv", DROP), verdict="Cuts the average loss, but removes as much from the winners.")
add("daystop", "Exits and risk rules", "Stop for the day or week after losses", "Baseline strategy with loss-based trading halts",
    "Stop for the day after a losing first trade; stop for the week after two losing days in a row.",
    MAJ2, "5-minute", inline(["pair", "rule", "trades", "avg_pips", "total_pips", "max_dd_pips"], [
        ["eurusd", "no rule", 4095, -1.83, -7505, 7533], ["eurusd", "stop day after first loss", 3097, -1.71, -5294, 5326],
        ["eurusd", "stop week after 2 losing days", 3006, -1.68, -5050, 5079], ["eurusd", "both", 2179, -1.41, -3073, 3114],
        ["gbpusd", "no rule", 4005, -1.70, -6808, 7029], ["gbpusd", "stop day after first loss", 3060, -1.57, -4810, 5000],
        ["gbpusd", "stop week after 2 losing days", 2959, -1.69, -5010, 5231], ["gbpusd", "both", 2143, -1.88, -4036, 4226]]),
    verdict="Total loss falls only because fewer trades are taken; a loss does not predict the next loss.")

# ------------------------------------------------------------------ fades and mean reversion
lim = pd.concat([csv("limit_fade_eurusd_gbpusd.csv", DROP), csv("limit_fade_eurgbp.csv", DROP)], ignore_index=True)
add("limit_fade", "Fades and mean reversion", "Fading with limit orders",
    "F1: limits at SMA(20) +/- k ATR. F2: limits k ATR from the last close. F3: limits at the 20-bar low and high",
    f"k = 1.5, 2.5 (F1); 1, 2, 3 (F2). Filters: none, with {TREND_H1}, 1-hour ADX below 20. Exits: 60 minutes; session end; target at the average with 3 ATR stop. Fills simulated on 1-minute bid/ask bars.",
    "EURUSD, GBPUSD, EURGBP", "5-minute levels, 1-minute fills", lim,
    verdict="Saving the entry spread is cancelled by adverse selection: limits fill when price is moving against them.")
add("eurgbp_mr", "Fades and mean reversion", "EURGBP mean reversion, 1-hour and 4-hour",
    "Fade a close more than z standard deviations from its n-bar average; hold a fixed number of bars",
    "n = 20, 50; z = 2.0, 2.5; holds of 6, 12, 24 bars (1-hour) and 3, 6, 12 bars (4-hour). Commission 0.55 pip.",
    "EURGBP", "1-hour, 4-hour", csv("eurgbp_meanrev.csv", DROP), session="All day",
    verdict="4-hour version positive at 12 bars across settings; led to the portfolio test.")
add("mr3", "Fades and mean reversion", "4-hour mean reversion, 3-pair portfolio",
    "Fade a 4-hour close more than z standard deviations from its n-bar average",
    "Entry (n 50, z 2.0) or (n 20, z 2.5). Stop none / 2 / 3 / 4 / 6 ATR. Filter none / daily trend / ADX below 25 / skip |z| above 3.5. Exit after 12 bars or back at the average. Results in R (1 R = 4-hour ATR at entry).",
    "EURUSD, GBPUSD, EURGBP", "4-hour", csv("h4_meanrev_portfolio.csv"), unit="R", session="All day",
    verdict="68 of 80 positive; best Sharpe 0.62. Looked like a small real edge.")
add("mr28", "Fades and mean reversion", "4-hour mean reversion, 28-pair portfolio",
    "Same rule and the same 80 combinations as the 3-pair test",
    "As the 3-pair test, with per-currency commission and yen pip size.",
    ALL28, "4-hour", csv("mg0/h4_meanrev_portfolio_28pairs.csv"), unit="R", session="All day",
    verdict="0 of 80 positive. The 3-pair result was a selection effect.")

# ------------------------------------------------------------------ session event
add("asian", "Session events", "Asian range break at the London open",
    "Buy a break of the 00:00-08:00 London high, sell a break of the low; one trade a day",
    "Entry until 10:00 or 12:00; exit at 12:00 or 17:00 London. Stop none / mid-range / far side. Target none / 1 range. Filter none / narrow range / wide range / daily trend.",
    ALL28, "5-minute", csv("mg0/u_asian.csv"), unit="bp", session="London morning",
    verdict="All 72 versions negative. Yen pairs and GBPUSD lean slightly positive, not significantly.")

# ------------------------------------------------------------------ US index CFDs
IDX3 = "US30, NAS100, SP500"
IDXC = "Spread from the data, 0.1 unit slippage a side, no commission; overnight holds charged 1.25 bp a night on longs and 0.15 bp on shorts (assumed)."
add("idx_controls", "US index CFDs", "Index benchmark: always long or always short", "One trade a day over a fixed window, always the same side",
    "Windows: cash session 09:30-16:00 New York, first hour, morning, afternoon, last hour, London morning, overnight. " + IDXC,
    IDX3, "5-minute", csv("mg0/idx_controls.csv"), unit="bp", session="Fixed daily windows",
    verdict="Indices rose in 2016-2024: always long earns 1-2 bp a day in the cash session, always short loses 3-6 bp.")
add("idx_book5", "US index CFDs", "Book entries on indices, 5-minute bars", BOOK,
    f"Raw and with {TREND_H1}. Exits: 12 bars, session end. " + IDXC, IDX3, "5-minute", csv("mg0/idx_entries5.csv"), unit="bp",
    session="US cash session 09:30-16:00 New York", verdict="22 of 164 positive. Entry #5 held to session end stands out (t 2.5, all three indices).")
add("idx_book4h", "US index CFDs", "Book entries on indices, 4-hour bars", BOOK,
    "Raw and with daily EMA(10/40) trend. Holds of 6 and 30 bars. " + IDXC, IDX3, "4-hour", csv("mg0/idx_entries4h.csv"), unit="bp",
    session="All day", verdict="Positive results come from the long side only; shorts lose 20-30 bp a trade.")
add("idx_trend", "US index CFDs", "Trend following on indices",
    "Close beyond the prior 20 (or 55) bars in the direction of the higher-timeframe trend; exit only on a trailing stop",
    "Same four systems and trails of 2, 3, 5, 8 ATR as the 28-pair forex test. " + IDXC, IDX3, "1-hour, 4-hour", csv("mg0/idx_trend.csv"), unit="bp",
    session="All day", verdict="No version positive on all three indices. Longs gain 24-29 bp a trade, which is the market's rise.")
add("idx_orb", "US index CFDs", "Opening-range breakout",
    "Buy a break of the opening range high, sell a break of the low; one trade a day, closed at 16:00",
    "Range: first 15, 30, 60 minutes from 09:30. Stop none / mid-range / far side. Target none / 1 range. Filter none / daily trend / long only / narrow range / wide range. Entries until 14:00.",
    IDX3, "5-minute", csv("mg0/idx_orb.csv"), unit="bp", session="US cash session",
    verdict="Longer ranges are less bad; no version significant. Failed the robustness check.")
add("idx_robust", "US index CFDs", "Robustness checks: Entry #5 and opening-range breakout",
    "Both rules re-simulated on 1-minute bars with one change at a time",
    "Fill assumption, extra cost, bar shift, bar size, ATR length and multiple, first entry time, range length and start, side.",
    IDX3, "1-minute simulation", csv("mg0/idx_robust.csv"), unit="bp", session="US cash session",
    verdict="Entry #5 holds under bar shifts, ATR settings and worse fills, but needs an entry in the first minutes after 09:30. The opening-range breakout does not hold.")
add("idx_open", "US index CFDs", "Entry #5 simplified, and the holdout test",
    "Entry #5 as tested; and a simplified form that follows the direction of the first k minutes after 09:30",
    "Research rows are 2016-2024. Holdout rows are 2025-2026, run once with the rule and pass criteria fixed in advance.",
    IDX3, "1-minute simulation", pd.concat([csv("mg0/idx_open_research.csv").assign(period="research 2016-2024"),
                                            csv("mg0/idx_open_holdout.csv").assign(period="holdout 2025-2026")], ignore_index=True),
    unit="bp", session="US cash session",
    verdict="Holdout: +3.6 bp a trade, t 1.0; NAS100 +8.6, SP500 +2.6, US30 -0.3. Passed narrowly; carried by NAS100.")

# ------------------------------------------------------------------ per-pair heatmap
def by_pair(name, where=None):
    df = pd.read_csv(OUT / "mg0" / name)
    df = df[df.trades >= 100]
    if where is not None:
        df = where(df)
    g = df.groupby("pair")
    return g.avg_bp.mean().round(2).to_dict(), g.t.mean().round(2).to_dict()


mr = pd.read_csv(OUT / "mg0" / "h4_meanrev_portfolio_28pairs.csv")
mr = mr[(mr.entry == "n50 z2.0") & (mr.stop == "3 ATR") & (mr["filter"] == "ADX < 25") & (mr.exit == "12 bars")].iloc[0]
heat_cols = []
for label, unit, src in (
        ("Book entries, 5-minute", "bp", by_pair("u_entries5_by_pair.csv")),
        ("Book entries, 4-hour", "bp", by_pair("u_entries4h_by_pair.csv")),
        ("Trend following", "bp", by_pair("u_trend_by_pair.csv", lambda d: d[(d.system == "4-hour breakout, daily trend") & (d.trail == "trail 3 ATR")])),
        ("Asian range break", "bp", by_pair("u_asian_by_pair.csv", lambda d: d[(d.window == "enter 08-10, exit 17:00") & (d["filter"] == "none") & (d.stop == "stop at far side") & (d.target == "no target")])),
):
    heat_cols.append({"label": label, "unit": unit, "values": src[0], "t": src[1]})
heat_cols.append({"label": "Mean reversion, 4-hour", "unit": "R",
                  "values": {c[:-2]: clean(float(mr[c])) for c in mr.index if c.endswith("_R") and c[:-2] in heat_cols[0]["values"]}, "t": {}})
pairs = sorted(heat_cols[0]["values"])

extra = {
    "e29_align": [["UTC (original)", 693, 5.96, "9/9"], ["UTC + 1 hour", 704, 0.14, "3/9"], ["UTC + 2 hours", 715, -3.18, "2/9"],
                  ["UTC + 3 hours", 690, 0.38, "5/9"], ["New York close", 701, -2.25, "3/9"]],
    "e29_rule": [["Book rule", 693, 5.96], ["Without 'open above previous close'", 1360, 0.12],
                 ["Close beyond previous bar only", 1811, 1.09], ["Any down or up close (control)", 2071, 1.26]],
    "daily_hist": {"bins": ["< -40", "-40 to -20", "-20 to -10", "-10 to -5", "-5 to 0", "0 to 5", "5 to 10", "10 to 20", "20 to 40", "> 40"],
                   "eurusd": [4.3, 12.5, 17.3, 12.6, 11.6, 11.3, 9.3, 11.0, 7.4, 2.8],
                   "gbpusd": [6.9, 16.1, 15.6, 9.2, 9.4, 9.7, 7.3, 10.2, 10.0, 5.6]},
}
_e5 = lambda f: pd.read_csv(OUT / "mg0" / f).iloc[0]
extra["e5"] = {k: {c: clean(float(_e5(f)[c])) for c in ("avg_bp", "t", "US30", "NAS100", "SP500", "trades")}
               for k, f in (("research", "idx_open_research.csv"), ("holdout", "idx_open_holdout.csv"))}
rules = json.loads((ROOT / "dashboard" / "entry_rules.json").read_text())
notes = {"1": "Reverse-on-loss rule dropped.", "2": "Applied to every Friday bar.", "7": "Offset 1 pip; one entry a day.",
         "13": "Threshold 3 pips.", "14": "ATR ceiling inactive on forex.", "15": "ATR ceiling inactive on forex.",
         "20": "Time condition always true in the overlap.", "24": "Not run: needs volume.", "38": "Lookbacks 1 and 2 bars.",
         "40": "Not run: entry times fall outside the overlap.", "B2": "Equity switch not modelled."}
for r in rules:
    r["note"] = notes.get(r["n"], "")

RECHECKS = {"idx_robust", "idx_open"}          # re-tests of rules already counted: left out of the headline totals
D0 = [d for d in D if d["id"] not in RECHECKS]
total = sum(d["summary"]["n"] for d in D0)
payload = {"datasets": D, "heat": {"pairs": pairs, "cols": heat_cols}, "extra": extra, "rules": rules,
           "totals": {"rows": total, "sigpos": sum(d["summary"].get("sigpos", 0) for d in D0),
                      "signeg": sum(d["summary"].get("signeg", 0) for d in D0), "datasets": len(D)}}
DOCS.mkdir(exist_ok=True)
(DOCS / "data.js").write_text("window.DATA = " + json.dumps(payload, separators=(",", ":")) + ";\n")
print(f"datasets {len(D)}, result rows {total}, t>2 {payload['totals']['sigpos']}, t<-2 {payload['totals']['signeg']}, "
      f"data.js {(DOCS / 'data.js').stat().st_size / 1e6:.2f} MB")
for d in D:
    print(f"  {d['id']:13s} {d['summary']}")
