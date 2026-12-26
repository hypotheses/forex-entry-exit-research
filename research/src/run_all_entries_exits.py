"""Rerun every book entry with longer holds: exit at the end of the overlap session,
with no stop, a 3 x ATR stop, or a 6 x ATR stop (ATR(14) of the M5 bars at entry).

Research period only. Results go to out/all_entries_exits.csv.
"""
import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import entries as en
import indicators as ind
from run_all_entries import apply_trend, h1_trend, stats

pd.set_option("display.width", 220)
pd.set_option("display.max_rows", 500)

EXITS = {
    "12 bars (previous run)": bt.Exits(max_bars=12),
    "session end, no stop": bt.Exits(max_bars=None),
    "session end, 3 ATR stop": bt.Exits(max_bars=None, stop_atr=3),
    "session end, 6 ATR stop": bt.Exits(max_bars=None, stop_atr=6),
}


def main() -> None:
    rows = []
    for pair in cfg.PAIRS:
        m5, h1 = data.load_bars(pair)
        sess = data.overlap_mask(m5.index)
        x = en.Ctx(m5)
        trend = h1_trend(m5, h1)
        atr = ind.atr(x.H, x.L, x.C, 14).to_numpy()
        day_id = x.day.astype(str).to_numpy()
        for name, fn in en.ENTRIES.items():
            spec = fn(x)
            for variant, s in (("raw", spec), ("with H1 trend", apply_trend(spec, trend))):
                for exit_name, ex in EXITS.items():
                    tr = bt.run(m5, s.get("sig"), sess, atr=atr, exits=ex,
                                buy_stop=s.get("buy_stop"), sell_stop=s.get("sell_stop"),
                                day_id=day_id, max_per_day=s.get("max_per_day"), serial_wait=s.get("serial_wait"))
                    st = stats(tr)
                    if len(tr) > 1:
                        st["avg_abs_move"] = round((tr["pips"] + cfg.COMMISSION_PIPS_RT).abs().mean(), 1)
                        st["total_pips"] = round(tr["pips"].sum(), 0)
                    rows.append({"pair": pair, "entry": name, "variant": variant, "exit": exit_name, **st})
        print(f"{pair} done", flush=True)

    res = pd.DataFrame(rows)
    res.to_csv(cfg.ROOT / "out" / "all_entries_exits.csv", index=False)

    print("\nAverage across all entries (mean of each entry's avg pips; share of entries with avg > 0)")
    g = res[res.trades >= 100].groupby(["pair", "variant", "exit"], sort=False)
    print(pd.DataFrame({"entries": g.size(), "mean_avg_pips": g["avg_pips"].mean().round(2),
                        "mean_abs_move": g["avg_abs_move"].mean().round(1),
                        "mean_trades": g["trades"].mean().round(0),
                        "entries_positive": g["avg_pips"].apply(lambda s: int((s > 0).sum())),
                        "entries_t_above_2": g["t_stat"].apply(lambda s: int((s > 2).sum()))}).to_string())

    cols = ["pair", "entry", "variant", "exit", "trades", "win_%", "avg_pips", "t_stat", "profit_factor",
            "long_avg", "short_avg", "years_positive", "total_pips"]
    top = res[(res.trades >= 100) & (res.exit != "12 bars (previous run)")].sort_values("t_stat", ascending=False)
    print("\nTop 25 rows by t-statistic (at least 100 trades)")
    print(top[cols].head(25).to_string(index=False))


if __name__ == "__main__":
    main()
