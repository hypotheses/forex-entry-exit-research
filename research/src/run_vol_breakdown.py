"""Break the baseline and its fade (reversed) version down by volatility regime.

Research period only. Writes the tagged trade logs to research/out/.
"""
import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import volatility as vol
from run_baseline import signals

pd.set_option("display.width", 200)
MEASURES = ["atr5", "sessrng", "relvol"]
ORDER = ["low", "mid", "high"]


def bucket_table(tr: pd.DataFrame, measure: str) -> pd.DataFrame:
    rows = []
    for b in ORDER:
        x = tr[tr[f"{measure}_bucket"] == b]
        if x.empty:
            continue
        p = x["pips"]
        yearly = p.groupby(x["entry_time"].dt.year).sum()
        wins, losses = p[p > 0].sum(), -p[p < 0].sum()
        rows.append({
            "measure": measure, "bucket": b, "trades": len(p),
            "median_value": round(x[measure].median(), 2),
            "avg_abs_move": round((x["pips"] + cfg.COMMISSION_PIPS_RT).abs().mean(), 1),
            "win_%": round(100 * (p > 0).mean(), 1),
            "avg_pips": round(p.mean(), 2),
            "profit_factor": round(wins / losses, 2),
            "years_positive": f"{int((yearly > 0).sum())}/{len(yearly)}",
        })
    return pd.DataFrame(rows)


def main() -> None:
    (cfg.ROOT / "out").mkdir(exist_ok=True)
    for pair in cfg.PAIRS:
        m5, h1 = data.load_bars(pair)
        sess = data.overlap_mask(m5.index)
        sig = signals(m5, h1)
        t = vol.tags(m5)
        for name, s in (("baseline (breakout with trend)", sig), ("fade (reverse of baseline)", -sig)):
            tr = vol.tag_trades(bt.run(m5, s, sess, exits=bt.Exits(max_bars=12)), m5, t)
            tr.to_csv(cfg.ROOT / "out" / f"{pair}-{name.split()[0]}-trades.csv", index=False)
            print(f"\n=== {pair.upper()}  {name}  all trades: {bt.summary(tr)}")
            print(pd.concat([bucket_table(tr, m) for m in MEASURES]).to_string(index=False))
            untagged = int(tr[[f'{m}_bucket' for m in MEASURES]].isna().any(axis=1).sum())
            if untagged:
                print(f"(trades without a full set of tags, from the warm-up period: {untagged})")


if __name__ == "__main__":
    main()
