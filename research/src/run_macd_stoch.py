"""MACD(12,26,9) combined with a stochastic oscillator, London-New York overlap, research period.

Rules (long side; shorts are the mirror image):
  A  MACD above its signal line, and %K crosses above %D
  B  as A, but only when %K is below 20 (a pullback inside a MACD up-move)
  C  double cross: MACD crosses above its signal line, with %K having crossed above %D within the last 5 bars
  D  MACD on 1-HOUR bars above its signal line, and %K crosses above %D below 20 on the trading bars
Stochastic settings 14-3-3 and 30-10-10. Results: out/macd_stochastic.csv
"""
import numpy as np
import pandas as pd

import backtest as bt
import data
import indicators as ind
from run_all_entries import stats

pd.set_option("display.width", 230)
pd.set_option("display.max_rows", 500)


def macd(c, fast=12, slow=26, sig=9):
    line = ind.ema(c, fast) - ind.ema(c, slow)
    return line, ind.ema(line, sig)


def main():
    rows = []
    for pair in ("eurusd", "gbpusd"):
        for mins in (5, 15, 60):
            b, h1 = data.load_bars(pair, minutes=mins)
            sess = data.overlap_mask(b.index, mins)
            line, signal = macd(b.bc)
            m_up, m_dn = line > signal, line < signal
            hl, hs = macd(h1["close"])
            h_side = data.align_h1_to_m5(np.sign(hl - hs), b.index, mins)
            for name, (n, s1, s2) in {"14-3-3": (14, 3, 3), "30-10-10": (30, 10, 10)}.items():
                k, d = ind.stochastic(b.bh, b.bl, b.bc, n, s1, s2)
                up, dn = ind.crosses_over(k, d), ind.crosses_under(k, d)
                recent_up = up.rolling(5).max().fillna(0).astype(bool) & (k > d)
                recent_dn = dn.rolling(5).max().fillna(0).astype(bool) & (k < d)
                pick = lambda lg, sh: np.where(lg, 1, np.where(sh, -1, 0))
                rules = {"A MACD side + stochastic cross": pick(m_up & up, m_dn & dn),
                         "B MACD side + cross below 20 / above 80": pick(m_up & up & (k < 20), m_dn & dn & (k > 80)),
                         "C double cross within 5 bars": pick(ind.crosses_over(line, signal) & recent_up,
                                                               ind.crosses_under(line, signal) & recent_dn)}
                if mins < 60:
                    rules["D H1 MACD side + cross below 20 / above 80"] = pick((h_side > 0) & up & (k < 20),
                                                                                (h_side < 0) & dn & (k > 80))
                hold = {5: 12, 15: 4, 60: 2}[mins]
                for rn, sig in rules.items():
                    for en, ex in ((f"~1-2 hours", bt.Exits(max_bars=hold)), ("session end", bt.Exits(max_bars=None))):
                        st = stats(bt.run(b, sig, sess, exits=ex))
                        rows.append({"pair": pair, "bars": f"{mins}m", "stochastic": name, "rule": rn, "exit": en,
                                     **{c: st.get(c) for c in ("trades", "win_%", "avg_pips", "t_stat", "profit_factor", "years_positive")}})
    r = pd.DataFrame(rows)
    r.to_csv("out/macd_stochastic.csv", index=False)
    ok = r[r.trades >= 100]
    print(f"combinations with at least 100 trades: {len(ok)}; t > 2: {(ok.t_stat > 2).sum()}; t < -2: {(ok.t_stat < -2).sum()}; positive: {(ok.avg_pips > 0).sum()}")
    piv = r.pivot_table(index=["bars", "stochastic", "rule", "exit"], columns="pair", values=["trades", "avg_pips", "t_stat"], sort=False)
    print(piv.to_string())
    print("\nTop 10 by t-statistic")
    print(ok.sort_values("t_stat", ascending=False).head(10).to_string(index=False))


if __name__ == "__main__":
    main()
