"""Every book entry on 1-MINUTE bars in the London-New York overlap, trend from 1-hour bars.

Same rules and default parameters, counted in 1-minute bars. Exits: 12 bars (12 min),
60 bars (1 hour), session end with no stop, session end with a 3 x ATR(14) stop.
Research period only. Results: out/all_entries_m1.csv.

Indicators are computed on the full 24-hour series; the trade loop then runs only over
the session bars and the single bar before each session, which gives identical trades.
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
MIN = 1

EXITS = {
    "12 bars (12 min)": bt.Exits(max_bars=12),
    "60 bars (1 hour)": bt.Exits(max_bars=60),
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
        keep = sess | np.append(sess[1:], False)
        cut = lambda a: None if a is None else np.asarray(a)[keep]
        b, s_mask, atr_k, day_k = bars[keep], sess[keep], atr[keep], x.day.astype(str).to_numpy()[keep]
        spread = ((bars["ac"] - bars["bc"])[sess] / cfg.PIP)
        print(f"{pair}: {len(bars):,} bars, {int(sess.sum()):,} in session, "
              f"median session spread {spread.median():.2f} pips, median M1 ATR {np.nanmedian(atr[sess]) / cfg.PIP:.2f} pips", flush=True)
        for name, fn in en.ENTRIES.items():
            spec = fn(x)
            for variant, s in (("raw", spec), ("with H1 trend", apply_trend(spec, trend))):
                for exit_name, ex in EXITS.items():
                    tr = bt.run(b, cut(s.get("sig")), s_mask, atr=atr_k, exits=ex,
                                buy_stop=cut(s.get("buy_stop")), sell_stop=cut(s.get("sell_stop")),
                                day_id=day_k, max_per_day=s.get("max_per_day"), serial_wait=s.get("serial_wait"))
                    st = stats(tr)
                    if len(tr) > 1:
                        st["avg_abs_move"] = round((tr["pips"] + cfg.COMMISSION_PIPS_RT).abs().mean(), 1)
                        st["total_pips"] = round(tr["pips"].sum(), 0)
                    rows.append({"pair": pair, "entry": name, "variant": variant, "exit": exit_name, **st})
            print(f"  {name}", flush=True)

    res = pd.DataFrame(rows)
    res.to_csv(cfg.ROOT / "out" / "all_entries_m1.csv", index=False)
    ok = res[res.trades >= 100]
    g = ok.groupby(["pair", "variant", "exit"], sort=False)
    print("\nAverage across entries with at least 100 trades")
    print(pd.DataFrame({"entries": g.size(), "mean_avg_pips": g["avg_pips"].mean().round(2),
                        "mean_abs_move": g["avg_abs_move"].mean().round(1),
                        "mean_trades": g["trades"].mean().round(0),
                        "entries_positive": g["avg_pips"].apply(lambda s: int((s > 0).sum())),
                        "t_above_2": g["t_stat"].apply(lambda s: int((s > 2).sum())),
                        "t_below_-2": g["t_stat"].apply(lambda s: int((s < -2).sum()))}).to_string())
    print(f"\nRows with at least 100 trades: {len(ok)}; t > 2: {(ok.t_stat > 2).sum()}; t < -2: {(ok.t_stat < -2).sum()}")
    cols = ["pair", "entry", "variant", "exit", "trades", "win_%", "avg_pips", "t_stat", "profit_factor",
            "long_avg", "short_avg", "years_positive", "total_pips"]
    print("\nTop 20 rows by t-statistic")
    print(ok.sort_values("t_stat", ascending=False)[cols].head(20).to_string(index=False))
    piv = ok.pivot_table(index=["entry", "variant", "exit"], columns="pair", values="t_stat").dropna()
    both = piv[(piv > 1).all(axis=1)]
    print(f"\nt > 1 on BOTH pairs with the same variant and exit: {len(both)} of {len(piv)}")
    if len(both):
        print(both.to_string())


if __name__ == "__main__":
    main()
