"""Every book entry on 1-HOUR bars, with the trend taken from 4-HOUR bars.

Trend: EMA(10) vs EMA(40) on completed 4-hour bid bars (UTC boundaries).
Two session settings:
  overlap   entries and holding only inside the London-New York overlap (4 one-hour bars a day)
  all day   entries at any hour, positions held overnight and over weekends.
            Overnight financing (swap) is NOT modelled in this setting.
Research period only. Results: out/all_entries_h1.csv.
"""
import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import entries as en
import indicators as ind
from run_all_entries import apply_trend, stats

pd.set_option("display.width", 230)
pd.set_option("display.max_rows", 500)
MIN = 60

RUNS = {
    "overlap": {"2 bars": bt.Exits(max_bars=2), "session end": bt.Exits(max_bars=None),
                "session end, 3 ATR stop": bt.Exits(max_bars=None, stop_atr=3)},
    "all day": {"4 bars": bt.Exits(max_bars=4), "12 bars": bt.Exits(max_bars=12), "24 bars": bt.Exits(max_bars=24),
                "24 bars, 3 ATR stop": bt.Exits(max_bars=24, stop_atr=3)},
}


def main() -> None:
    rows = []
    for pair in cfg.PAIRS:
        bars, _ = data.load_bars(pair, minutes=MIN)
        h4 = data.load_h4(pair)
        trend = data.align_h1_to_m5(np.sign(ind.ema(h4["close"], 10) - ind.ema(h4["close"], 40)),
                                    bars.index, bar_minutes=MIN, higher_hours=4)
        x = en.Ctx(bars, MIN)
        atr = ind.atr(x.H, x.L, x.C, 14).to_numpy()
        day_id = x.day.astype(str).to_numpy()
        masks = {"overlap": data.overlap_mask(bars.index, MIN), "all day": np.ones(len(bars), dtype=bool)}
        for name, fn in en.ENTRIES.items():
            spec = fn(x)
            for variant, s in (("raw", spec), ("with H4 trend", apply_trend(spec, trend))):
                for session, exits in RUNS.items():
                    for exit_name, ex in exits.items():
                        tr = bt.run(bars, s.get("sig"), masks[session], atr=atr, exits=ex,
                                    buy_stop=s.get("buy_stop"), sell_stop=s.get("sell_stop"),
                                    day_id=day_id, max_per_day=s.get("max_per_day"), serial_wait=s.get("serial_wait"))
                        st = stats(tr)
                        if len(tr) > 1:
                            st["avg_abs_move"] = round((tr["pips"] + cfg.COMMISSION_PIPS_RT).abs().mean(), 1)
                            st["total_pips"] = round(tr["pips"].sum(), 0)
                        rows.append({"pair": pair, "session": session, "entry": name, "variant": variant,
                                     "exit": exit_name, **st})
        print(f"{pair} done", flush=True)

    res = pd.DataFrame(rows)
    res.to_csv(cfg.ROOT / "out" / "all_entries_h1.csv", index=False)
    ok = res[res.trades >= 100]

    g = ok.groupby(["session", "pair", "variant", "exit"], sort=False)
    print("\nAverage across entries with at least 100 trades")
    print(pd.DataFrame({"entries": g.size(), "mean_avg_pips": g["avg_pips"].mean().round(2),
                        "mean_abs_move": g["avg_abs_move"].mean().round(1),
                        "mean_trades": g["trades"].mean().round(0),
                        "entries_positive": g["avg_pips"].apply(lambda s: int((s > 0).sum())),
                        "t_above_2": g["t_stat"].apply(lambda s: int((s > 2).sum())),
                        "t_below_-2": g["t_stat"].apply(lambda s: int((s < -2).sum()))}).to_string())

    cols = ["pair", "entry", "variant", "exit", "trades", "win_%", "avg_pips", "t_stat", "profit_factor",
            "long_avg", "short_avg", "years_positive", "total_pips"]
    for session in RUNS:
        sub = ok[ok.session == session]
        print(f"\n=== {session}: {len(sub)} rows, t > 2: {(sub.t_stat > 2).sum()}, t < -2: {(sub.t_stat < -2).sum()}")
        print(sub.sort_values("t_stat", ascending=False)[cols].head(15).to_string(index=False))
        piv = sub.pivot_table(index=["entry", "variant", "exit"], columns="pair", values="t_stat").dropna()
        both = piv[(piv > 1).all(axis=1)]
        print(f"t > 1 on BOTH pairs with the same variant and exit: {len(both)} of {len(piv)}")
        if len(both):
            print(both.to_string())


if __name__ == "__main__":
    main()
