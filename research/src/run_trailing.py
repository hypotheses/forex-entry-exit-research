"""Does a trailing stop help? 5-minute bars, London-New York overlap, research period.

The trailing stop sits a fixed distance (a multiple of the 5-minute ATR(14) at entry) behind the
best price reached since entry, and is moved once per bar. All versions also exit at session end.
Tested on the baseline (1-hour trend + 5-minute breakout) and on all 41 book entries.
"""
import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import entries as en
import indicators as ind
import run_baseline as rb
from run_all_entries import apply_trend, h1_trend, stats

pd.set_option("display.width", 230)
EXITS = {"12 bars, no stop": bt.Exits(max_bars=12),
         "session end, no stop": bt.Exits(max_bars=None),
         "session end, fixed 3 ATR stop": bt.Exits(max_bars=None, stop_atr=3),
         "trailing 2 ATR": bt.Exits(max_bars=None, trail_atr=2),
         "trailing 3 ATR": bt.Exits(max_bars=None, trail_atr=3),
         "trailing 5 ATR": bt.Exits(max_bars=None, trail_atr=5),
         "trailing 8 ATR": bt.Exits(max_bars=None, trail_atr=8),
         "fixed 3 ATR stop, then trail 5 ATR": bt.Exits(max_bars=None, stop_atr=3, trail_atr=5)}


def detail(tr):
    p = tr["pips"]
    eq = p.cumsum()
    y = p.groupby(tr["entry_time"].dt.year).sum()
    return {"trades": len(p), "win_%": round(100 * (p > 0).mean(), 1), "avg_pips": round(p.mean(), 2),
            "avg_win": round(p[p > 0].mean(), 1), "avg_loss": round(p[p <= 0].mean(), 1),
            "worst": round(p.min()), "total": round(p.sum()), "max_dd": round((eq.cummax() - eq).max()),
            "stopped_%": round(100 * (tr["reason"] == "stop").mean()), "yrs+": f"{int((y > 0).sum())}/{len(y)}"}


def main():
    base_rows, rows = [], []
    for pair in cfg.PAIRS:
        m5, h1 = data.load_bars(pair)
        sess = data.overlap_mask(m5.index)
        x = en.Ctx(m5)
        atr = ind.atr(x.H, x.L, x.C, 14).to_numpy()
        print(f"{pair}: median 5-minute ATR in session {np.nanmedian(atr[sess]) / cfg.PIP:.1f} pips")
        trend = h1_trend(m5, h1)
        keep = sess | np.append(sess[1:], False)
        cut = lambda a: None if a is None else np.asarray(a)[keep]
        b, sm, ak, dk = m5[keep], sess[keep], atr[keep], x.day.astype(str).to_numpy()[keep]
        sig = cut(rb.signals(m5, h1))
        for name, ex in EXITS.items():
            base_rows.append({"pair": pair, "exit": name, **detail(bt.run(b, sig, sm, atr=ak, exits=ex))})
        for ename, fn in en.ENTRIES.items():
            spec = fn(x)
            for variant, s in (("raw", spec), ("with H1 trend", apply_trend(spec, trend))):
                for name, ex in EXITS.items():
                    tr = bt.run(b, cut(s.get("sig")), sm, atr=ak, exits=ex, buy_stop=cut(s.get("buy_stop")),
                                sell_stop=cut(s.get("sell_stop")), day_id=dk, max_per_day=s.get("max_per_day"),
                                serial_wait=s.get("serial_wait"))
                    rows.append({"pair": pair, "entry": ename, "variant": variant, "exit": name, **stats(tr)})
    print("\n=== Baseline strategy")
    print(pd.DataFrame(base_rows).to_string(index=False))
    r = pd.DataFrame(rows)
    r.to_csv(cfg.ROOT / "out" / "trailing_stop.csv", index=False)
    ok = r[r.trades >= 100]
    g = ok.groupby(["variant", "exit", "pair"], sort=False)
    print("\n=== All book entries: mean of each entry's average pips")
    print(pd.DataFrame({"mean_avg": g["avg_pips"].mean().round(2), "mean_trades": g["trades"].mean().round(0),
                        "positive": g["avg_pips"].apply(lambda s: int((s > 0).sum())),
                        "t>2": g["t_stat"].apply(lambda s: int((s > 2).sum()))}).unstack("pair").to_string())
    tr_ = ok[ok.exit.str.contains("trail")]
    print(f"\ntrailing-stop rows: {len(tr_)}; t > 2: {(tr_.t_stat > 2).sum()}; t < -2: {(tr_.t_stat < -2).sum()}")
    print(tr_.sort_values("t_stat", ascending=False).head(8)[["pair", "entry", "variant", "exit", "trades", "avg_pips", "t_stat", "years_positive"]].to_string(index=False))


if __name__ == "__main__":
    main()
