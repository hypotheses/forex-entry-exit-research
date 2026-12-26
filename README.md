# Forex entry and exit rules: what was tested

Backtests of simple price-based trading rules on spot forex, 2016–2024, after real spreads and commission.
**Result: nothing tested has an edge that survives a robustness check.**

- **Dashboard:** `docs/index.html` (served by GitHub Pages from the `docs/` folder). It lists every strategy, its parameters and pairs, and lets you filter all results.
- **Rule summary:** `index.html` is a paraphrased summary of the entry and exit rules in Kevin J. Davey, *Entry and Exit Confessions of a Champion Trader*.

## What was tested

| Family | Strategies | Pairs | Bars |
|---|---|---|---|
| Book entries | 41 published entries, raw and with a higher-timeframe trend filter, ADX filter | EURUSD, GBPUSD, EURGBP; then all 28 | 1-min, 5-min, 15-min, 1-hour, 4-hour |
| Trend | 1-hour trend with 5-minute breakout; trend with no entry rule; breakout with trailing stop and no target | EURUSD, GBPUSD; then all 28 | 5-min, 1-hour, 4-hour |
| Indicators | Stochastic 30-10-10; MACD with stochastic | EURUSD, GBPUSD | 5-min, 15-min, 1-hour |
| Exits and risk rules | ATR stop, trailing stop, break-even stop, stop for the day or week after losses | EURUSD, GBPUSD | 5-min |
| Fades and mean reversion | Limit-order fades; z-score mean reversion as a 3-pair and a 28-pair portfolio | EURUSD, GBPUSD, EURGBP; then all 28 | 5-min, 1-hour, 4-hour |
| Session events | Asian range break at the London open | all 28 | 5-min |

About 9,000 configurations with at least 100 trades: roughly 4,900 are significantly negative, 9 had a t-statistic above 2, and none of those held up when re-checked.

## Method

- Data: Dukascopy 1-minute bid and ask bars. Signals on bid bars; longs fill at the ask and exit at the bid.
- Costs: spread from the data, 0.1 pip slippage per side, 7 USD per lot commission, 0.5 pip a night for multi-day holds on the 28-pair tests.
- Default session: London–New York overlap. Data from 2025 onward was held out and never used.

## Reproduce

```
cd research
python -m venv .venv && .venv/bin/pip install pandas pyarrow numpy
npx dukascopy-node -i eurusd -from 2016-01-01 -to 2026-12-25 -t m1 -f csv -fl   # per pair, bid and ask
.venv/bin/python src/data.py eurusd gbpusd          # build bars
.venv/bin/python src/run_all_entries.py             # one of the run_*.py tests
.venv/bin/python src/build_dashboard.py             # rebuild docs/data.js from out/*.csv
```

Research notes, not investment advice.
