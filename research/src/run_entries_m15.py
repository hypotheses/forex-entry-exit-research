"""Every book entry on 15-MINUTE bars in the London-New York overlap.

Same rules and default parameters as the 5-minute runs, counted in 15-minute bars.
Exits: 4 bars (1 hour), 8 bars (2 hours), session end with no stop, session end
with a 3 x ATR(14) stop. Research period only. Results: out/all_entries_m15.csv.
"""
import pandas as pd

import backtest as bt
import config as cfg
import data
import entries as en
import indicators as ind
from run_all_entries import apply_trend, h1_trend, stats

pd.set_option("display.width", 220)
pd.set_option("display.max_rows", 500)
MIN = 15

EXITS = {
    "4 bars (1 hour)": bt.Exits(max_bars=4),
    "8 bars (2 hours)": bt.Exits(max_bars=8),
    "session end, no stop": bt.Exits(max_bars=None),
    "session end, 3 ATR stop": bt.Exits(max_bars=None, stop_atr=3),
}


def main() -> None:
    rows = []
    for pair in cfg.PAIRS:
        bars, h1 = data.load_bars(pair, minutes=MIN)
        sess = data.overlap_mask(bars.index, MIN)
        x = en.Ctx(bars, MIN)
        trend = h1_trend(bars, h1, bar_minutes=MIN)
        atr = ind.atr(x.H, x.L, x.C, 14).to_numpy()
        day_id = x.day.astype(str).to_numpy()
        for name, fn in en.ENTRIES.items():
            spec = fn(x)
            for variant, s in (("raw", spec), ("with H1 trend", apply_trend(spec, trend))):
                for exit_name, ex in EXITS.items():
                    tr = bt.run(bars, s.get("sig"), sess, atr=atr, exits=ex,
                                buy_stop=s.get("buy_stop"), sell_stop=s.get("sell_stop"),
                                day_id=day_id, max_per_day=s.get("max_per_day"), serial_wait=s.get("serial_wait"))
                    st = stats(tr)
                    if len(tr) > 1:
                        st["avg_abs_move"] = round((tr["pips"] + cfg.COMMISSION_PIPS_RT).abs().mean(), 1)
                        st["total_pips"] = round(tr["pips"].sum(), 0)
                    rows.append({"pair": pair, "entry": name, "variant": variant, "exit": exit_name, **st})
        print(f"{pair} done", flush=True)

    res = pd.DataFrame(rows)
    res.to_csv(cfg.ROOT / "out" / "all_entries_m15.csv", index=False)

    ok = res[res.trades >= 100]
    g = ok.groupby(["pair", "variant", "exit"], sort=False)
    print("\nAverage across entries with at least 100 trades")
    print(pd.DataFrame({"entries": g.size(), "mean_avg_pips": g["avg_pips"].mean().round(2),
                        "mean_abs_move": g["avg_abs_move"].mean().round(1),
                        "mean_trades": g["trades"].mean().round(0),
                        "entries_positive": g["avg_pips"].apply(lambda s: int((s > 0).sum())),
                        "entries_t_above_2": g["t_stat"].apply(lambda s: int((s > 2).sum()))}).to_string())
    print(f"\nRows tested with at least 100 trades: {len(ok)}; with t > 2: {(ok.t_stat > 2).sum()}; with t < -2: {(ok.t_stat < -2).sum()}")

    cols = ["pair", "entry", "variant", "exit", "trades", "win_%", "avg_pips", "t_stat", "profit_factor",
            "long_avg", "short_avg", "years_positive", "total_pips"]
    print("\nTop 25 rows by t-statistic")
    print(ok.sort_values("t_stat", ascending=False)[cols].head(25).to_string(index=False))

    # entries that are positive on BOTH pairs under the same variant and exit
    piv = ok.pivot_table(index=["entry", "variant", "exit"], columns="pair", values="avg_pips")
    both = piv[(piv > 0).all(axis=1)].dropna()
    print(f"\nPositive on both pairs with the same variant and exit ({len(both)} of {len(piv.dropna())})")
    print(both.to_string())


if __name__ == "__main__":
    main()
