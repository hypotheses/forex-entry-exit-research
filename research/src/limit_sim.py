"""Limit-order simulator on 1-MINUTE bid/ask bars (session bars only).

Entry orders are resting limits, so the entry does not pay the spread:
  buy limit at L   fills when the ASK trades down to L   (entry = L, or the ask open if that is lower)
  sell limit at L  fills when the BID trades up to L     (entry = L, or the bid open if that is higher)
`through` (pips) demands that price trade that far beyond the level before a fill is counted.
Exits: profit target as a resting limit (no slippage); stop, time and session-end exits at market
(cross the spread, pay slippage). A stop is checked in the fill bar itself, a target is not, and a
stop wins a tie - all three choices lean against the strategy. One position at a time.
"""
import numpy as np
import pandas as pd

import config as cfg


def run_limit(m1: pd.DataFrame, buy, sell, tgt_long=None, tgt_short=None, stop_dist=None, tgt_dist=None,
              max_min=None, commission=cfg.COMMISSION_PIPS_RT, slip_pips=cfg.SLIPPAGE_PIPS_PER_SIDE,
              through=0.0) -> pd.DataFrame:
    bo, bh, bl, bc = (m1[k].to_numpy() for k in ("bo", "bh", "bl", "bc"))
    ao, ah, al, ac = (m1[k].to_numpy() for k in ("ao", "ah", "al", "ac"))
    t = m1.index
    n = len(m1)
    day = np.asarray(t.date)
    last = np.append(day[1:] != day[:-1], True)
    slip, thr, nanarr = slip_pips * cfg.PIP, through * cfg.PIP, np.full(n, np.nan)
    tl = nanarr if tgt_long is None else tgt_long
    ts = nanarr if tgt_short is None else tgt_short
    sd = nanarr if stop_dist is None else stop_dist
    td = nanarr if tgt_dist is None else tgt_dist
    trades, pos, entry, stop, tfix, ei = [], 0, 0.0, np.nan, np.nan, 0

    def close(i, px, why):
        nonlocal pos
        trades.append((t[ei], t[i], pos, entry, px, (px - entry) * pos / cfg.PIP - commission, why))
        pos = 0

    for i in range(n):
        if pos == 0:
            if last[i]:
                continue
            b, s = buy[i], sell[i]
            lh = b == b and al[i] <= b - thr
            sh = s == s and bh[i] >= s + thr
            if lh and sh:
                if (ao[i] - b) <= (s - bo[i]):
                    sh = False
                else:
                    lh = False
            if lh:
                pos, entry, ei = 1, min(b, ao[i]), i
                stop, tfix = entry - sd[i], entry + td[i]
                if stop == stop and bl[i] <= stop:
                    close(i, stop - slip, "stop")
            elif sh:
                pos, entry, ei = -1, max(s, bo[i]), i
                stop, tfix = entry + sd[i], entry - td[i]
                if stop == stop and ah[i] >= stop:
                    close(i, stop + slip, "stop")
            continue
        if pos > 0:
            tg = tfix if tfix == tfix else tl[i]
            if stop == stop and bl[i] <= stop:
                close(i, min(stop, bo[i]) - slip, "stop")
            elif tg == tg and bh[i] >= tg:
                close(i, max(tg, bo[i]), "target")
            elif last[i]:
                close(i, bc[i] - slip, "session")
            elif max_min and i - ei >= max_min:
                close(i, bc[i] - slip, "time")
        else:
            tg = tfix if tfix == tfix else ts[i]
            if stop == stop and ah[i] >= stop:
                close(i, max(stop, ao[i]) + slip, "stop")
            elif tg == tg and al[i] <= tg:
                close(i, min(tg, ao[i]), "target")
            elif last[i]:
                close(i, ac[i] + slip, "session")
            elif max_min and i - ei >= max_min:
                close(i, ac[i] + slip, "time")
    return pd.DataFrame(trades, columns=["entry_time", "exit_time", "side", "entry", "exit", "pips", "reason"])
