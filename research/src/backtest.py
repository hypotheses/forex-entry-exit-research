"""Bar-by-bar backtester for M5 execution with spread, commission and slippage.

Conventions
- A signal is read at the CLOSE of bar i and filled at the OPEN of bar i+1.
- Longs buy at the ask and sell at the bid; shorts the reverse.
- New entries are only filled on bars inside the session mask.
- Every position is closed at the close of the last session bar of the day
  (no positions are held outside the London-New York overlap).
- If a stop and a target are both touched in one bar, the stop is assumed
  to have been hit first.
- One position at a time; an opposite signal while in a trade is ignored.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

import config as cfg


@dataclass
class Exits:
    max_bars: int | None = 12            # timed exit after this many M5 bars; None = off
    stop_atr: float | None = None        # stop distance in multiples of ATR at entry
    target_atr: float | None = None      # target distance in multiples of ATR at entry
    trail_atr: float | None = None       # trailing stop: this many ATR (at entry) behind the best price so far
    breakeven_atr: float | None = None   # once price has moved this many ATR in favour, move the stop to the entry price


def run(m5: pd.DataFrame, signal: np.ndarray | None, in_session: np.ndarray,
        atr: np.ndarray | None = None, exits: Exits = Exits(),
        commission_pips: float = cfg.COMMISSION_PIPS_RT,
        slippage_pips: float = cfg.SLIPPAGE_PIPS_PER_SIDE,
        buy_stop: np.ndarray | None = None, sell_stop: np.ndarray | None = None,
        day_id: np.ndarray | None = None, max_per_day: int | None = None,
        serial_wait: tuple[int, int] | None = None,
        entry_mask: np.ndarray | None = None,
        exit_long: np.ndarray | None = None, exit_short: np.ndarray | None = None,
        pip: float = cfg.PIP) -> pd.DataFrame:
    """Run one strategy.

    signal[i]     +1 long, -1 short, 0 none, decided at the close of bar i, filled at the next open.
    buy_stop[i]   price of a buy stop order placed at the close of bar i, live for bar i+1 only
    sell_stop[i]  likewise for a sell stop. NaN means no order. Levels are bid-chart prices;
                  a buy stop triggers when the ask reaches it, a sell stop when the bid does.
                  If both trigger in one bar, the one nearer the bar's open is taken.
    max_per_day   limit on entries per day_id value.
    serial_wait   (bars to wait after a winning trade, bars to wait after a losing trade).
    exit_long     True at the close of bar i closes a long at the next open (reason "signal");
    exit_short    likewise for a short.
    entry_mask    bars on which new entries may be filled, when that is narrower than in_session
                  (in_session then only says when a position may be HELD).
    """
    bo, bh, bl, bc = (m5[k].to_numpy() for k in ("bo", "bh", "bl", "bc"))
    ao, ah, al, ac = (m5[k].to_numpy() for k in ("ao", "ah", "al", "ac"))
    t = m5.index
    n = len(m5)
    slip = slippage_pips * pip
    if (exits.stop_atr or exits.target_atr or exits.trail_atr or exits.breakeven_atr) and atr is None:
        raise ValueError("ATR array is required for ATR-based stops or targets")
    if signal is None:
        signal = np.zeros(n, dtype=int)
    nan = np.full(n, np.nan)
    bs_arr = nan if buy_stop is None else buy_stop
    ss_arr = nan if sell_stop is None else sell_stop

    can_enter = in_session if entry_mask is None else (entry_mask & in_session)
    trades = []
    pos = 0
    entry_i = entry_px = stop = target = trail = be = 0.0
    pending = 0                      # market signal waiting to be filled at this bar's open
    armed = False                    # flat at the previous close, so its stop orders are live
    exit_next_open = False           # timed exit waiting for this bar's open
    last_pips, last_exit_i = None, -10**9
    cur_day, entries_today = None, 0

    def close(i, px, reason):
        nonlocal pos, last_pips, last_exit_i
        gross = (px - entry_px) * pos / pip
        last_pips, last_exit_i = gross - commission_pips, i
        trades.append((t[int(entry_i)], t[i], pos, entry_px, px, last_pips, reason))
        pos = 0

    for i in range(n):
        if day_id is not None and day_id[i] != cur_day:
            cur_day, entries_today = day_id[i], 0

        # 1. orders decided on the previous bar
        if pos and exit_next_open:
            close(i, (bo[i] - slip) if pos > 0 else (ao[i] + slip), "time")
        exit_next_open = False
        if not pos and can_enter[i] and (pending or armed):
            ok = max_per_day is None or entries_today < max_per_day
            if ok and serial_wait is not None and last_pips is not None:
                ok = (i - last_exit_i) >= (serial_wait[0] if last_pips > 0 else serial_wait[1])
            side, px = 0, 0.0
            if ok and pending:
                side = pending
                px = (ao[i] + slip) if side > 0 else (bo[i] - slip)
            elif ok and armed:
                bs, ss = bs_arr[i - 1], ss_arr[i - 1]
                long_hit = bs == bs and ah[i] >= bs
                short_hit = ss == ss and bl[i] <= ss
                if long_hit and short_hit:
                    if abs(bs - ao[i]) <= abs(bo[i] - ss):
                        short_hit = False
                    else:
                        long_hit = False
                if long_hit:
                    side, px = 1, max(bs, ao[i]) + slip
                elif short_hit:
                    side, px = -1, min(ss, bo[i]) - slip
            if side:
                pos, entry_i, entry_px = side, i, px
                entries_today += 1
                a = atr[i - 1] if atr is not None else np.nan
                stop = entry_px - pos * exits.stop_atr * a if exits.stop_atr else np.nan
                target = entry_px + pos * exits.target_atr * a if exits.target_atr else np.nan
                trail = exits.trail_atr * a if exits.trail_atr else np.nan
                be = exits.breakeven_atr * a if exits.breakeven_atr else np.nan
                if trail == trail and stop != stop:
                    stop = entry_px - pos * trail
        pending, armed = 0, False

        # 2. intrabar stop and target
        if pos > 0:
            if stop == stop and bl[i] <= stop:
                close(i, min(stop, bo[i]) - slip, "breakeven" if stop == entry_px else "stop")
            elif target == target and bh[i] >= target:
                close(i, target, "target")
        elif pos < 0:
            if stop == stop and ah[i] >= stop:
                close(i, max(stop, ao[i]) + slip, "breakeven" if stop == entry_px else "stop")
            elif target == target and al[i] <= target:
                close(i, target, "target")

        # trailing stop: moved at the end of the bar, so it only acts from the next bar on
        if pos > 0 and trail == trail:
            stop = max(stop, bh[i] - trail)
        elif pos < 0 and trail == trail:
            stop = min(stop, ah[i] + trail)

        # break-even: also moved at the end of the bar
        if pos > 0 and be == be and bh[i] >= entry_px + be and not stop >= entry_px:
            stop = entry_px
        elif pos < 0 and be == be and al[i] <= entry_px - be and not stop <= entry_px:
            stop = entry_px

        # 3. end of bar: session end, timed exit, new orders
        last_session_bar = in_session[i] and (i + 1 == n or not in_session[i + 1])
        if pos and (last_session_bar or not in_session[i]):
            close(i, (bc[i] - slip) if pos > 0 else (ac[i] + slip), "session")
        elif pos and exits.max_bars and (i - entry_i + 1) >= exits.max_bars:
            exit_next_open = True
        elif (pos > 0 and exit_long is not None and exit_long[i]) or (pos < 0 and exit_short is not None and exit_short[i]):
            exit_next_open = True
        if not pos and not exit_next_open and i + 1 < n and can_enter[i + 1]:
            armed = True
            if signal[i]:
                pending = int(signal[i])

    cols = ["entry_time", "exit_time", "side", "entry", "exit", "pips", "reason"]
    return pd.DataFrame(trades, columns=cols)


def summary(trades: pd.DataFrame) -> dict:
    if trades.empty:
        return {"trades": 0}
    p = trades["pips"]
    eq = p.cumsum()
    wins, losses = p[p > 0].sum(), -p[p < 0].sum()
    return {
        "trades": len(p),
        "win_rate_%": round(100 * (p > 0).mean(), 1),
        "avg_pips": round(p.mean(), 2),
        "total_pips": round(p.sum(), 0),
        "profit_factor": round(wins / losses, 2) if losses else float("inf"),
        "max_drawdown_pips": round((eq.cummax() - eq).max(), 0),
    }


def by_year(trades: pd.DataFrame) -> pd.DataFrame:
    g = trades.groupby(trades["entry_time"].dt.year)["pips"]
    return pd.DataFrame({"trades": g.size(), "avg_pips": g.mean().round(2), "total_pips": g.sum().round(0)})
