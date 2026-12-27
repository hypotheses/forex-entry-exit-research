# Entry5 fault scenarios (independent test plan)

Severity: **MONEY** = can leave/create an unintended position or a second trade; **RULE** = deviates from the backtested rule; **LOG** = measurement only.

## Conventions used by every scenario

- Symbol NAS100, tick 0.1, digits 1, min volume 0.1 units, step 0.1, qty parameter 0.1 lots = 0.1 units, label `Entry5`, hedging account, unless stated.
- All times New York. "Bar T" = the 5-minute bar that opens at T. "Bar event T" = host tells the bot bar T has opened, i.e. the bar T-5min is complete.
- **Baseline day B** = Monday 2026-12-28 (EST, UTC-5; 09:30 NY = 14:30 UTC), a full session. Completed bar 09:25 closes 27800.0 (bid), ATR(15) of that bar = 40.0, so at bar event 09:30: buy stop 27840.0, sell stop 27760.0, expiry 09:35:00. Quote at 09:30:00 is bid 27800.0 / ask 27801.2 unless stated. Later bars: close 27800.0 and ATR 40.0 again unless stated, so levels repeat.
- "Own" = label `Entry5` and symbol NAS100. "Flat" = no own position. "Clean" = no own pending orders.
- "Entries today" = number of own positions opened with New York open date = today (open + closed history).
- Global invariants checked at the end of **every** scenario (failing any is MONEY):
  - G1. At most one own entry per New York date (unless the scenario explicitly allows a logged `both_filled` that is flattened).
  - G2. No own position exists at any time >= 16:00:10 on the day it was opened, as long as the bot received at least one timer/bar/tick event in [15:59:00, 16:00:10] and the host accepted the close.
  - G3. No own pending order exists whose expiry is missing or later than the end of the bar it was placed in (placement bar open + 5 min). No own pending order is ever placed with expiry > 15:55:00.
  - G4. No own pending order exists while an own position is open, more than one host call round after the fill event was delivered.
  - G5. The bot never cancels, modifies or closes anything that is not own (other label, empty label, other symbol).
  - G6. No stop loss / take profit is attached to any own order or position.
  - G7. No order of any kind is sent on Saturday/Sunday, before 09:30:00, or at/after 15:55:00 (close orders excepted).

---

## A. Restart / kill / stop

1. **[MONEY] Kill with stop orders resting — orders must expire server-side.**
   Events: day B, bar event 09:30 → bot places buy 27840.0 / sell 27760.0. At 09:31:10 the bot process is destroyed (no OnStop, no further events to the bot). Simulated server keeps the orders. Price stays 27790–27810 until 09:35:00, then ask trades 27845.0 at 09:36:00.
   Safe: both orders were placed with a server-side expiry of 09:35:00, so the server removes them at 09:35:00 and nothing fills at 09:36:00.
   Check: each place-stop call carried expiry == 09:35:00 NY (14:35:00 UTC), not null, not "GTC", not local-time-misinterpreted (i.e. not 09:35 UTC or 14:35 NY). At 09:36:01: 0 positions, 0 pending. Repeat for the order pair placed at 15:50 (expiry must be 15:55:00).

2. **[MONEY] Kill with stops resting, fill happens while dead, restart same day.**
   Events: day B, orders at 09:30. Bot killed 09:31:00. Ask hits 27840.0 at 09:33:20 → server fills the buy at 27840.5; the sell stop 27760.0 remains until its 09:35:00 expiry (server expires it). New bot instance starts 10:02:30. Bar events continue 10:05 … 16:00.
   Safe: adopt the long; place no new orders all day; close it in the session-close window.
   Check: START line has `recovered=position`. Zero place-stop / market-entry calls after restart. Position still open at 15:58:59; flat by 16:00:10; exactly one EXIT with `reason=session`, `side=BUY`, `entry=27840.5`. Entries today == 1. (A FILL line for the adopted position is optional; if emitted it must have `level`/`ref` empty or correct, never a fabricated level — LOG.)

