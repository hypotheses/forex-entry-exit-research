"""Does moving the stop to break-even help? 5-minute bars, London-New York overlap, research period.

Once price has moved N x ATR(14, 5-minute, at entry) in the trade's favour, the stop is moved to the
entry price. Tested with and without an initial 3 ATR stop, with a 12-bar exit and a session-end exit,
on the baseline (1-hour trend + 5-minute breakout) and on all 41 book entries.
"""
import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import entries as en
import indicators as ind
import run_baseline as rb
from run_all_entries import stats

pd.set_option("display.width", 240)
E = bt.Exits
EXITS = {"session end | no stop": E(max_bars=None),
         "session end | break-even after 1 ATR": E(max_bars=None, breakeven_atr=1),
         "session end | break-even after 2 ATR": E(max_bars=None, breakeven_atr=2),
         "session end | break-even after 3 ATR": E(max_bars=None, breakeven_atr=3),
         "session end | 3 ATR stop": E(max_bars=None, stop_atr=3),
         "session end | 3 ATR stop + break-even after 1 ATR": E(max_bars=None, stop_atr=3, breakeven_atr=1),
         "session end | 3 ATR stop + break-even after 2 ATR": E(max_bars=None, stop_atr=3, breakeven_atr=2),
         "session end | 3 ATR stop + break-even after 3 ATR": E(max_bars=None, stop_atr=3, breakeven_atr=3),
         "12 bars | no stop": E(max_bars=12),
         "12 bars | break-even after 1 ATR": E(max_bars=12, breakeven_atr=1),
         "12 bars | break-even after 2 ATR": E(max_bars=12, breakeven_atr=2)}


def detail(tr):
    p = tr["pips"]
    lose = p[p <= 0]
    real = tr["reason"] != "breakeven"
    return {"trades": len(p), "win_%": round(100 * (p > 0).mean(), 1), "breakeven_%": round(100 * (~real).mean(), 1),
            "full_loss_%": round(100 * ((p <= 0) & real).mean(), 1),
            "avg_pips": round(p.mean(), 2), "avg_win": round(p[p > 0].mean(), 1), "avg_loss": round(lose.mean(), 1),
            "sum_wins": round(p[p > 0].sum()), "sum_losses": round(lose.sum()), "total": round(p.sum())}


def main():
    base, rows = [], []
    for pair in cfg.PAIRS:
        m5, h1 = data.load_bars(pair)
        sess = data.overlap_mask(m5.index)
        x = en.Ctx(m5)
        atr = ind.atr(x.H, x.L, x.C, 14).to_numpy()
        keep = sess | np.append(sess[1:], False)
        cut = lambda a: None if a is None else np.asarray(a)[keep]
        b, sm, ak, dk = m5[keep], sess[keep], atr[keep], x.day.astype(str).to_numpy()[keep]
        sig = cut(rb.signals(m5, h1))
        for name, ex in EXITS.items():
            base.append({"pair": pair, "exit": name, **detail(bt.run(b, sig, sm, atr=ak, exits=ex))})
        for ename, fn in en.ENTRIES.items():
            s = fn(x)
            for name, ex in EXITS.items():
                tr = bt.run(b, cut(s.get("sig")), sm, atr=ak, exits=ex, buy_stop=cut(s.get("buy_stop")),
                            sell_stop=cut(s.get("sell_stop")), day_id=dk, max_per_day=s.get("max_per_day"),
                            serial_wait=s.get("serial_wait"))
                rows.append({"pair": pair, "entry": ename, "exit": name, **stats(tr)})
    print("=== Baseline strategy")
    print(pd.DataFrame(base).to_string(index=False))
    r = pd.DataFrame(rows)
    r.to_csv(cfg.ROOT / "out" / "breakeven.csv", index=False)
    ok = r[r.trades >= 100]
    g = ok.groupby(["exit", "pair"], sort=False)
    print("\n=== All book entries: mean of each entry's average pips")
    print(pd.DataFrame({"mean_avg": g["avg_pips"].mean().round(2), "positive": g["avg_pips"].apply(lambda s: int((s > 0).sum())),
                        "t>2": g["t_stat"].apply(lambda s: int((s > 2).sum()))}).unstack("pair").to_string())


if __name__ == "__main__":
    main()
