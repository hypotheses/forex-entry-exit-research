"""Every book entry on 4-HOUR bars, with the trend taken from DAILY bars.

4-hour bars are on UTC boundaries; daily bars roll at 17:00 New York. Trend = EMA(10) vs
EMA(40) of completed daily closes. Entries at any hour, positions held overnight and over
weekends. Overnight financing (swap) is NOT modelled. Research period only.
Results: out/all_entries_h4.csv.
"""
from zoneinfo import ZoneInfo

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
MIN = 240

EXITS = {"1 bar (4 h)": bt.Exits(max_bars=1), "3 bars (12 h)": bt.Exits(max_bars=3),
         "6 bars (1 day)": bt.Exits(max_bars=6), "12 bars (2 days)": bt.Exits(max_bars=12),
         "30 bars (5 days)": bt.Exits(max_bars=30), "12 bars, 3 ATR stop": bt.Exits(max_bars=12, stop_atr=3)}


def daily_trend(h1: pd.DataFrame, idx: pd.DatetimeIndex) -> np.ndarray:
    ny = h1.index.tz_convert(ZoneInfo("America/New_York"))
    day = pd.Series((ny + pd.Timedelta(hours=7)).date, index=h1.index)
    close = h1["close"].groupby(day).last()
    done = pd.Series(h1.index, index=h1.index).groupby(day).last() + pd.Timedelta(hours=1)
    feat = pd.DataFrame({"t": pd.DatetimeIndex(done.values, tz="UTC").as_unit("ns"),
                         "v": np.sign(ind.ema(close, 10) - ind.ema(close, 40)).to_numpy()}).sort_values("t")
    left = pd.DataFrame({"t": (idx + pd.Timedelta(minutes=MIN)).as_unit("ns")})
    return pd.merge_asof(left, feat, on="t", direction="backward")["v"].to_numpy()


def main() -> None:
    rows = []
    for pair in cfg.PAIRS:
        bars, h1 = data.load_bars(pair, minutes=MIN)
        trend = daily_trend(h1, bars.index)
        x = en.Ctx(bars, MIN)
        atr = ind.atr(x.H, x.L, x.C, 14).to_numpy()
        day_id = x.day.astype(str).to_numpy()
        allbars = np.ones(len(bars), dtype=bool)
        print(f"{pair}: {len(bars):,} bars, median H4 ATR {np.nanmedian(atr) / cfg.PIP:.1f} pips, "
              f"median spread {((bars.ac - bars.bc) / cfg.PIP).median():.2f}", flush=True)
        specs = {name: fn(x) for name, fn in en.ENTRIES.items()}
        specs["T Daily trend only (no entry rule)"] = {"sig": np.ones(len(bars), dtype=int)}
        for name, spec in specs.items():
            for variant, s in (("raw", spec), ("with daily trend", apply_trend(spec, trend))):
                for exit_name, ex in EXITS.items():
                    tr = bt.run(bars, s.get("sig"), allbars, atr=atr, exits=ex,
                                buy_stop=s.get("buy_stop"), sell_stop=s.get("sell_stop"),
                                day_id=day_id, max_per_day=s.get("max_per_day"), serial_wait=s.get("serial_wait"))
                    st = stats(tr)
                    if len(tr) > 1:
                        st["avg_abs_move"] = round((tr["pips"] + cfg.COMMISSION_PIPS_RT).abs().mean(), 1)
                        st["total_pips"] = round(tr["pips"].sum(), 0)
                    rows.append({"pair": pair, "entry": name, "variant": variant, "exit": exit_name, **st})

    res = pd.DataFrame(rows)
    res.to_csv(cfg.ROOT / "out" / "all_entries_h4.csv", index=False)
    ok = res[(res.trades >= 100) & ~res.entry.str.startswith("T ")]
    g = ok.groupby(["pair", "variant", "exit"], sort=False)
    print("\nAverage across entries with at least 100 trades")
    print(pd.DataFrame({"entries": g.size(), "mean_avg_pips": g["avg_pips"].mean().round(2),
                        "mean_abs_move": g["avg_abs_move"].mean().round(1),
                        "mean_trades": g["trades"].mean().round(0),
                        "positive": g["avg_pips"].apply(lambda s: int((s > 0).sum())),
                        "t>2": g["t_stat"].apply(lambda s: int((s > 2).sum())),
                        "t<-2": g["t_stat"].apply(lambda s: int((s < -2).sum()))}).to_string())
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
    print("\nDaily trend with no entry rule (raw = always long)")
    print(res[res.entry.str.startswith("T ")][cols].to_string(index=False))
    few = res[res.trades < 100].groupby("entry").size()
    print("\nEntries with fewer than 100 trades in some runs:", list(few.index))


if __name__ == "__main__":
    main()