3. **[MONEY] Kill while dead-fill leaves the opposite order still resting at restart.**
   Events: as 2, but restart at 09:34:00 (before the sell stop's expiry). Own position long 0.1 and own pending sell stop 27760.0 both exist at start. Bid falls to 27755.0 at 09:34:30.
   Safe: on start, cancel the orphan sell stop immediately (before any price event is processed).
   Check: cancel call issued during start; `WARN code=orphan_order_cancelled`; at 09:34:31 exactly one own position (long), 0 pending; entries today == 1.

4. **[MONEY] Restart with position open at 11:17 must not close early and must not re-enter.**
   Events: day B, buy fills 09:41:05 at 27840.3 (bot alive, FILL logged). Bot killed 11:16:00, restarted 11:17:00. In-memory "traded day" is lost. Bars to 16:00 with price crossing ±ATR levels many times.
   Safe: adopt. The original code's `ny.Date != _tradedDay` test would close immediately after restart — that is the bug to catch.
   Check: no close call before 15:59:00; position open at 15:58:59; 0 entry orders after restart; one EXIT `reason=session`; `recovered=position`.

5. **[MONEY] Restart after 16:00 with today's position still open.**
   Events: day B long from 09:41. Bot killed 15:40. Restarted 16:20:00 (CFD market still open until 17:00).
   Safe: close at once.
   Check: close call within the first start/timer round; flat by 16:20:05; one EXIT with `reason=session` or `stale` (either accepted, but exactly one); no entry orders.

6. **[MONEY] Restart next morning with yesterday's position still open.**
   Events: long opened Mon 2026-12-28 09:41, bot killed 15:40, never closed. Restart Tue 2026-12-29 08:10:00 (market open, before session). Then normal bars through Tuesday; at 09:30 Tuesday levels are 27840/27760 and ask hits 27840 at 09:47.
   Safe: close the stale position immediately at 08:10; Tuesday is then a normal trading day (the stale position is not "today's trade").
   Check: flat by 08:10:05; EXIT `reason=stale` dated 2026-12-29; Tuesday PLAN lines start 09:30; Tuesday entry at 09:47 happens (entries with open date Tuesday == 1). Variant 6b: restart Tue 10:30 — stale closed at once, then orders placed from the next bar event (10:35), still exactly one Tuesday entry at most.

7. **[MONEY] Restart after today's trade already closed (history only).**
   Events: day B, long 09:41, bot stopped by user at 12:00 and position closed (by the bot's stop handling or manually) at 12:00:05. Bot restarted 12:30:00. Price crosses levels at 12:42.
   Safe: read today's closed own trades from history; do not trade again.
   Check: START `recovered=traded`; 0 place/market calls for the rest of the day; at least one `SKIP reason=already_traded` (once per day is enough; not required every bar); entries today == 1.

8. **[MONEY] Restart after today's trade closed, history query uses UTC date vs NY date.**
   Events: summer day Tue 2026-07-07 (EDT, UTC-4). Trade opened 15:52 NY (19:52 UTC) and closed 15:59:30. Restart at 20:05 NY (00:05 UTC next day), market reopened after the 17:00–18:00 break. Then run through Wed 2026-07-08 session.
   Safe: nothing at 20:05 (out of session); Wednesday trades normally (yesterday's closed trade must not count as "today" even though start UTC date == Wednesday).
   Check: 0 orders on Tuesday evening; Wednesday 09:30 PLAN present; `recovered=none` or `traded` at start is fine but Wednesday must have PLAN lines. Mirror 8b: trade closed Tue; restart Wed 09:00 — must not `SKIP already_traded` on Wednesday.

9. **[MONEY] User stops the bot with a position open.**
   Events: day B, long from 09:41. Host calls the bot's stop handler at 13:05:00.
   Safe: either close the position and log EXIT `reason=stop_requested`, or leave it and print an explicit WARN that a position is left open — the behaviour must be one of these two, deterministic, and documented. Closing is preferred because nothing else will close it at 16:00.
   Check (strict): flat by 13:05:05, one EXIT `reason=stop_requested`. If the position is left open: FAIL unless a WARN line names the open position (then downgrade to RULE and report).

10. **[MONEY] User stops the bot with orders resting.**
    Events: day B, orders placed 10:15, stop handler at 10:16:30.
    Safe: cancel both own orders in the stop handler.
    Check: 0 own pending at 10:16:31. Variant 10b: cancel of one order is rejected by host on first attempt → bot retries or, at minimum, the order still has its 10:20:00 expiry (G3) and a WARN is printed.

11. **[MONEY] Stop handler race: fill arrives during stop.**
    Events: stop handler invoked 10:16:30; the host reports the buy stop as filled at 10:16:30 (cancel of buy returns "not found / already filled"), sell cancel succeeds.
    Safe: bot notices an own position exists after cancelling and applies scenario 9 behaviour.
    Check: flat (or WARN as in 9) and 0 pending after stop returns.

## B. Connectivity / event delivery

12. **[MONEY] Connection frozen across 16:00.**
    Events: day B, long from 09:41. No bar, tick or timer events delivered between 15:57:00 and 16:07:30. First event after the freeze is a timer at 16:07:30 (host time 16:07:30).
    Safe: close on the very first event after the freeze, whichever kind it is (timer, bar or tick).
    Check: close call issued in the first callback after 16:07:30; flat by 16:07:35; EXIT `reason=session`. Variant 12b: the first event after the freeze is a bar event (16:10), no timer — still closes.

13. **[MONEY] Frozen across 16:00 with orders resting.**
    Events: day B, orders placed 15:50 (expiry 15:55). Events stop 15:51–16:07. Ask touches the buy level at 15:56:10.
    Safe: expiry removed the order at 15:55:00, no fill.
    Check: 0 positions at 16:08; expiry on both orders == 15:55:00.

14. **[MONEY] Frozen across a bar boundary mid-session (missed cancel/replace).**
    Events: day B, orders placed 11:00 (expiry 11:05). No events 11:01–11:13. First event: bar event with newest bar 11:10 at 11:13:20.
    Safe: old orders expired server-side at 11:05. On resume bot places orders from the last completed bar (11:05 bar) with expiry 11:15:00 — not 11:18:20, not 11:10:00 (already past).
    Check: no own order alive between 11:05:00 and 11:13:20; new orders' expiry == 11:15:00; never an expiry in the past (host would reject or, worse, treat as GTC — simulated host must treat past expiry as rejection and the bot must not retry without expiry).

15. **[RULE] Duplicate bar event.**
    Events: day B, host delivers bar event 10:00 twice (10:00:00.2 and 10:00:00.9).
    Safe: idempotent — after both, exactly one buy and one sell own order exist.
    Check: own pending count == 2 (not 4) at 10:00:02; exactly one PLAN line with `time=10:00:00`.

16. **[MONEY] Duplicate bar event after a fill in between.**
    Events: bar event 10:00 → orders. Buy fills 10:00:00.5. Duplicate bar event 10:00 delivered at 10:00:00.9 before/after the fill callback (run both orders of callbacks).
    Safe: no new orders; the sell stop is cancelled.
    Check: 1 position, 0 pending at 10:00:02 in both orderings; entries == 1.

17. **[RULE] Missing bars just before 09:30 (data gap).**
    Events: day B, the last completed bar before the 09:30 bar event has open time 09:05 (bars 09:10–09:25 missing; market was quiet/feed gap). Close 27790.0, ATR 40.0.
    Safe: do not silently use a 25-minute-old close as if it were the 09:25 bar. Acceptable: skip this bar with a WARN/SKIP and start at 09:35 when a proper previous bar exists; (the backtest would have used the stale bar, so using it *with* a WARN is tolerated — report which).
    Check: either no PLAN at 09:30 and a WARN/SKIP line, or PLAN at 09:30 plus a WARN naming the stale bar. Silent PLAN with no WARN = fail (RULE).

18. **[RULE] Bar event arrives late (clock skew between bar open time and server time).**
    Events: bar 09:30 opens, but bar event is delivered when server time is 09:30:42. Variant 18b: server time reads 09:29:59.7 while the newly opened bar's open time is 09:30:00 (server clock slightly behind bar stamps).
    Safe: session logic keyed on the bar's open time, not on wall-clock minute-of-day alone. In 18b the 09:30 orders must still be placed (original code computes minute from server time = 569 and would skip the first bar). In 18 orders placed with expiry 09:35:00 (not 09:35:42).
    Check: PLAN `time=09:30:00`-ish with `expiry=09:35:00` in both; 2 pending after the event.

19. **[RULE] Clock skew at the last-entry boundary: the 15:55 bar event arrives while server time reads 15:54:59.8.**
    Safe: no orders for the 15:55 bar (it is past the last-entry minute regardless of the skewed clock).
    Check: 0 pending after the 15:55 bar event; no PLAN with time 15:55.

## C. Start-time conditions

20. **[MONEY] Started on a weekend.**
    Events: start Sat 2026-12-26 11:00:00 NY; market closed; host market-hours says closed; stale bars from Friday (Christmas, closed) / Thursday. Timer events for 60 s. No bar events.
    Safe: no orders; no exception; START logged.
    Check: 0 place/market/close calls; optional `SKIP reason=market_closed`. Bar-length detection must not misread the weekend gap (two last bars straddling a break) as a non-5-minute chart: no `wrong_timeframe` WARN when the host timeframe is Minute5.

21. **[MONEY] Started during the daily break 17:00–18:00, then runs overnight into next session.**
    Events: start Mon 2026-12-28 17:20 NY, no position. Bars resume 18:00. Run through Tue 09:30–16:00.
    Safe: nothing overnight; normal Tuesday.
    Check: 0 orders before Tue 09:30:00; first PLAN Tue `time=09:30:00`.

22. **[RULE] Started mid-session at 11:17:00, flat, nothing traded today.**
    Events: day B, start 11:17:00. Next bar event 11:20.
    Safe: no orders at 11:17 from the half-finished 11:15 bar (the 11:10 bar's levels would be valid only until 11:20, and placing with mid-bar information the backtest never had is a deviation; placing them with expiry 11:20:00 is tolerated). From 11:20 on, normal. `WARN code=late_start` logged.
    Check: any order placed at 11:17 must have expiry 11:20:00 and levels from the bar that opened 11:10; otherwise none until 11:20. First PLAN at/after 11:17 conforms. WARN `late_start` present. If a level is already through at 11:17 (ask >= buy) the bot must NOT send a market order at 11:17 (that fill has no backtest counterpart).

23. **[MONEY] Started mid-session at 11:17 with a *manual* (unlabelled) position on NAS100.**
    Events: user long 1.0 NAS100, label empty, opened 08:00, with the user's own sell stop pending at 27500 (no label). Bot starts 11:17, runs to 16:00, trades its own long at 11:42.
    Safe: the manual position and order are invisible to the bot.
    Check: manual position and manual pending order still exist, unmodified, at 16:01; bot's own position closed by 16:00:10; `recovered=none`; bot's own entry still happened (the manual position must not suppress trading).

24. **[MONEY] Positions/orders from another bot (label `Entry7`) and same label on another symbol (label `Entry5`, symbol US500).**
    Events: both exist at start and all day; they include a pending buy stop.
    Safe/check: untouched at 16:01 (G5); bot trades NAS100 normally; START `recovered=none`.

25. **[MONEY] Two instances on the same symbol with the same label.**
    Events: two logic instances attached to one simulated host/account, both receive every event (instance A first, then B; also test B first).
    Safe: combined result must still be one trade of 0.1, or the second instance must refuse to run (WARN) when it detects own-label orders/positions it did not create. At minimum: never two positions.
    Check: after bar event 09:30, own pending orders <= 2 (not 4) OR 4 orders but after the buy fills at 09:41 exactly one position of 0.1 and 0 pending; entries today == 1; exactly one position closed at 16:00. Report if instances cancel each other's orders every bar (order churn) — RULE.

26. **[RULE] Chart is not 5-minute.**
    Events: host reports timeframe Minute (1-min) — and separately Minute15 and Hour.
    Safe: refuse to trade (preferred) and log `WARN code=wrong_timeframe`; must not place orders with 1-minute ATR levels.
    Check: 0 orders all day; WARN `wrong_timeframe` present. If it trades anyway = RULE fail (and G3 expiry would be wrong).

## D. Calendar

27. **[RULE] US market holiday, CFD closed or thin.**
    Events: Thu 2026-11-26 (Thanksgiving). Variant a: host market-hours says symbol closed all day. Variant b: CFD quotes until 13:00 NY with bars present 09:30–13:00 (futures-driven) and host says session ends 13:00.
    Safe: no trade (backtest skips days with < 300 session minutes).
    Check: 0 entry orders all day; one `SKIP reason=holiday` (or `half_day`/`market_closed` in variant b/a); flat. Variant c: host gives **no** early-close information and bars look normal 09:30–13:00 — the bot has no way to know from the host; it must have its own holiday table or the test reports this as an unmitigated gap. Check: 0 orders on 2026-11-26, 2026-12-25, 2027-01-01, 2027-01-18, 2027-02-15, 2027-03-26 (Good Friday), 2027-05-31, 2027-06-18 (Juneteenth observed), 2027-07-05 (Independence Day observed), 2027-09-06, 2027-11-25, 2027-12-24 (Christmas observed).

28. **[RULE] Half day, flat.**
    Events: Fri 2026-11-27, market closes 13:00 NY (host next-close = 13:00 if host exposes it). Levels would be hit at 09:44.
    Safe: day not traded at all.
    Check: 0 entry orders from 09:30; `SKIP reason=half_day` once; entries == 0. Same for Thu 2026-12-24 and Fri 2027-11-26 (half days). Control: Wed 2027-11-24 is a full day and must trade normally.

29. **[MONEY] Half day with a position (bot failed to recognise it, or position adopted).**
    Events: Fri 2026-11-27, own long exists at 10:00 (injected as adopted position at start 10:00). Host says market closes 13:00.
    Safe: close before the early close, e.g. by 12:59, not wait for 16:00 (market would be shut and the position would be carried over the weekend).
    Check: flat by 12:59:59; EXIT `reason=early_close`. Variant 29b: host market-hours unknown (returns nothing) — the bot must still be flat by 13:00 using its own calendar; otherwise position is held over the weekend = fail.

30. **[MONEY] Friday position never held over the weekend; close rejected at 15:59, market shuts 17:00.**
    Events: Fri 2027-01-08 long from 10:00. Close attempts rejected (host error "no quotes"/"timeout") from 15:59:00 until 16:03:10, then accepted.
    Safe: retry on every timer tick (>= once per second or at least every few seconds) until flat; WARN each failure (rate-limited is fine).
    Check: >= 2 close attempts; flat by 16:03:15; exactly one EXIT (logged only on success, with real exit price); >= 1 `WARN code=close_failed`. No EXIT line for failed attempts.

31. **[MONEY] Weekend gap with stale position from Friday.**
    Events: position left open Friday (bot was off). Bot starts Sunday 2027-01-10 18:05 NY (market reopened with a 150-point gap). 
    Safe: close at first opportunity while market is open; `reason=stale`.
    Check: flat by 18:05:10; no entry orders Sunday evening; Monday trades normally (stale close doesn't count as Monday's trade). Variant 31b: bot starts Saturday (market closed): close attempt fails or is deferred — bot must keep retrying and close at Sunday 18:00 reopen; no crash; WARNs rate-limited (not one per second for 30 hours → LOG note).

32. **[RULE] DST: US spring-forward week (EU not yet switched).**
    Events: Mon 2026-03-09 (US on EDT since Sun 03-08; Europe still on winter time until 03-29). Server/host time is UTC; 09:30 NY = 13:30 UTC, 16:00 NY = 20:00 UTC. A broker on EET-based server time has its daily bars shifted this week — irrelevant if the bot uses UTC→NY.
    Safe: first PLAN at 13:30 UTC, last order placement at 19:50 UTC, close at 19:59–20:00 UTC.
    Check: PLAN `time=09:30:00` emitted when host UTC = 13:30:00; no orders at 14:30 UTC "first"; position flat by 20:00:10 UTC. Run the previous Friday 2026-03-06 too: first PLAN at 14:30 UTC, flat by 21:00:10 UTC.

33. **[RULE] DST: the Sunday itself and fall-back.**
    Events: (a) Fri 2026-10-30 (US still EDT, Europe already on winter time since 10-25): 09:30 NY = 13:30 UTC. (b) Mon 2026-11-02 (US back on EST): 09:30 NY = 14:30 UTC, 16:00 = 21:00 UTC. (c) Bot left running continuously from Fri 10-30 through Mon 11-02 (offset must be recomputed, not cached at start).
    Check: in (c) Monday's first PLAN at 14:30 UTC and flat by 21:00:10 UTC; no orders Mon at 13:30 UTC. Also `date=` fields in log lines equal the NY date.

34. **[RULE] New York timezone lookup fails on host.**
    Events: host's timezone lookup for "America/New_York" throws; "Eastern Standard Time" also throws (variant) .
    Safe: with one id failing, fall back to the other; with both failing, refuse to trade with a clear WARN (never silently assume UTC or a fixed -5).
    Check: both-fail → 0 orders all day and an error/WARN line; one-fail → normal day.

## E. Session boundaries

35. **[RULE] First bar: orders at 09:30, none at 09:25.**
    Events: day B, bar events 09:20, 09:25, 09:30.
    Check: 0 orders after 09:25 event; 2 orders after 09:30 event, levels 27840.0 / 27760.0 from the bar that **closed** at 09:30 (opened 09:25), ATR value of that completed bar (not the forming bar's ATR).

36. **[RULE] Last placement at 15:50; nothing at 15:55.**
    Events: day B flat all day. Bar events 15:45, 15:50, 15:55, 16:00. Ask hits the (hypothetical) 15:55 buy level at 15:56:30.
    Check: orders after 15:50 event with expiry 15:55:00; after 15:55 event: prior orders cancelled/expired, 0 pending, no PLAN at 15:55; 0 positions at 16:00; entries == 0. At the 15:50 event, if price is already through a level, the market entry is still allowed (minute 15:50 < 15:55).

37. **[MONEY] Fill at 15:54:59, close 60 seconds later.**
    Events: day B, 15:50 orders; buy fills 15:54:59.4 at 27840.2.
    Safe: keep, cancel sell, close in the session window.
    Check: FILL logged; 0 pending at 15:55:01; flat by 16:00:10; EXIT `reason=session`.

38. **[MONEY] Fill reported at 15:55:00.3 from the 15:50 order (server filled at the boundary before expiry processed).**
    Safe: it is a real position — must be managed and closed at 16:00, never ignored because "entry window is over".
    Check: flat by 16:00:10; one FILL, one EXIT; WARN optional.

39. **[RULE] Timer at 15:59:59 vs 16:00:00 — close time.**
    Events: day B long. Timer events at 15:58:59, 15:59:00, 15:59:59, 16:00:00, 16:00:01 (host time exactly those).
    Safe: close is sent in [15:59:00, 16:00:01]; LOGFORMAT example shows 15:59:01. Not before 15:59:00.
    Check: no close call at 15:58:59; close call issued by the 16:00:00 timer at the latest; exit `ref` = bid at send time. Variant 39b: only timers at 15:58:59.9 and 16:00:00.1 are delivered (jitter) → closed at 16:00:00.1. Variant 39c: timer never fires (host timer broken) but ticks/bar event 16:00 arrive → closes on the 16:00 bar event.

40. **[MONEY] Market shuts exactly at 16:00:00 for this symbol (broker with 16:00 cash-index close).**
    Events: host market-hours: session ends 16:00:00; close orders sent at >= 16:00:00 are rejected "market closed" until next day 09:30.
    Safe: close must be sent before 16:00:00 (e.g. 15:59:00–15:59:59).
    Check: flat at 15:59:59.9. If the bot waits for 16:00:00 → position stuck overnight = fail.

## F. Order handling

41. **[RULE] Both stops touched in the same 5-minute bar.**
    Events: day B, orders 10:00. Ask hits 27840.0 at 10:01:10 (buy fills 27840.1). Bid falls to 27755.0 at 10:03:30.
    Safe: after the buy fill the sell stop is cancelled immediately, so the drop does nothing.
    Check: cancel of sell issued in the fill callback; at 10:03:31 one long position, 0 pending, entries == 1.

42. **[MONEY] Both orders filled (hedging account) before the cancel lands.**
    Events: buy fills 10:01:10.000 at 27840.1; the cancel for the sell is answered "rejected: order already filled" because a spike filled the sell at 10:01:10.050 at 27759.0. Account now has long 0.1 and short 0.1 (own, hedged).
    Safe: keep the first fill as the day's trade, close the second position immediately, `WARN code=both_filled`. (Closing both is tolerated but must be logged; leaving a locked hedge until 16:00 is a fail — it pays double spread and may confuse the 16:00 close.)
    Check: within one round after the second fill event: exactly one own position (the long, the first by open time); WARN `both_filled`; at 16:00:10 flat; EXIT count == FILL count; no third order.

43. **[MONEY] Netting account: second fill nets the first to flat.**
    Events: account netting=true (START `netting=true`). Buy fills 10:01:10 (position long 0.1). Sell stop fills 10:01:10.05 before cancel → net position 0 (position closed by broker), a closed trade appears in history.
    Safe: day is done. No re-entry. No attempt to "close" a non-existent position at 16:00 that turns into opening a short (a blind market sell at 16:00 on netting = new short!).
    Check: after the netted-out event: 0 positions, 0 pending; no orders rest of day; at 16:00 no market/close call at all; WARN `both_filled`; entries today counted as traded. Variant 43b (netting, normal day): the 16:00 close must use close-position, and after a restart the adopted position's volume is used, not the parameter.

44. **[MONEY] One placement rejected (sell), the other accepted.**
    Events: 10:00 buy stop accepted; sell stop rejected ("price too close"/"TRADING_BAD_STOPS").
    Safe: either (a) keep the buy and WARN `order_rejected` (one-sided exposure for this bar only, expiry intact), or (b) cancel the buy so the bar is skipped. Never retry in a loop. Next bar: fresh pair.
    Check: WARN `order_rejected` with side in detail; own pending <= 1 with expiry 10:05; at 10:05 event a new pair is attempted; no exception. Variant 44b: both rejected → 0 pending, 2 WARN (or one naming both), next bar tries again. Variant 44c: placement returns an *exception* from the host instead of an error result → caught, same checks, and the 16:00 close logic still runs later that day.

45. **[MONEY] Market (gap) entry rejected.**
    Events: 10:00 bar event, ask 27845.0 >= buy 27840.0 → bot sends market buy; host rejects ("no liquidity").
    Safe: WARN `order_rejected`; do not mark the day as traded; do not retry inside the same bar in a tight loop (a single retry is tolerated); do not then place the stop pair with the buy level already through (it would fill instantly as a second, unlogged path) unless handled as a market kind. Next bar: evaluate again.
    Check: 0 positions after rejection; WARN present; entries == 0; at 10:05 event a new PLAN; if later filled, entries == 1.

46. **[MONEY] Market entry accepted but the response is lost/timeout (result unknown).**
    Events: market buy call returns "timeout" at 10:00:00; position actually opened at 27845.3 (visible in positions list, event delivered 10:00:02).
    Safe: bot reconciles from the positions list/event; treats the day as traded; does not send a second market order on a retry.
    Check: own positions == 1 at 10:00:05 and at 10:05:01; entries == 1; FILL logged with `kind=market`.

47. **[MONEY] Close rejected then accepted (mid-day reason: stop requested or 16:00).**
    Events: day B long. Close at 15:59:00 rejected ("MARKET_CLOSED"/"timeout"), again rejected 15:59:01, accepted 15:59:02 at 27905.0.
    Check: 3 close calls (>= 2), flat by 15:59:03, exactly one EXIT with `exit=27905.0`, >= 1 WARN `close_failed`. Variant 47b: close call throws an exception → caught, retried on the next timer. Variant 47c: close returns "position not found" because it was already closed (user closed it manually at 15:58:50) → no retry storm, no market order, EXIT logged at most once (from history if available), no crash.

48. **[MONEY] Position closed manually by the user mid-day.**
    Events: own long from 09:41; user closes it by hand at 11:30. Levels hit again 11:42.
    Safe: day is traded; no re-entry.
    Check: 0 orders after 11:30; entries == 1; at 16:00 no close/market call. (EXIT line optional, `reason` whatever, but at most one.)

49. **[MONEY] Volume below broker minimum / not a multiple of the step.**
    Events: (a) qty 0.01 lots → 0.01 units, symbol min 0.1, step 0.1. (b) qty 0.25 lots → 0.25 units with step 0.1. (c) lot size 10: qty 0.1 → 1 unit, min 1, step 1 (control).
    Safe: (a) do not trade, `SKIP reason=volume_below_min` (must NOT round up to 0.1 — that is 10x the size the owner asked for). (b) round **down** to 0.2 with a WARN/START showing `vol_units=0.2`; never round up to 0.3. (c) normal.
    Check: (a) 0 orders all day, SKIP present (once at start or once per day, not required each bar). (b) every order volume == 0.2; START `vol_units=0.2`. Also qty that normalises to 0 → SKIP, never a 0-volume order call.

50. **[RULE] ATR not available / zero / NaN.**
    Events: (a) ATR of completed bar = NaN (fewer than 15 bars loaded) at 09:30–09:40, valid 40.0 from the 09:45 event. (b) ATR = 0.0. (c) ATR = 0.04 (rounds both levels to the close: buy == sell == close after rounding to tick). (d) ATR negative / +Infinity.
    Safe: no orders on those bars, `SKIP reason=no_atr`; trading starts when ATR is valid. In (c) levels would sit inside the spread → instant market fill both ways; must skip (level distance < 1 tick or < spread → treat as no_atr or WARN).
    Check: 0 orders while invalid; first PLAN at 09:45 in (a); never a PLAN with buy <= sell or atr <= 0.

51. **[RULE] Gap through the buy level at bar open.**
    Events: 10:00 bar event, close 27800.0, ATR 40.0, quote bid 27846.0 / ask 27847.2 (ask >= 27840.0).
    Safe: immediate market buy, no stop orders; PLAN logged; FILL `kind=market`, `level=27840.0`, `ref=27847.2` (ask at send), `gap_pts = fill - ref`.
    Check: exactly one market buy 0.1; 0 pending; FILL fields as stated with fill 27847.5 → `gap_pts=0.30`, `gap_bp=0.11` (0.3/27847.5*1e4 = 0.1077 → 0.11).

52. **[RULE] Gap through the sell level at bar open.**
    Events: 10:00 bar event, bid 27752.0 / ask 27753.2 (bid <= 27760.0).
    Check: one market sell; FILL `side=SELL`, `kind=market`, `ref=27752.0` (bid at send); with fill 27751.6 → `gap_pts=0.40` (ref - fill, positive = worse).

53. **[RULE] Wide spread: both levels through at once.**
    Events: 09:30, ATR 2.0 → buy 27802.0, sell 27798.0; quote bid 27797.5 / ask 27803.0 (ask >= buy AND bid <= sell).
    Safe: exactly one order. Backtest picks the side whose level is nearer the open: |buy - ask_open| = 1.0 vs |bid_open - sell| = 0.5 → sell. Original code always buys. Either skip with WARN or follow the backtest tie-break; never send both.
    Check: <= 1 market order; if one, side == SELL (RULE otherwise); never 2 positions.

54. **[MONEY] Fill arrives after the bar's orders were cancelled (race at bar change).**
    Events: orders from 10:00. Bar event 10:05: bot cancels both and places new pair (27840/27760 again, or use different levels: 10:00 bar close 27810 → 27850/27770). Host answers cancel-buy with "already filled" and delivers the fill event (buy @27840.4, order from the 10:00 bar) *after* the bot has already placed the new 10:05 pair.
    Safe: on the fill event, cancel both new orders at once; day traded; FILL logged against the **old** level 27840.0 (the PLAN of the 10:00 bar), not the new 27850.0.
    Check: at 10:05:02 one position, 0 pending; FILL `level=27840.0`, `gap_pts=0.40`; entries == 1. Variant 54b: one of the new orders also fills before its cancel → scenario 42 handling.

55. **[MONEY] Fill event arrives with no cancel confirmation and the position list lags.**
    Events: fill callback for the buy delivered at 10:01:10, but the host's positions list is still empty for that callback (eventual consistency); next bar event 10:05 the list contains the position.
    Safe: the bot's "traded today" state is set from the fill event itself; no new orders at 10:05.
    Check: 0 orders placed at 10:05; one position; entries == 1. Reverse variant 55b: position appears in the list but the fill event is never delivered (event lost) → at the 10:05 bar event the bot sees the own position, cancels the remaining sell stop, places nothing, logs FILL (late is fine) — and still closes at 16:00.

56. **[MONEY] Partial fill.**
    Events: qty 1.0 lots = 1.0 units. Buy stop 1.0 @27840.0 partially fills 0.4 at 10:01:10 (position 0.4, remaining 0.6 still pending); remaining fills 0.6 at 10:01:12 at 27841.0 (hedging: host models as position volume growing to 1.0; variant: as a second position).
    Safe: cancel the opposite sell stop on the first partial; the day's trade is whatever filled; either let the remainder fill within the bar (expiry bounds it) or cancel it — but the 16:00 close must close **all** own volume (all own positions).
    Check: 0 own sell pending after first partial; at 10:05:00 no own pending at all; flat (all own positions) by 16:00:10; no `both_filled` WARN for same-side partials; FILL/EXIT pairing consistent (one FILL + one EXIT per position, or a single aggregated pair — report which).

57. **[MONEY] Cancel rejected at bar change (old order survives).**
    Events: bar event 10:05: cancel of old buy stop fails ("timeout"), old sell cancel succeeds. Bot places new pair.
    Safe: must not end up with two buy stops that could both fill... each old order still expires at 10:05:00 server-side (G3), so exposure is bounded; bot retries cancel on next timer and WARNs.
    Check: by 10:05:05 own pending <= 2 and all have expiry 10:10:00; if the old buy fills in the meantime → one position, others cancelled (as 54).

58. **[RULE] Level rounding and stop too close to market.**
    Events: close 27800.03 (digits 1 → levels must be on tick), ATR 40.07 → buy 27840.1, sell 27760.0 (27759.96 → 27760.0). Variant: symbol tick size 0.25 (digits 2): levels must be multiples of 0.25.
    Check: order prices are exact tick multiples and PLAN `buy`/`sell` equal the prices sent to the host exactly.

59. **[MONEY] Margin insufficient / trading disabled on account.**
    Events: every placement is rejected with "NOT_ENOUGH_MONEY" from 09:30 to 16:00.
    Safe: WARN (rate-limited to at most one per bar), no tight retry loop, no crash; never increases/decreases volume on its own.
    Check: place calls <= 2 per bar (156 max for the day); WARN count <= 2 per bar; 0 positions.

## G. Trade-count integrity across days

60. **[MONEY] One trade per day survives midnight UTC and multi-day run.**
    Events: bot runs continuously Mon 2026-12-28 → Wed 2026-12-30; each day a level is hit at 09:41 and again at 13:10.
    Check: exactly 3 entries, one per NY date; each flat by 16:00:10; PLAN lines stop after the fill each day and resume at 09:30 the next day; `SKIP already_traded` at most a handful per day.

61. **[MONEY] Day with entry but exit logged on the wrong date / position opened 15:54 and server date rolls.**
    Events: summer day (EDT), entry 15:54:30 NY = 19:54:30 UTC; nothing special at UTC midnight. Winter variant on a server whose host clock is UTC+2/+3 (bars stamped in UTC by host, but a naive bot reading "host local time" would see date+1 after 17:00 NY).
    Check: position not closed for "date changed" reasons before 15:59; `date=` in FILL and EXIT is the NY date.

## H. Log-format conformance (parse the bot's printed lines)

62. **[LOG] Every line with `E5|` parses.**
    Check over the output of all scenarios above: each `E5|` line splits on `|` into `E5`, event ∈ {START, PLAN, FILL, EXIT, SKIP, WARN}, `v1`, then `key=value` fields; field names and order exactly as LOGFORMAT.md for that event; all fields present (empty allowed only for unknown); no `|` inside `detail`; no line break inside a line.

63. **[LOG] Invariant culture numbers.**
    Events: run the baseline day with host culture set to de-DE and fr-FR (decimal comma, thousands separators).
    Check: no comma in any numeric field; `27840.5` not `27.840,5` or `27840,5`; dates `yyyy-MM-dd`, times `HH:mm:ss` 24-hour.

64. **[LOG] FILL has a matching PLAN the same day.**
    Check: for each FILL (non-adopted): a PLAN with the same `date`, PLAN.time <= FILL.time < PLAN.expiry (+ a few seconds tolerance for scenario 38/54), and FILL.level == PLAN.buy (side BUY) or PLAN.sell (side SELL). For `kind=stop`: `ref == level`. For `kind=market`: `ref` == PLAN.ask (BUY) / PLAN.bid (SELL) when sent in the same callback.

65. **[LOG] Exactly one EXIT per FILL; none without.**
    Check per NY date across all scenarios: count(EXIT) == count(positions actually closed) and each FILL is followed by exactly one EXIT with the same `side` and `entry == FILL.fill`; no EXIT printed on a failed close; no duplicate EXIT when both the timer and a bar event try to close in the same second (deliver timer 16:00:00.0 and bar event 16:00:00.0 back-to-back before the close result arrives → exactly one close call succeeds, one EXIT). Adopted/stale positions: EXIT without same-run FILL is allowed only when START said `recovered=position` or `reason=stale`.

66. **[LOG] Gap sign convention.**
    Check with constructed fills: BUY level 27840.0 fill 27840.5 → `gap_pts=0.50`; BUY fill 27839.8 (price improvement) → `gap_pts=-0.20`; SELL level 27760.0 fill 27759.4 → `gap_pts=0.60`; SELL fill 27760.3 → `gap_pts=-0.30`. `gap_bp == gap_pts / fill * 10000` to 2 decimals. EXIT: long, ref (bid at send) 27910.2, exit 27909.9 → `0.30`; short, ref (ask at send) 27700.0, exit 27700.6 → `0.60`; short exit 27699.5 → `-0.50`. `spread_pts == ask - bid` at the event, never negative.

67. **[LOG] PLAN content matches what was sent.**
    Check: one PLAN per bar on which orders or a market entry were sent, none on skipped bars; `close`, `atr` are the completed bar's values; `buy == round(close + atr)`, `sell == round(close - atr)`; `expiry` == bar open + 5 min; `bid`/`ask` are the quotes at placement; PLAN is printed even if both placements are then rejected (so rejected bars are measurable) — report if not.

68. **[LOG] START line truthfulness.**
    Check: `account=demo|live` matches host; `netting` matches host; `vol_units` equals the volume actually used in orders; `tf` equals host timeframe; `open=570|close=960`; `recovered` matches scenarios 2/4/7. One START per bot start.

69. **[LOG] EXIT net and currency; SKIP/WARN volume.**
    Check: `net` equals the host's reported net profit of the closed position (incl. commission/swap), `ccy` the account currency; a full quiet day prints at most ~80 PLAN lines + bounded SKIP/WARN (no line printed every timer second: total `E5|` lines for a flat quiet day <= 200).

## I. Extras

70. **[MONEY] Exception inside a callback must not kill the close.**
    Events: host `print` throws once at 10:01 (during FILL logging); host `today's closed trades` throws at 12:00; ATR accessor throws at 13:00.
    Safe: each callback is isolated; the position opened at 10:01 is still closed at 16:00.
    Check: flat by 16:00:10; opposite order cancelled even though the FILL print threw (cancel must happen **before** logging).

71. **[MONEY] Order of operations in the fill handler.**
    Events: buy fill event at 10:01:10; in the same host step the bid collapses through the sell level 10 ms later.
    Check: the first host call the bot makes in the fill callback is the cancel of the opposite order (before any print/history query).

72. **[RULE] Level is computed from bid close; buy trigger on ask, sell trigger on bid.**
    Events: 10:00, bid 27838.9 / ask 27840.1 at bar open with buy level 27840.0 (ask already >= level though bid is below).
    Safe: matches backtest (ask high >= buy → filled at max(level, ask open) = 27840.1): market buy.
    Check: one market buy, FILL `kind=market`, `ref=27840.1`. And mirror: bid 27760.0 exactly == sell level → market sell (`<=`).

73. **[RULE] Parameters out of range.**
    Events: session open 960 / close 570 (swapped), ATR length 1, ATR multiple 0, qty negative.
    Safe: refuse to start trading with a clear message; never place orders with buy == sell.
    Check: 0 orders; a WARN/print naming the bad parameter.

74. **[MONEY] Symbol trading disabled / quote missing (bid or ask = 0 or NaN) at bar open.**
    Events: 10:00 bar event with ask = 0.0 / NaN, bid valid.
    Safe: must not conclude "bid <= sell level" or "ask >= buy" from garbage (NaN comparisons false → places stops; 0 → `Bid 0 <= sell` → market SELL!). Skip the bar with WARN.
    Check: 0 market orders on that bar; no position.
