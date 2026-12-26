"""Run every book entry on both pairs, raw and filtered by the H1 trend.

Common test bed: London-New York overlap only, exit after 12 M5 bars or at the
end of the session, spread + commission + slippage. Research period only.
Results go to out/all_entries.csv.
"""
import numpy as np
import pandas as pd

import backtest as bt
import config as cfg
import data
import entries as en
import indicators as ind

pd.set_option("display.width", 220)
pd.set_option("display.max_rows", 500)


def h1_trend(m5, h1, fast=10, slow=40, bar_minutes=5) -> np.ndarray:
    return data.align_h1_to_m5(np.sign(ind.ema(h1["close"], fast) - ind.ema(h1["close"], slow)), m5.index, bar_minutes)


def apply_trend(spec: dict, trend: np.ndarray) -> dict:
    out = dict(spec)
    if "sig" in spec:
        s = spec["sig"]
        out["sig"] = np.where(((s > 0) & (trend > 0)) | ((s < 0) & (trend < 0)), s, 0)
    if "buy_stop" in spec:
        out["buy_stop"] = np.where(trend > 0, spec["buy_stop"], np.nan)
        out["sell_stop"] = np.where(trend < 0, spec["sell_stop"], np.nan)
    return out


def stats(tr: pd.DataFrame) -> dict:
    if len(tr) < 2:
        return {"trades": len(tr)}
    p = tr["pips"]
    yearly = p.groupby(tr["entry_time"].dt.year).sum()
    wins, losses = p[p > 0].sum(), -p[p < 0].sum()
    return {"trades": len(p), "win_%": round(100 * (p > 0).mean(), 1), "avg_pips": round(p.mean(), 2),
            "t_stat": round(p.mean() / (p.std() / np.sqrt(len(p))), 1),
            "profit_factor": round(wins / losses, 2) if losses else np.inf,
            "long_avg": round(p[tr["side"] > 0].mean(), 2), "short_avg": round(p[tr["side"] < 0].mean(), 2),
            "years_positive": f"{int((yearly > 0).sum())}/{len(yearly)}"}


def main() -> None:
    rows = []
    for pair in cfg.PAIRS:
        m5, h1 = data.load_bars(pair)
        sess = data.overlap_mask(m5.index)
        x = en.Ctx(m5)
        trend = h1_trend(m5, h1)
        day_id = x.day.astype(str).to_numpy()
        for name, fn in en.ENTRIES.items():
            spec = fn(x)
            for variant, s in (("raw", spec), ("with H1 trend", apply_trend(spec, trend))):
                tr = bt.run(m5, s.get("sig"), sess, exits=bt.Exits(max_bars=12),
                            buy_stop=s.get("buy_stop"), sell_stop=s.get("sell_stop"),
                            day_id=day_id, max_per_day=s.get("max_per_day"), serial_wait=s.get("serial_wait"))
                rows.append({"pair": pair, "entry": name, "variant": variant, **stats(tr)})
        print(f"{pair} done", flush=True)

    res = pd.DataFrame(rows)
    (cfg.ROOT / "out").mkdir(exist_ok=True)
    res.to_csv(cfg.ROOT / "out" / "all_entries.csv", index=False)
    for pair in cfg.PAIRS:
        for variant in ("raw", "with H1 trend"):
            sub = res[(res.pair == pair) & (res.variant == variant)].drop(columns=["pair", "variant"])
            print(f"\n=== {pair.upper()}  {variant}\n{sub.to_string(index=False)}")
    print("\nNot run:", en.NOT_RUN)


if __name__ == "__main__":
    main()
