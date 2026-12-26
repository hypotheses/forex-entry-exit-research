"""Entry #29 (Pitter patter) on EURUSD 4-hour bars: robustness tests. Research period only.

Rule on bid bars (C = close, [1] = previous bar):
  long : O[1] > H  and  O > C[1]  and  C[1] > L[1]  and  L[1] > C
  short: O[1] < L  and  O < C[1]  and  C[1] < H[1]  and  H[1] < C
Enter at the next bar's open, exit after N bars. One position at a time.

Financing is added after the fact, per calendar night held (17:00 New York roll):
  model A  yearly policy-rate gap (Fed minus ECB, approximate) x 0.30 pip per 1 %, plus a
           0.25 pip broker markup against the trader on both sides
  model B  conservative flat charge: longs pay 1.0 pip a night, shorts pay 0.3
These are assumptions, not Pepperstone's published swap rates.
"""
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data

pd.set_option("display.width", 230)
NY = ZoneInfo("America/New_York")
AGG = {"bo": "first", "bh": "max", "bl": "min", "bc": "last", "ao": "first", "ah": "max", "al": "min", "ac": "last"}
RATE_GAP = {2016: 0.8, 2017: 1.4, 2018: 2.2, 2019: 2.65, 2020: 0.9, 2021: 0.6, 2022: 1.7, 2023: 1.7, 2024: 1.4}


def h4_bars(m1: pd.DataFrame, utc_offset_h: int = 0, ny_aligned: bool = False) -> pd.DataFrame:
    """4-hour bars. utc_offset_h shifts the UTC boundaries; ny_aligned puts a boundary at 17:00 New York."""
    if ny_aligned:
        wall = m1.index.tz_convert(NY).tz_localize(None)
        key = (wall - pd.Timedelta(hours=1)).floor("4h")
    else:
        key = (m1.index - pd.Timedelta(hours=utc_offset_h)).floor("4h")
    g = m1.groupby(np.asarray(key))
    out = g.agg(AGG)
    out.index = pd.DatetimeIndex(g.apply(lambda d: d.index[0]).values, tz="UTC")
    return out.sort_index()


def signal(b: pd.DataFrame, variant: str = "book") -> np.ndarray:
    O, H, L, C = b["bo"], b["bh"], b["bl"], b["bc"]
    O1, H1, L1, C1 = O.shift(1), H.shift(1), L.shift(1), C.shift(1)
    if variant == "book":
        lg = (O1 > H) & (O > C1) & (C1 > L1) & (L1 > C)
        sh = (O1 < L) & (O < C1) & (C1 < H1) & (H1 < C)
    elif variant == "no open-vs-close test":
        lg, sh = (O1 > H) & (L1 > C), (O1 < L) & (H1 < C)
    elif variant == "close beyond prior bar only":
        lg, sh = L1 > C, H1 < C
    elif variant == "any down/up close (control)":
        lg, sh = C < C1, C > C1
    elif variant == "book rule reversed (control)":
        return -signal(b, "book")
    return np.where(lg, 1, np.where(sh, -1, 0))


def run(b, sig, hold, extra_cost=0.0):
    tr = bt.run(b, sig, np.ones(len(b), dtype=bool), exits=bt.Exits(max_bars=hold))
    tr["pips"] -= extra_cost
    return tr


def nights(tr):
    roll = lambda t: (t.dt.tz_convert(NY) - pd.Timedelta(hours=17)).dt.tz_localize(None).dt.normalize()
    return (roll(tr["exit_time"]) - roll(tr["entry_time"])).dt.days


def with_swap(tr, model):
    n, yr, long = nights(tr), tr["entry_time"].dt.year, tr["side"] > 0
    if model == "A":
        carry = yr.map(RATE_GAP) * 0.30
        per_night = np.where(long, -(carry + 0.25), carry - 0.25)
    else:
        per_night = np.where(long, -1.0, -0.3)
    out = tr.copy()
    out["pips"] = tr["pips"] + n * per_night
    return out


