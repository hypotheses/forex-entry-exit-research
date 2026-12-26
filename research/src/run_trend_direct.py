"""Direct test of the higher-timeframe trend: one trade per day, no entry rule.

Enter at the open of the first bar of the London-New York overlap in the direction of the
trend, close at the end of the overlap. Trend = EMA(10) vs EMA(40) on completed 1-hour or
4-hour bid bars. Controls: always long, always short, against the trend.
Executed on 5-minute bars with spread, commission and slippage. Research period only.
"""
import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import indicators as ind

pd.set_option("display.width", 220)


def trend_sign(bars_htf, idx, hours):
    s = np.sign(ind.ema(bars_htf["close"], 10) - ind.ema(bars_htf["close"], 40))
    return data.align_h1_to_m5(s, idx, bar_minutes=5, higher_hours=hours)


def row(tr):
    p = tr["pips"]
    yearly = p.groupby(tr["entry_time"].dt.year).sum()
    cost = cfg.COMMISSION_PIPS_RT + 2 * cfg.SLIPPAGE_PIPS_PER_SIDE
    return {"trades": len(p), "win_%": round(100 * (p > 0).mean(), 1), "avg_pips": round(p.mean(), 2),
            "avg_before_comm_slip": round(p.mean() + cost, 2),
            "t_stat": round(p.mean() / (p.std() / np.sqrt(len(p))), 2),
            "long_avg": round(p[tr.side > 0].mean(), 2), "short_avg": round(p[tr.side < 0].mean(), 2),
            "years_positive": f"{int((yearly > 0).sum())}/{len(yearly)}", "total_pips": round(p.sum())}


def main():
    rows, yearly = [], {}
    for pair in cfg.PAIRS:
        m5, h1 = data.load_bars(pair)
        h4 = data.load_h4(pair)
        sess = data.overlap_mask(m5.index)
        pre = ~sess & np.append(sess[1:], False)              # the bar just before each session
        t1, t4 = trend_sign(h1, m5.index, 1), trend_sign(h4, m5.index, 4)
        variants = {"H1 trend": t1, "H4 trend": t4, "H1 and H4 agree": np.where(t1 == t4, t1, 0),
                    "against H1 trend": -t1, "against H4 trend": -t4,
                    "always long": np.ones(len(m5)), "always short": -np.ones(len(m5))}
        for name, direction in variants.items():
            sig = np.where(pre, np.nan_to_num(direction), 0).astype(int)
            tr = bt.run(m5, sig, sess, exits=bt.Exits(max_bars=None))
            rows.append({"pair": pair, "rule": name, **row(tr)})
            if name in ("H1 trend", "H4 trend"):
                yearly[(pair, name)] = tr["pips"].groupby(tr["entry_time"].dt.year).sum().round(0)
    print(pd.DataFrame(rows).to_string(index=False))
    print("\nTotal pips by year")
    print(pd.DataFrame(yearly).to_string())


if __name__ == "__main__":
    main()
