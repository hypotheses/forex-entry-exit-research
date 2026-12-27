# Entry5OpenBreakout: a cTrader cBot for measuring fills on a demo account

## What it does

On a 5-minute chart of a US index CFD, every trading day:

1. When each 5-minute bar opens, from 09:30 to 15:50 New York time, it places a buy stop one ATR(15) above the
   close of the bar that just finished and a sell stop one ATR below it. Both orders expire at the broker's
   server one second before the bar ends (09:34:59 for the 09:30 bar) and are replaced on the next bar.
2. If the price is already through a level when the bar opens, it enters at market instead.
3. The first fill is the day's only trade. The other order is cancelled. There is no stop loss and no target.
4. The position is closed 10 seconds before 16:00 New York.
5. NYSE holidays and 13:00 half days are not traded (built-in calendar, 2005-2030), and neither is a day on
   which the broker's own schedule says the market closes before 16:00.

This is the rule in `research/src/run_idx_robust.py`. The point of running it is the log: for every fill it
prints the price the backtest would have used and how far the real fill was from it.

It is one file, `Entry5OpenBreakout.cs`, in three parts: `IEntry5Host` (what the bot needs from the platform),
`Entry5Logic` (all decisions, plain C#, tested here without a broker) and the cBot itself (a thin adapter).

## How to load it

1. cTrader desktop, **Automate** (or **Algo**) tab, **New cBot**, give it a name.
2. Delete the template code, paste the whole of `Entry5OpenBreakout.cs`, press **Build**. It needs no
   file or network access (`AccessRights.None`).
3. Switch to a **DEMO** account. Open a **5-minute** chart of the Nasdaq 100 CFD and add the cBot to it
   (one instance); do the same on a 5-minute chart of the S&P 500 CFD. Start each before 09:30 New York.
   Or upload it to cTrader Cloud and run one instance per symbol there, also on the 5-minute timeframe.
4. Never run two instances on the same symbol of the same account: they share the label `Entry5` and will
   cancel each other's orders (the log then shows `orphan_order_cancelled` warnings).
5. Copy the log (all lines containing `E5|`) into `ctrader/fill_report.py` for the comparison.

## Parameters

| Parameter | Default | Meaning |
|---|---|---|
| Quantity (lots) | 0.1 | Size of each order. Rounded down to the symbol's volume step; below the minimum the bot does not trade. |
| ATR length | 15 | Bars in the Wilder ATR. |
| ATR multiple | 1.0 | Distance of the stops from the last close, in ATRs. |
| Session open | 570 | First entry bar, minutes after New York midnight (570 = 09:30). Must be a multiple of 5. |
| Session close | 960 | Exit time (960 = 16:00). The last entry bar opens 10 minutes before it. |
| Exit this many seconds before the session close | 10 | The closing order goes out at 15:59:50, so it still works if the broker shuts the symbol at 16:00:00. |
| Close the position when the bot is stopped | yes | If you press Stop with a position open, the bot closes it. Set to no and the position stays with nothing watching it. |
| Enter after a late start | no | If the bot is started between 09:30 and 16:00 with no trade yet today, it does not enter that day (it cannot know whether an earlier bar would have filled). Yes lets it enter anyway. |
| Allow a live (real money) account | no | On a live account the bot places no entries unless this is yes. |

## Log lines (full format: `LOGFORMAT.md`)

- `START`: the bot started; settings, account type, and whether it found a position or today's trade from an earlier run.
- `PLAN`: orders for this bar: last close, ATR, buy and sell level, bid/ask at that moment, expiry time.
- `FILL`: a position opened: level, reference price (`ref`), fill price, and the gap between them in points and bp.
- `EXIT`: a position closed: why, bid/ask reference at the moment of sending, exit price, gap, net result.
- `SKIP`: no trading today, and why (holiday, half day, already traded, volume too small). Once a day; no fill follows on that day.
- `WARN`: something went wrong or needs a look; `code` says what, `detail` says more.

## What it does when things go wrong

| Case | What happens |
|---|---|
| Bot or computer dies with orders resting | The orders expire at the server within 5 minutes. |
| Bot dies with a position open | Nothing closes the position until the bot runs again. On restart it adopts the position (`recovered=position`) and closes it at 15:59:50; if it restarts after that, or on a later day (`reason=stale`), it closes it at once. Restart the bot, or close by hand. |
| Restart during the day | Open position from today: adopted, no new trade. Trade already closed today (from the account history): no new trade. Neither, and it is after 09:30: no entry today (`late_start`), also when the restart found and closed a position from an earlier day. Leftover orders with the bot's label are cancelled. |
| Connection lost | Resting orders expire at the server. A position opened meanwhile is picked up when the connection returns (its FILL is logged then). If the exit time passed, the position is closed as soon as the bot can. |
| Order rejected | Logged (`order_rejected`). A lone stop is never left: if one of the pair is rejected, or the platform throws while placing it, the other is cancelled. The next bar tries again. |
| Bid and ask both already through their levels when the bar opens (spread wider than two ATR) | Market order on the side whose level is nearer the price, buy on a tie, as the backtest decides. |
| Closing order rejected | Retried every second, with no back-off, until at least 5 minutes after the session close; after that every 10 seconds for as long as the position exists. `close_failed` is logged for the first three attempts, then at most every 30 seconds, later hourly. |
| No ATR yet, no quote, or the market reported closed at one bar | A WARN (`no_atr`, `bad_quote`, `market_closed`, at most one per 30 minutes) and no orders for that bar; the next bar tries again. |
| Bars missing just before a bar (data gap) | Orders are placed from the last bar that exists, as the backtest does, with a WARN `stale_bar`. |
| The same bar event arrives twice | The second one is ignored. |
| The fill event arrives late (after the next bar's orders went in) | The new pair is cancelled at once; the FILL line is measured against the plan the filled order belonged to. |
| The log window fails (Print throws) | Ignored; no action depends on a line being printed. |
| Both stops fill (fast market) | Hedging account: the second position is closed at once (`both_filled`), the first is kept. Netting account: the second fill closes the first; no further trade that day. |
| Partial fill | Logged (`partial_fill`); the rest of the order is cancelled; the exit closes whatever was filled. |
| Fill at or after 15:55 | Should not happen (orders expire at 15:54:59). If it does, the position is closed at once (`late_fill`). |
| Server does not honour order expiry | The bot also cancels old orders itself at every bar and every second, and warns (`orphan_order_cancelled`). If the bot is also down, such orders stay live: check this on demo (see below). |
| Holiday or half day | No entry. A position found open on a half day is closed at 12:59:50; on a holiday at once. |
| Broker schedule shows an early close | No entry that day; an open position is closed one minute before the broker's close (`early_close`). |
| You hold your own position on the same symbol | Hedging account: never touched (the bot only handles positions and orders labelled `Entry5`). Netting account: the bot places no orders while your position exists (`foreign_position`), because the two would merge. |
| You press Stop | Orders cancelled. Position closed (`stop_requested`) unless you switched that off. If the close fails you get `position_left_open`: close it by hand. |
| Wrong chart timeframe, live account, volume below minimum | No entries; a WARN or SKIP says why. |
| Friday, weekend | Friday's position is closed at 15:59:50 like any other day. Nothing is placed at weekends. |
| Daylight-saving weeks | The session follows New York time, computed inside the bot from UTC (no time-zone database needed). |

## Assumed, to confirm on demo

None of this could be checked against a real cTrader server. Watch for it in the first days:

1. `PlaceStopOrder(..., expiration)` takes the expiry in UTC (the robot runs with `TimeZone = UTC`) and the
   **server** removes the order at that time even when the bot is offline. Test: start the bot, wait for a PLAN
   line, stop cTrader's connection or kill the process, and check from another device that the orders vanish
   by the `expiry` time. If the bot is running and the server does not expire them, the log shows
   `orphan_order_cancelled ... past its expiry`.
2. The broker accepts an expiry less than 5 minutes ahead and a stop level one ATR from the price (no
   minimum-distance rejection). Otherwise: `order_rejected` every bar.
3. `Positions.Opened` fires for fills of pending orders, once per position, with the entry time and price set.
   If it does not, the once-a-second check still finds the position (FILL is then logged up to a second late).
4. A partially filled stop order leaves either nothing or a pending order with the same label; the bot cancels
   any such remainder. A later fill of the remainder would show as a second position or a larger one.
5. `History` contains today's closed trades of this account with their label, entry time and closing price right
   after a restart and right after a close. If not, the EXIT line's `exit` and `net` fall back to the position's
   last price, and after a mid-day restart only the late-start rule prevents a second trade.
6. `Symbol.MarketHours.IsOpened()` and `TimeTillClose()` describe the real trading hours of the CFD. If
   `TimeTillClose()` is short for a symbol that trades all day, every day shows `SKIP ... half_day` with
   `broker_early_close`; tell us and that guard can be loosened.
7. The index CFD can still be traded at 15:59:50 New York and, after a failed close, later the same evening.
8. `AverageTrueRange(15, WilderSmoothing)` equals the backtest's ATR (true range including the previous close,
   smoothing 1/15) once the chart has a few hundred bars. Compare `atr` in a PLAN line with the indicator on the chart.
9. `OnBar` fires on the first tick of a new 5-minute bar and `Bars.Last(1)` is then the completed bar.
10. `Symbol.QuantityToVolumeInUnits`, `VolumeInUnitsMin` and `VolumeInUnitsStep` are right for the index CFD
    (check `vol_units` in the START line against the order ticket).
11. `Server.TimeInUtc` keeps advancing while disconnected (the exit after a reconnect depends on it).
12. `PendingOrder.ExpirationTime` reads back as the same UTC time that was sent. If it comes back shifted (local
    time), the bot takes its own fresh orders for strangers and cancels them every second: no trades and a
    stream of `orphan_order_cancelled ... not from this bot's current plan` warnings.
13. The half-day table: the Friday after Thanksgiving, 24 December and 3 July on a weekday, plus Thursday
    2 July 2026. Holidays after 2030 and unscheduled closures are not in the bot; it warns `calendar_out_of_range`.

## Tests

```
cd ctrader/tests
dotnet test
```

needs the .NET 8 SDK and NuGet access (xunit and the cTrader.Automate package 1.0.21). The tests run
`Entry5Logic` against `SimHost`, a simulated broker that replays 1-minute bid/ask bars, builds the 5-minute
bars and the ATR, matches stop orders, and can reject orders, fill partially, ignore expiry, lose events or
the connection, and close the market. There is a test for each failure case in the table above, for the
calendar (against known dates) and for New York time (against the system time-zone database, 2005-2030).

A second suite, `ctrader/tests_independent` (`cd ctrader/tests_independent && dotnet test`), was written by a separate
tester from the rule alone, before this version of the bot existed, with its own simulated broker (`FHost.cs`).
Its 74 scenarios are listed in `tests_independent/SCENARIOS.md`: crashes and restarts, a frozen connection,
rejected and late orders, daylight-saving weeks, weekends, and so on. It found seven faults in the first rebuild;
all are fixed and all 125 of its tests pass. Run both suites after any change to the bot.

Parity with the Python backtest on real prices is a separate test that is skipped unless the data is present:

```
E5_PARITY_DATA=/path/to/folder E5_PARITY_OUT=/path/for/reports dotnet test
```

The folder needs `NAME_m1.csv` (`t,o,h,l,c`, t = Unix seconds UTC), `pytrades_NAME.csv` or
`trades_entry5_NAME.csv`, and `pysim_NAME.csv` (`date,side,minute,bp`) for NAME = `OANDA_NAS100`, `OANDA_SPX500`. Result on Oanda mid prices, January 2005
to May 2020, zero spread and slippage: every one of the 3,804 (Nasdaq) and 3,661 (S&P) backtest trades is
reproduced on the same day, side and minute, entry price within 0.000001 and the same exit price. With the
built-in calendar instead of "any day with 300 minutes of data", the bot additionally trades 30 (Nasdaq) and
173 (S&P) weekdays on which the data file has gaps but the exchange was open, and skips no day the backtest
trades. The replay uses the simulator's ATR, which is computed as in Python; it says nothing about cTrader's
own ATR indicator (assumption 8).

A second parity test replays bid and ask (mid minus and plus half a fixed spread: 1.0 point Nasdaq, 0.4 S&P)
with the backtest's slippage and compares with the repository's own `run_idx_robust.e5_levels`, `days` and
`sim`, called unchanged (`pysim_NAME.csv` in the same folder): 3,801 of 3,804 Nasdaq and 3,657 of 3,661 S&P
trades have the same day, side and minute, and on those the net result differs by at most 0.00002 bp. The seven
others are same day and minute but opposite side: three where the ATR was below half the spread, so the ask was
already above the buy level at the bar open and the bot bought at market while the backtest picked the level
"nearer the open"; and four exact ties in distance, which the backtest's floating-point arithmetic gives to the
sell and the simulator gives to the buy.

## Before real money

- [ ] At least four weeks on demo on both symbols with no WARN lines you cannot explain.
- [ ] Every assumption above ticked off, especially 1 (server-side expiry) and 6 (market hours).
- [ ] The fill report shows gaps, spreads and the day-by-day comparison with the backtest; the result after
      those real costs is still worth trading.
- [ ] You have seen the bot handle a restart with a position open and a stop by hand.
- [ ] You know the broker's margin and the largest loss of one day without a stop loss (the rule has none), and the size is set for that.
- [ ] Account is hedging, or you never hold your own positions on these symbols.
- [ ] Someone looks at the account every day after 16:00 New York: no position and no order should be left.
- [ ] Only then set "Allow a live (real money) account" to yes, starting with the smallest size.
