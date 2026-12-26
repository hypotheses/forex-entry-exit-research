"""Add an ADX filter to every book entry (5-minute bars, London-New York overlap).

A signal is only taken when ADX(14), read at the signal bar, is in the chosen band:
  low < 20 (flat market)   mid 20-30 (trend present, not extreme)   high > 30 (strong trend)
These are the levels the book itself uses (Entries #4, #6, #27, #28).
ADX is measured two ways: on the 5-minute bars, and on completed 1-hour bars.
Variants: raw, and with the 1-hour EMA trend. Exits: 12 bars, and session end.
Research period only. Results: out/all_entries_adx.csv.
"""
import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import entries as en
import indicators as ind
from run_all_entries import apply_trend, h1_trend, stats

pd.set_option("display.width", 230)
pd.set_option("display.max_rows", 500)

BANDS = {"low <20": (0, 20), "mid 20-30": (20, 30), "high >30": (30, 101)}
EXITS = {"12 bars": bt.Exits(max_bars=12), "session end": bt.Exits(max_bars=None)}


def apply_mask(spec: dict, ok: np.ndarray) -> dict:
    out = dict(spec)
    if "sig" in spec:
        out["sig"] = np.where(ok, spec["sig"], 0)
    if "buy_stop" in spec:
        out["buy_stop"] = np.where(ok, spec["buy_stop"], np.nan)
        out["sell_stop"] = np.where(ok, spec["sell_stop"], np.nan)
    return out


def main() -> None:
    rows = []
    for pair in cfg.PAIRS:
        m5, h1 = data.load_bars(pair)
        sess = data.overlap_mask(m5.index)
        x = en.Ctx(m5)
        trend = h1_trend(m5, h1)
        adx = {"M5 ADX": ind.adx(x.H, x.L, x.C, 14).to_numpy(),
               "H1 ADX": data.align_h1_to_m5(ind.adx(h1["high"], h1["low"], h1["close"], 14), m5.index)}
        filters = {("none", "all"): np.ones(len(m5), dtype=bool)}
        for src, a in adx.items():
            for band, (lo, hi) in BANDS.items():
                filters[(src, band)] = (a >= lo) & (a < hi)
            print(f"{pair} {src}: share of session bars low/mid/high = "
                  + ", ".join(f"{100 * filters[(src, b)][sess].mean():.0f}%" for b in BANDS), flush=True)
        keep = sess | np.append(sess[1:], False)
        cut = lambda a: None if a is None else np.asarray(a)[keep]
        b, s_mask, day_k = m5[keep], sess[keep], x.day.astype(str).to_numpy()[keep]
        for name, fn in en.ENTRIES.items():
            spec = fn(x)
            for variant, s0 in (("raw", spec), ("with H1 trend", apply_trend(spec, trend))):
                for (src, band), ok in filters.items():
                    s = apply_mask(s0, ok)
                    for exit_name, ex in EXITS.items():
                        tr = bt.run(b, cut(s.get("sig")), s_mask, exits=ex,
                                    buy_stop=cut(s.get("buy_stop")), sell_stop=cut(s.get("sell_stop")),
                                    day_id=day_k, max_per_day=s.get("max_per_day"), serial_wait=s.get("serial_wait"))
                        rows.append({"pair": pair, "entry": name, "variant": variant, "adx": src, "band": band,
                                     "exit": exit_name, **stats(tr)})
        print(f"{pair} done", flush=True)

    res = pd.DataFrame(rows)
    res.to_csv(cfg.ROOT / "out" / "all_entries_adx.csv", index=False)
    ok = res[res.trades >= 100]

    g = ok.groupby(["exit", "variant", "adx", "band", "pair"], sort=False)
    summ = pd.DataFrame({"mean_avg_pips": g["avg_pips"].mean().round(2),
                         "positive": g["avg_pips"].apply(lambda s: f"{int((s > 0).sum())}/{len(s)}"),
                         "t>2": g["t_stat"].apply(lambda s: int((s > 2).sum()))}).unstack("pair")
    print("\nMean of each entry's average pips, by ADX band (entries with at least 100 trades)")
    print(summ.to_string())

    filt = ok[ok.adx != "none"]
    print(f"\nFiltered rows with at least 100 trades: {len(filt)}; t > 2: {(filt.t_stat > 2).sum()}; t < -2: {(filt.t_stat < -2).sum()}")
    cols = ["pair", "entry", "variant", "adx", "band", "exit", "trades", "win_%", "avg_pips", "t_stat",
            "profit_factor", "years_positive"]
    print("\nTop 20 filtered rows by t-statistic")
    print(filt.sort_values("t_stat", ascending=False)[cols].head(20).to_string(index=False))
    piv = filt.pivot_table(index=["entry", "variant", "adx", "band", "exit"], columns="pair", values="t_stat").dropna()
    both = piv[(piv > 1).all(axis=1)]
    print(f"\nt > 1 on BOTH pairs with the same settings: {len(both)} of {len(piv)}")
    if len(both):
        print(both.to_string())


if __name__ == "__main__":
    main()
