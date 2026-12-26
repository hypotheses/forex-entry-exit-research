"""Baseline run that exercises the whole pipeline. It is a harness check, not a strategy.

H1 trend : EMA(10) above/below EMA(40) on completed H1 bid bars  (book Entry #19 idea)
M5 entry : close breaks the high/low of the previous 10 bars, in the trend direction
           (book Entry #37 idea, simplified)
Exit     : after 12 M5 bars (book Exit #3), or at the end of the overlap session

Also runs the same thing with zero costs and with random-direction entries, to
show what the costs alone do and what "no edge" looks like in this harness.
"""
import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import indicators as ind

pd.set_option("display.width", 160)


def signals(m5: pd.DataFrame, h1: pd.DataFrame, fast=10, slow=40, n=10) -> np.ndarray:
    trend_h1 = np.sign(ind.ema(h1["close"], fast) - ind.ema(h1["close"], slow))
    trend = data.align_h1_to_m5(trend_h1, m5.index)
    c = m5["bc"]
    up = (c > ind.highest(m5["bh"], n).shift(1)).to_numpy()
    dn = (c < ind.lowest(m5["bl"], n).shift(1)).to_numpy()
    return np.where(up & (trend > 0), 1, np.where(dn & (trend < 0), -1, 0))


def main() -> None:
    rng = np.random.default_rng(0)
    rows = []
    for pair in cfg.PAIRS:
        m5, h1 = data.load_bars(pair)                     # research period only
        sess = data.overlap_mask(m5.index)
        sig = signals(m5, h1)
        exits = bt.Exits(max_bars=12)

        tr = bt.run(m5, sig, sess, exits=exits)
        free = bt.run(m5, sig, sess, exits=exits, commission_pips=0, slippage_pips=0)
        rand_sig = np.where(sig != 0, rng.choice([-1, 1], size=len(sig)), 0)
        rnd = bt.run(m5, rand_sig, sess, exits=exits)

        rows += [{"pair": pair, "run": "baseline", **bt.summary(tr)},
                 {"pair": pair, "run": "baseline, no commission/slippage", **bt.summary(free)},
                 {"pair": pair, "run": "same bars, random direction", **bt.summary(rnd)}]
        print(f"\n{pair.upper()} baseline by year\n{bt.by_year(tr)}")
        print(f"exit reasons: {tr['reason'].value_counts().to_dict()}")
        print(f"session bars per day (most common): "
              f"{pd.Series(sess, index=m5.index).groupby(m5.index.date).sum().replace(0, np.nan).dropna().value_counts().head(3).to_dict()}")

    print(f"\nResearch period {cfg.RESEARCH_START} to {cfg.RESEARCH_END}, "
          f"commission {cfg.COMMISSION_PIPS_RT} pip round trip, slippage {cfg.SLIPPAGE_PIPS_PER_SIDE} pip per side")
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