def st(tr):
    p = tr["pips"]
    y = p.groupby(tr["entry_time"].dt.year).sum()
    eq = p.cumsum()
    return {"trades": len(p), "win_%": round(100 * (p > 0).mean(), 1), "avg_pips": round(p.mean(), 2),
            "median": round(p.median(), 1), "t_stat": round(p.mean() / (p.std() / np.sqrt(len(p))), 2),
            "pf": round(p[p > 0].sum() / -p[p < 0].sum(), 2),
            "long_avg": round(p[tr.side > 0].mean(), 2), "short_avg": round(p[tr.side < 0].mean(), 2),
            "yrs+": f"{int((y > 0).sum())}/{len(y)}", "total": round(p.sum()), "max_dd": round((eq.cummax() - eq).max())}


def table(rows, title):
    print(f"\n=== {title}\n{pd.DataFrame(rows).to_string(index=False)}")


def main():
    m1, _ = data.load_bars("eurusd", minutes=1)
    utc = h4_bars(m1)
    sig = signal(utc)
    print(f"UTC 4-hour bars: {len(utc):,}; long signals {(sig > 0).sum()}, short signals {(sig < 0).sum()}")

    table([{"hold_bars": h, **st(run(utc, sig, h))} for h in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 18)],
          "1. Holding period (UTC bars, book rule)")

    rows = [{"bars": f"UTC +{k}h", **st(run(h4_bars(m1, k), signal(h4_bars(m1, k)), 6))} for k in (0, 1, 2, 3)]
    nyb = h4_bars(m1, ny_aligned=True)
    rows.append({"bars": "New York close", **st(run(nyb, signal(nyb), 6))})
    table(rows, "2. Where the 4-hour bars start (hold 6 bars)")
    table([{"bars": "New York close", "hold_bars": h, **st(run(nyb, signal(nyb), h))} for h in (3, 4, 6, 8, 12)],
          "2b. New York-close bars, other holds")

    rows = []
    for v in ("book", "no open-vs-close test", "close beyond prior bar only", "any down/up close (control)",
              "book rule reversed (control)"):
        for name, b in (("UTC", utc), ("NY close", nyb)):
            rows.append({"rule": v, "bars": name, **st(run(b, signal(b, v), 6))})
    table(rows, "3. Rule variants (hold 6 bars)")

    base = run(utc, sig, 6)
    rows = [{"costs": "as modelled (spread + 0.9 pip)", **st(base)},
            {"costs": "+1 pip per trade", **st(run(utc, sig, 6, 1.0))},
            {"costs": "+2 pips per trade", **st(run(utc, sig, 6, 2.0))},
            {"costs": "financing model A", **st(with_swap(base, "A"))},
            {"costs": "financing model B", **st(with_swap(base, "B"))},
            {"costs": "model B and +1 pip", **st(with_swap(run(utc, sig, 6, 1.0), "B"))}]
    table(rows, "4. Cost and financing stress (UTC bars, hold 6)")
    print(f"average nights held: {nights(base).mean():.2f}")

    for name, tr in (("UTC bars", base), ("New York-close bars", run(nyb, signal(nyb), 6))):
        g = tr.groupby(tr["entry_time"].dt.year)["pips"]
        print(f"\n=== 5. By year, {name}, hold 6\n" + pd.DataFrame(
            {"trades": g.size(), "avg": g.mean().round(2), "total": g.sum().round(0),
             "win_%": g.apply(lambda s: round(100 * (s > 0).mean(), 1))}).T.to_string())

    p = base["pips"].sort_values()
    k = max(1, len(p) // 100)
    print(f"\n=== 6. Dependence on a few trades (UTC, hold 6): total {p.sum():.0f} pips; "
          f"without best 1% ({k} trades) {p.iloc[:-k].sum():.0f}; without best 5% {p.iloc[:-5 * k].sum():.0f}; "
          f"largest win {p.max():.0f}, largest loss {p.min():.0f}")
    half = base["entry_time"] < pd.Timestamp("2020-07-01", tz="UTC")
    print("first half :", st(base[half])); print("second half:", st(base[~half]))
    g = base.groupby(base["entry_time"].dt.hour)["pips"]
    print("\nby entry hour (UTC)\n" + pd.DataFrame({"trades": g.size(), "avg": g.mean().round(2)}).T.to_string())
    g = base.groupby(base["entry_time"].dt.tz_convert(NY).dt.day_name())["pips"]
    print("by entry weekday (New York)\n" + pd.DataFrame({"trades": g.size(), "avg": g.mean().round(2)}).T.to_string())


if __name__ == "__main__":
    main()
