# Entry5 log line format (version 1)

The bot prints one line per event with cTrader's Print(). Every machine-readable line starts with `E5|`, then the event name, then `v1`, then `key=value` fields separated by `|`. Numbers use invariant culture (dot decimal, no thousands separators). Times are New York local time. cTrader's log window adds its own timestamp and prefix before the text; parsers must find `E5|` anywhere in the line and ignore what precedes it.

Prices are printed with the symbol's full number of digits; `gap_pts` and `atr` with two more decimals than that; `gap_bp` and `net` with two decimals. Every line except START carries `date`, `time` and then `symbol`, so the logs of two instances can be mixed in one paste.

Events and fields (all fields always present; unknown value = empty):

- `E5|START|v1|symbol=NAS100|tf=Minute5|qty=0.1|vol_units=0.1|atr_len=15|atr_mult=1|open=570|close=960|account=demo|netting=false|recovered=none`
  recovered: `none`, `position` (an open position was adopted after a restart; its FILL line belongs to the earlier run) or `traded` (today's trade is already closed).
- `E5|PLAN|v1|date=2026-12-28|time=09:30:00|symbol=NAS100|close=27800.5|atr=41.000|buy=27841.5|sell=27759.5|bid=27800.1|ask=27801.3|expiry=09:34:59`
  one per bar on which orders (or an immediate market entry) are sent. The orders expire at the server one second before the bar ends, so the last pair (15:50 bar) is gone before 15:55:00. buy is rounded up and sell rounded down to the price grid.
- `E5|FILL|v1|date=2026-12-28|time=09:30:07|symbol=NAS100|side=BUY|kind=stop|level=27841.5|ref=27841.5|fill=27842.0|gap_pts=0.500|gap_bp=0.18|spread_pts=1.2|vol_units=0.1`
  kind: `stop` (resting stop order filled) or `market` (price was already through the level when the bar opened). The fill is matched to the plan its order was placed under (the newest PLAN sent at or before the entry time), never to a later one. If it cannot be matched (a position the bot did not plan), `kind`, `level`, `ref`, `gap_pts` and `gap_bp` are all empty.
  ref is the price the backtest would have used: the level for `stop`; for `market`, the ask (buy) or bid (sell) at the moment the order was sent.
  gap_pts = how much worse than ref the fill was, in price units (positive = worse for the trader; buy: fill - ref; sell: ref - fill). gap_bp = gap_pts / fill * 10000.
  time is the position's entry time. spread_pts is the spread when the bot learned of the fill.
- `E5|EXIT|v1|date=2026-12-28|time=15:59:50|symbol=NAS100|side=BUY|reason=session|entry=27842.0|ref=27910.2|exit=27909.9|gap_pts=0.300|gap_bp=0.11|spread_pts=1.1|net=6.79|ccy=USD`
  side is the side of the position being closed (BUY = long).
  reason: `session` (normal close just before 16:00), `early_close` (market closing early), `stale` (position from an earlier day found and closed), `stop_requested` (bot stopped by the user with a position open), `both_filled` (the second of two opposite positions, closed at once), `late_fill` (a fill outside the entry window, i.e. at or after 15:55:00, closed at once).
  ref = bid (for a long) or ask (for a short) at the moment the close was sent. gap_pts positive = worse than ref (long: ref - exit; short: exit - ref). gap_bp = gap_pts / exit * 10000.
- `E5|SKIP|v1|date=2026-12-28|time=09:30:00|symbol=NAS100|reason=half_day` reason is one of: `holiday`, `half_day` (own calendar, or the broker's schedule shows a close before the session end; the latter also prints WARN `broker_early_close`), `already_traded`, `volume_below_min`.
  SKIP is for whole-day decisions only. At most one line per New York day per reason. After any SKIP other than `already_traded` the bot makes no entry on that day at all, so a day never has both such a SKIP and a later FILL.
  Conditions of a single bar (no ATR yet, a missing quote, the market reported closed at that moment) are WARN lines, and the bot tries again at the next bar.
- `E5|WARN|v1|date=...|time=...|symbol=NAS100|code=order_rejected|detail=free text without pipes`
  codes: `order_rejected`, `close_failed`, `cancel_failed`, `both_filled`, `late_fill`, `partial_fill`, `orphan_order_cancelled`, `closed_externally`, `position_left_open`, `wrong_timeframe`, `late_start`, `live_account`, `bad_parameters`, `volume_below_min`, `broker_early_close`, `foreign_position`, `calendar_out_of_range`, `exception`, and for one bar only: `no_atr` (no usable ATR or close for the last bar), `bad_quote` (bid or ask missing, zero or crossed), `market_closed` (broker reports the market closed), `late_bar` (bar event arrived too late to place orders), `stale_bar` (the last completed bar is not the one just before this bar; orders are placed from it all the same, as the backtest does).
  No information is carried by repeating an identical line: repeated warnings either differ in their detail (e.g. the attempt number) or are suppressed for 30 minutes. `close_failed` is printed for the first three failed attempts, then at most once per 30 seconds, later once per hour; the retries themselves are not slowed down.

The backtest this is compared with (research/src/run_idx_robust.py, sim) assumes: a stop entry fills at the level, or at the minute's open if price gapped through, plus 0.1 index unit of slippage (config.SLIPPAGE_PIPS_PER_SIDE x pip; pip is 1.0 for US30 and NAS100, 0.1 for SP500); the exit is at the bid/ask close of the last minute before 16:00 New York, minus the same slippage. Spread is paid through bid/ask prices.
