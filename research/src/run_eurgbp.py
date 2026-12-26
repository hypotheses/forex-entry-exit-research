"""EURGBP as a range market. Research period. Commission 0.55 pip (7 USD per lot in GBP pips).

  A  all 41 book entries on 5-minute bars in the London-New York overlap (raw and with the 1-hour trend)
  B  one trade a day through the overlap, with or against the 1-hour and 4-hour trend
  C  mean reversion on 1-hour and 4-hour bars at any hour: fade when the close is more than z standard
     deviations from its n-bar average, hold a fixed number of bars. Financing is not modelled.
Results: out/eurgbp_entries.csv, out/eurgbp_meanrev.csv
"""
import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import entries as en
import indicators as ind
from run_all_entries import apply_trend, h1_trend, stats

pd.set_option("display.width", 240)
pd.set_option("display.max_rows", 500)
PAIR, COMM = "eurgbp", 0.55


def more(tr):
    s = stats(tr)
    if len(tr) > 1:
        eq = tr["pips"].cumsum()
        s["total"], s["max_dd"] = round(tr["pips"].sum()), round((eq.cummax() - eq).max())
    return s


def main():
    m5, h1 = data.load_bars(PAIR)
    sess = data.overlap_mask(m5.index)
    x = en.Ctx(m5)
    trend = h1_trend(m5, h1)
    print(f"{PAIR}: 5-minute bars {len(m5):,}; overlap median spread {((m5.ac - m5.bc)[sess] / cfg.PIP).median():.2f} pips; "
          f"median 5-min ATR {np.nanmedian(ind.atr(x.H, x.L, x.C, 14)[sess]) / cfg.PIP:.1f} pips")
    keep = sess | np.append(sess[1:], False)
    cut = lambda a: None if a is None else np.asarray(a)[keep]
    b, sm, dk = m5[keep], sess[keep], x.day.astype(str).to_numpy()[keep]

    rows = []
    for name, fn in en.ENTRIES.items():
        spec = fn(x)
        for variant, s in (("raw", spec), ("with H1 trend", apply_trend(spec, trend))):
            for en_, ex in (("12 bars", bt.Exits(max_bars=12)), ("session end", bt.Exits(max_bars=None))):
                tr = bt.run(b, cut(s.get("sig")), sm, exits=ex, commission_pips=COMM, buy_stop=cut(s.get("buy_stop")),
                            sell_stop=cut(s.get("sell_stop")), day_id=dk, max_per_day=s.get("max_per_day"),
                            serial_wait=s.get("serial_wait"))
                rows.append({"entry": name, "variant": variant, "exit": en_, **stats(tr)})
    r = pd.DataFrame(rows)
    r.to_csv(cfg.ROOT / "out" / "eurgbp_entries.csv", index=False)
    ok = r[r.trades >= 100]
    g = ok.groupby(["variant", "exit"], sort=False)
    print("\n=== A. Book entries, 5-minute bars, overlap")
    print(pd.DataFrame({"entries": g.size(), "mean_avg_pips": g["avg_pips"].mean().round(2),
                        "positive": g["avg_pips"].apply(lambda s: int((s > 0).sum())),
                        "t>2": g["t_stat"].apply(lambda s: int((s > 2).sum())),
                        "t<-2": g["t_stat"].apply(lambda s: int((s < -2).sum()))}).to_string())
    print(ok.sort_values("t_stat", ascending=False).head(10).to_string(index=False))

    print("\n=== B. One trade a day through the overlap")
    h4 = data.load_h4(PAIR)
    t4 = data.align_h1_to_m5(np.sign(ind.ema(h4["close"], 10) - ind.ema(h4["close"], 40)), m5.index, 5, 4)
    pre = ~sess & np.append(sess[1:], False)
    out = []
    for name, d in {"with H1 trend": trend, "against H1 trend": -trend, "with H4 trend": t4, "against H4 trend": -t4,
                    "always long": np.ones(len(m5)), "always short": -np.ones(len(m5))}.items():
        sig = np.where(pre, np.nan_to_num(d), 0).astype(int)
        out.append({"rule": name, **more(bt.run(m5, sig, sess, exits=bt.Exits(max_bars=None), commission_pips=COMM))})
    print(pd.DataFrame(out).to_string(index=False))

    print("\n=== C. Mean reversion at any hour (fade a close beyond z standard deviations of the n-bar average)")
    out = []
    for mins, holds in ((60, (6, 12, 24)), (240, (3, 6, 12))):
        bars, _ = data.load_bars(PAIR, minutes=mins)
        every = np.ones(len(bars), dtype=bool)
        c = bars["bc"]
        for n in (20, 50):
            z = (c - ind.sma(c, n)) / c.rolling(n).std(ddof=0)
            for zt in (2.0, 2.5):
                sig = np.where(z < -zt, 1, np.where(z > zt, -1, 0))
                for h in holds:
                    tr = bt.run(bars, sig, every, exits=bt.Exits(max_bars=h), commission_pips=COMM)
                    out.append({"bars": f"{mins // 60}-hour", "n": n, "z": zt, "hold_bars": h, **more(tr)})
    c_ = pd.DataFrame(out)
    c_.to_csv(cfg.ROOT / "out" / "eurgbp_meanrev.csv", index=False)
    print(c_.to_string(index=False))


if __name__ == "__main__":
    main()
