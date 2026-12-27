// Scenario tests: Entry5Logic against the simulated broker. Each test names the fault it guards against.
// The quiet price series sits at 20000 with ATR 4, so the stop levels are 20004 / 19996 until a test moves price.
using System;
using System.Linq;
using System.Text.RegularExpressions;
using cAlgo.Robots;
using Xunit;

namespace Entry5.Tests
{
    public class LogicTests
    {
        private static readonly DateTime D = new DateTime(2026, 12, 29);      // a Tuesday, normal session
        private static DateTime U(int minute, int sec = 0) { return Scenario.Utc(D, minute, sec); }

        private static SimHost Day(Action<Scenario> setup = null, Action<SimHost> cfg = null, E5Settings s = null, bool start = true, DateTime? date = null)
        {
            var d = date ?? D;
            var sc = new Scenario();
            sc.Flat(d);
            if (setup != null) setup(sc);
            var h = sc.Host();
            if (cfg != null) cfg(h);
            h.RunTo(Scenario.Utc(d, 500));
            if (start) h.StartLogic(s);
            return h;
        }

        private static void Up(Scenario sc, int minute, DateTime? d = null) { sc.Set(d ?? D, minute, 20000, 20010, 19999, 20008); }
        private static void Down(Scenario sc, int minute, DateTime? d = null) { sc.Set(d ?? D, minute, 20000, 20001, 19990, 19992); }
        private static string F(string line, string key) { var m = Regex.Match(line, @"\|" + key + @"=([^|]*)"); Assert.True(m.Success, key + " missing in " + line); return m.Groups[1].Value; }

        // ------------------------------------------------------------------ the rule on a normal day
        [Fact]
        public void Normal_day_stop_fill_other_side_cancelled_exit_before_1600()
        {
            var h = Day(sc => Up(sc, 572));
            h.RunTo(U(570));
            Assert.Equal(0, h.StopOrdersPlaced);                       // nothing before the 09:30 bar
            h.RunTo(U(571));
            Assert.Equal(2, h.Orders.Count);
            Assert.All(h.Orders, o => Assert.Equal(U(574, 59), o.Expiry));   // server-side expiry on every order
            h.RunTo(U(573));
            Assert.Single(h.Own);
            Assert.Empty(h.Orders);                                    // one-cancels-other
            h.RunTo(U(959));
            Assert.Single(h.Own);
            h.RunTo(U(1000));
            Assert.Empty(h.Own);
            Assert.Empty(h.Orders);
            Assert.Single(h.OwnHistory);
            Assert.Equal(2, h.StopOrdersPlaced);                       // no orders after the day's trade

            Assert.Equal("E5|PLAN|v1|date=2026-12-29|time=09:30:00|symbol=NAS100|close=20000.0|atr=4.000|buy=20004.0|sell=19996.0|bid=20000.0|ask=20000.0|expiry=09:34:59", h.Lines("PLAN").Single());
            Assert.Equal("E5|FILL|v1|date=2026-12-29|time=09:32:20|symbol=NAS100|side=BUY|kind=stop|level=20004.0|ref=20004.0|fill=20004.0|gap_pts=0.000|gap_bp=0.00|spread_pts=0.0|vol_units=0.1", h.Lines("FILL").Single());
            Assert.Equal("E5|EXIT|v1|date=2026-12-29|time=15:59:50|symbol=NAS100|side=BUY|reason=session|entry=20004.0|ref=20000.0|exit=20000.0|gap_pts=0.000|gap_bp=0.00|spread_pts=0.0|net=-0.40|ccy=USD", h.Lines("EXIT").Single());
            Assert.Equal("E5|START|v1|symbol=NAS100|tf=Minute5|qty=0.1|vol_units=0.1|atr_len=15|atr_mult=1|open=570|close=960|account=demo|netting=false|recovered=none", h.Lines("START").Single());
            Assert.Equal(0, h.Count("WARN"));
            Assert.Equal(0, h.Count("SKIP"));
        }

        [Fact]
        public void Sell_side_with_spread_and_slippage_measures_the_gap_against_the_level_and_the_exit_against_the_ask()
        {
            var sc = new Scenario { Spread = 1.0 };
            sc.Flat(D);
            sc.Set(D, 580, 20000, 20001, 19990, 19992);
            var h = sc.Host();
            h.Slippage = 0.5;
            h.RunTo(U(500));
            h.StartLogic();
            h.RunTo(U(1000));
            var fill = h.Lines("FILL").Single();
            Assert.Equal("SELL", F(fill, "side"));
            Assert.Equal("stop", F(fill, "kind"));
            Assert.Equal("19996.0", F(fill, "level"));
            Assert.Equal("19996.0", F(fill, "ref"));
            Assert.Equal("19995.5", F(fill, "fill"));
            Assert.Equal("0.500", F(fill, "gap_pts"));
            Assert.Equal((0.5 / 19995.5 * 1e4).ToString("0.00"), F(fill, "gap_bp"));
            Assert.Equal("1.0", F(fill, "spread_pts"));
            var exit = h.Lines("EXIT").Single();
            Assert.Equal("SELL", F(exit, "side"));
            Assert.Equal("20001.0", F(exit, "ref"));       // a short is bought back at the ask
            Assert.Equal("20001.5", F(exit, "exit"));
            Assert.Equal("0.500", F(exit, "gap_pts"));
            Assert.Equal((0.5 / 20001.5 * 1e4).ToString("0.00"), F(exit, "gap_bp"));
            Assert.Equal("1.0", F(exit, "spread_pts"));
        }

        [Fact]
        public void Gap_through_the_level_at_the_bar_open_is_a_market_entry_measured_against_the_ask()
        {
            // fault 9: slippage was logged against the level even for market entries
            var h = Day(sc => sc.Set(D, 575, 20010, 20012, 20009, 20010), x => x.Slippage = 0.3);
            h.RunTo(U(576));
            Assert.Equal(1, h.MarketOrdersSent);
            Assert.Equal(2, h.StopOrdersPlaced);                       // only the 09:30 pair; none for the 09:35 bar
            Assert.Empty(h.Orders);
            var fill = h.Lines("FILL").Single();
            Assert.Equal("market", F(fill, "kind"));
            Assert.Equal("20004.0", F(fill, "level"));
            Assert.Equal("20010.0", F(fill, "ref"));
            Assert.Equal("20010.3", F(fill, "fill"));
            Assert.Equal("0.300", F(fill, "gap_pts"));
            Assert.Equal("09:35:00", F(fill, "time"));
            h.RunTo(U(1000));
            Assert.Single(h.OwnHistory);
        }

        [Theory]
        [InlineData(20002, true)]     // open nearer the buy level
        [InlineData(19998, false)]    // open nearer the sell level
        [InlineData(20000, true)]     // tie: buy, as in the backtest (<=)
        public void Both_levels_touched_in_one_minute_the_one_nearer_the_open_wins(double open, bool buy)
        {
            var h = Day(sc => sc.Set(D, 572, open, 20010, 19990, 20000));
            h.RunTo(U(573));
            Assert.Equal(buy, h.Own.Single().Buy);
            Assert.Empty(h.Orders);
            Assert.Equal(0, h.Count("WARN"));
        }

        [Fact]
        public void First_bar_is_0930_and_last_orders_go_in_at_1550_and_are_gone_by_1555()
        {
            // faults 6 and 7
            var h = Day(sc => { Up(sc, 955); Up(sc, 957); });
            h.RunTo(U(951));
            Assert.Equal(2, h.Orders.Count);
            Assert.All(h.Orders, o => Assert.Equal(U(954, 59), o.Expiry));
            int placed = h.StopOrdersPlaced;
            Assert.Equal(2 * 77, placed);                               // 09:30 ... 15:50 = 77 bars
            h.RunTo(U(955));
            Assert.Empty(h.Orders);
            h.RunTo(U(1000));
            Assert.Equal(placed, h.StopOrdersPlaced);                  // no pair at 15:55
            Assert.Empty(h.OwnHistory);
            Assert.Equal(0, h.Count("FILL"));
            Assert.Equal("15:50:00", F(h.Lines("PLAN").Last(), "time"));
        }

        [Fact]
        public void A_fill_in_the_last_entry_minute_1554_is_closed_at_the_session_end()
        {
            var h = Day(sc => Up(sc, 954));
            h.RunTo(U(1000));
            Assert.Equal("15:54:20", F(h.Lines("FILL").Single(), "time"));
            Assert.Equal("session", F(h.Lines("EXIT").Single(), "reason"));
            Assert.Empty(h.Own);
        }

        [Theory]
        [InlineData("2026-03-10", 13 * 60 + 30)]    // US summer time has started, Europe's has not
        [InlineData("2026-07-01", 13 * 60 + 30)]
        [InlineData("2026-11-03", 14 * 60 + 30)]    // US back on winter time
        [InlineData("2026-12-29", 14 * 60 + 30)]
        public void Session_follows_New_York_time_through_the_DST_weeks(string date, int utcMinuteOfOpen)
        {
            var d = DateTime.Parse(date, System.Globalization.CultureInfo.InvariantCulture);
            var h = Day(date: d);
            h.RunTo(Scenario.Utc(d, 1000));
            Assert.Equal("09:30:00", F(h.Lines("PLAN").First(), "time"));
            Assert.Equal(77, h.Count("PLAN"));
            Assert.Equal(d.AddMinutes(utcMinuteOfOpen), Scenario.Utc(d, 570));
        }

        [Fact]
        public void One_trade_a_day_over_several_days_and_nothing_at_the_weekend()
        {
            var d1 = new DateTime(2026, 12, 17);    // Thursday
            var sc = new Scenario();
            for (int i = 0; i < 5; i++) sc.Flat(d1.AddDays(i));                          // Thu Fri Sat Sun Mon
            foreach (int i in new[] { 0, 1, 2, 3, 4 }) { Up(sc, 600, d1.AddDays(i)); Down(sc, 700, d1.AddDays(i)); Up(sc, 800, d1.AddDays(i)); }
            var h = sc.Host();
            h.StartLogic();
            h.RunToEnd();
            var days = h.OwnHistory.Select(t => E5Calendar.ToNewYork(t.EntryTime).Date).ToList();
            Assert.Equal(new[] { d1, d1.AddDays(1), d1.AddDays(4) }, days);
            Assert.All(h.OwnHistory, t => Assert.Equal(959, (int)E5Calendar.ToNewYork(t.ExitTime).TimeOfDay.TotalMinutes));   // Friday too: flat before the weekend
            Assert.Empty(h.Own);
            Assert.Empty(h.Orders);
        }

        // ------------------------------------------------------------------ fault 1: orders outlive the bot
        [Fact]
        public void Bot_dies_with_orders_resting_the_server_expires_them()
        {
            var h = Day(sc => Up(sc, 580));
            h.RunTo(U(571));
            Assert.Equal(2, h.Orders.Count);
            h.KillLogic();
            h.RunTo(U(575));
            Assert.Empty(h.Orders);
            h.RunTo(U(1000));
            Assert.Empty(h.Own);
            Assert.Empty(h.History);
        }

        [Fact]
        public void Server_ignores_expiry_the_bot_cancels_client_side_every_bar_and_warns()
        {
            var h = Day(sc => Up(sc, 955), x => x.ExpiryEnforced = false);
            for (int m = 571; m <= 960; m++)
            {
                h.RunTo(U(m));
                Assert.True(h.Orders.Count <= 2, "orders piled up at minute " + m);
            }
            Assert.Empty(h.Orders);                                    // 15:50 pair removed although the server kept it
            Assert.Empty(h.Own);                                       // the 15:55 breakout found nothing to fill
            Assert.True(h.Count("WARN", "code=orphan_order_cancelled") > 0);
        }

        [Fact]
        public void Orphan_orders_of_our_label_found_at_start_are_cancelled_and_others_are_left_alone()
        {
            var h = Day(start: false);
            h.AddOrder(true, 0.1, 20500, null);
            h.AddOrder(false, 0.1, 19500, null);
            var manual = h.AddOrder(true, 1, 20600, null, "");
            h.StartLogic();
            Assert.Equal(new[] { manual }, h.Orders);
            Assert.Equal(2, h.Count("WARN", "code=orphan_order_cancelled"));
        }

        [Fact]
        public void Order_of_our_label_that_appears_later_without_being_planned_is_cancelled()
        {
            // e.g. a second instance on the same symbol
            var h = Day();
            h.RunTo(U(600));
            h.AddOrder(true, 0.1, 20500, U(900));
            h.RunTo(U(601));
            Assert.All(h.Orders, o => Assert.NotEqual(20500, o.Price));
            Assert.True(h.Count("WARN", "code=orphan_order_cancelled") > 0);
        }

        // ------------------------------------------------------------------ fault 2: restart
        [Fact]
        public void Restart_with_the_position_open_adopts_it_and_does_not_trade_again()
        {
            var h = Day(sc => { Up(sc, 572); Down(sc, 700); Up(sc, 800); });
            h.RunTo(U(600));
            h.KillLogic();
            h.RunTo(U(605));
            h.StartLogic();
            Assert.Contains("recovered=position", h.Lines("START").Last());
            h.RunTo(U(900));
            Assert.Single(h.Own);                                      // not closed "within a second"
            h.RunTo(U(1000));
            Assert.Empty(h.Own);
            Assert.Single(h.OwnHistory);                               // no second trade
            Assert.Equal(1, h.Count("FILL"));
            Assert.Equal("session", F(h.Lines("EXIT").Single(), "reason"));
            Assert.Equal(2, h.StopOrdersPlaced);
        }

        [Fact]
        public void Restart_after_todays_trade_is_closed_does_not_trade_again()
        {
            var h = Day(sc => { Up(sc, 572); Down(sc, 700); Up(sc, 800); });
            h.RunTo(U(600));
            h.ClosePosition(h.Own.Single().Id);                        // the user closes it by hand
            h.RunTo(U(601));
            Assert.Equal(1, h.Count("WARN", "code=closed_externally"));
            h.KillLogic();
            h.RunTo(U(605));
            h.StartLogic();
            Assert.Contains("recovered=traded", h.Lines("START").Last());
            h.RunTo(U(1000));
            Assert.Single(h.OwnHistory);
            Assert.Equal(2, h.StopOrdersPlaced);
            Assert.Equal(1, h.Count("SKIP", "reason=already_traded"));  // once, not once per bar
        }

        [Fact]
        public void Same_instance_does_not_trade_again_after_the_position_is_closed_by_hand()
        {
            var h = Day(sc => { Up(sc, 572); Down(sc, 700); });
            h.RunTo(U(600));
            h.ClosePosition(h.Own.Single().Id);
            h.RunTo(U(1000));
            Assert.Single(h.OwnHistory);
            Assert.Equal(2, h.StopOrdersPlaced);
        }

        [Fact]
        public void Restart_mid_session_when_the_broker_reports_no_history_still_makes_no_second_trade()
        {
            // assumption "History lists today's closed trades" wrong: the late-start rule is the backstop
            var h = Day(sc => { Up(sc, 572); Down(sc, 700); }, x => x.HistoryWorks = false);
            h.RunTo(U(600));
            h.ClosePosition(h.Own.Single().Id);
            h.KillLogic();
            h.RunTo(U(605));
            h.StartLogic();
            h.RunTo(U(1000));
            Assert.Single(h.OwnHistory);
            Assert.Equal(1, h.Count("WARN", "code=late_start"));
        }

        [Fact]
        public void Late_start_makes_no_entry_that_day_and_trades_normally_the_next_day()
        {
            var d2 = D.AddDays(1);
            var sc = new Scenario();
            sc.Flat(D); sc.Flat(d2);
            Up(sc, 700); Up(sc, 700, d2);
            var h = sc.Host();
            h.RunTo(U(600));
            h.StartLogic();
            h.RunToEnd();
            Assert.Equal(1, h.Count("WARN", "code=late_start"));
            Assert.Equal(d2, E5Calendar.ToNewYork(h.OwnHistory.Single().EntryTime).Date);
        }

        [Fact]
        public void Late_start_allowed_by_parameter_trades_the_same_day()
        {
            var h = Day(sc => Up(sc, 700), start: false);
            h.RunTo(U(600));
            h.StartLogic(new E5Settings { AllowLateStart = true });
            h.RunTo(U(1000));
            Assert.Single(h.OwnHistory);
            Assert.Equal(1, h.Count("WARN", "code=late_start"));
        }

        [Fact]
        public void Restart_after_1600_with_a_stale_position_closes_it_at_once()
        {
            var d2 = D.AddDays(1);
            var sc = new Scenario();
            sc.Flat(D); sc.Flat(d2);
            Up(sc, 700, d2);
            var h = sc.Host();
            h.RunTo(U(600));
            h.MarketOrder(true, 0.1);                                  // a position of ours, then the bot is gone all day
            h.RunTo(Scenario.Utc(d2, 480));
            Assert.Single(h.Own);
            h.StartLogic();
            Assert.Empty(h.Own);
            Assert.Equal("stale", F(h.Lines("EXIT").Single(), "reason"));
            h.RunToEnd();
            Assert.Equal(2, h.OwnHistory.Count);                       // the new day is traded normally
        }

        [Fact]
        public void Restart_at_1630_with_todays_position_still_open_closes_it()
        {
            var h = Day(sc => Up(sc, 572));
            h.RunTo(U(600));
            h.KillLogic();
            h.RunTo(U(990));
            Assert.Single(h.Own);
            h.StartLogic();
            Assert.Empty(h.Own);
            Assert.Equal("session", F(h.Lines("EXIT").Single(), "reason"));
        }

        // ------------------------------------------------------------------ fault 3: holidays and half days
        [Theory]
        [InlineData("2026-12-25", "holiday")]
        [InlineData("2026-12-24", "half_day")]
        [InlineData("2027-06-18", "holiday")]
        [InlineData("2027-11-26", "half_day")]
        public void Holidays_and_half_days_are_not_traded_whatever_the_broker_says(string date, string reason)
        {
            var d = DateTime.Parse(date, System.Globalization.CultureInfo.InvariantCulture);
            var h = Day(sc => Up(sc, 600, d), x => x.ScheduleReported = false, date: d);
            h.RunTo(Scenario.Utc(d, 1000));
            Assert.Equal(0, h.StopOrdersPlaced);
            Assert.Empty(h.History);
            Assert.Equal(1, h.Count("SKIP"));                          // once a day
            Assert.Equal(reason, F(h.Lines("SKIP").Single(), "reason"));
            Assert.Equal("NAS100", F(h.Lines("SKIP").Single(), "symbol"));
        }

        [Fact]
        public void Broker_schedule_shows_an_early_close_the_calendar_does_not_know_no_trade()
        {
            var h = Day(sc => Up(sc, 600), x => x.ClosedFromUtc = U(780));
            h.RunTo(U(1000));
            Assert.Equal(0, h.StopOrdersPlaced);
            Assert.Equal(1, h.Count("SKIP", "reason=half_day"));
            Assert.Equal(1, h.Count("WARN", "code=broker_early_close"));
        }

        [Fact]
        public void Broker_announces_an_early_close_after_the_entry_position_is_closed_before_it()
        {
            var h = Day(sc => Up(sc, 572));
            h.RunTo(U(600));
            h.ClosedFromUtc = U(780);
            h.RunTo(U(1000));
            Assert.Empty(h.Own);
            var exit = h.Lines("EXIT").Single();
            Assert.Equal("early_close", F(exit, "reason"));
            Assert.Equal("12:59:00", F(exit, "time"));
        }

        [Fact]
        public void Position_found_on_a_half_day_is_closed_before_1300_by_the_calendar_alone()
        {
            var d = new DateTime(2026, 12, 24);
            var h = Day(x => { }, x => x.ScheduleReported = false, start: false, date: d);
            h.RunTo(Scenario.Utc(d, 600));
            h.MarketOrder(true, 0.1);
            h.RunTo(Scenario.Utc(d, 605));
            h.StartLogic();
            h.RunTo(Scenario.Utc(d, 900));
            Assert.Empty(h.Own);
            var exit = h.Lines("EXIT").Single();
            Assert.Equal("early_close", F(exit, "reason"));
            Assert.Equal("12:59:50", F(exit, "time"));
        }

        [Fact]
        public void Market_shut_at_exit_time_close_is_retried_with_back_off_until_it_works()
        {
            // early close nobody announced: the 16:00 close fails. It must neither be silent nor hammer the server.
            var d2 = D.AddDays(1);
            var sc = new Scenario();
            sc.Flat(D); sc.Flat(d2);
            Up(sc, 572);
            var h = sc.Host();
            h.ScheduleReported = false;
            h.ClosedFromUtc = U(780);
            h.ClosedToUtc = Scenario.Utc(d2, 420);
            h.RunTo(U(500));
            h.StartLogic();
            h.RunTo(Scenario.Utc(d2, 419));
            Assert.Single(h.Own);
            Assert.True(h.Count("WARN", "code=close_failed") >= 3);
            Assert.True(h.CloseRequests < 5000, "close attempts: " + h.CloseRequests);    // every 10 seconds at most once the session end is 5 minutes past
            Assert.True(h.Count("WARN", "code=close_failed") < 40, "warnings: " + h.Count("WARN", "code=close_failed"));   // the warnings are rate-limited, not the retries
            Assert.Equal(h.Lines("WARN").Count(), h.Lines("WARN").Distinct().Count());     // no two WARN lines identical
            h.RunTo(Scenario.Utc(d2, 425));
            Assert.Empty(h.Own);                                       // closed as soon as the market is back
            Assert.Equal("stale", F(h.Lines("EXIT").Single(), "reason"));
        }

        // ------------------------------------------------------------------ fault 4: results and volume
        [Fact]
        public void Sell_stop_rejected_the_buy_stop_is_removed_and_the_next_bar_tries_again()
        {
            var h = Day(null, x => x.RejectSellStops = 1);
            h.RunTo(U(571));
            Assert.Empty(h.Orders);                                    // never a one-sided bracket
            Assert.Equal(1, h.Count("WARN", "code=order_rejected"));
            h.RunTo(U(576));
            Assert.Equal(2, h.Orders.Count);
        }

        [Fact]
        public void Buy_stop_rejected_no_sell_stop_is_sent()
        {
            var h = Day(null, x => x.RejectBuyStops = 1);
            h.RunTo(U(571));
            Assert.Empty(h.Orders);
            Assert.Equal(0, h.StopOrdersPlaced);
            Assert.Equal(1, h.Count("WARN", "code=order_rejected"));
        }

        [Fact]
        public void Market_entry_rejected_is_reported_and_leaves_nothing_behind()
        {
            var h = Day(sc => sc.Set(D, 575, 20010, 20012, 20009, 20010), x => x.RejectMarketOrders = 1);
            h.RunTo(U(576));
            Assert.Empty(h.Own);
            Assert.Empty(h.Orders);
            Assert.Equal(1, h.Count("WARN", "code=order_rejected"));
            Assert.Equal(0, h.Count("FILL"));
        }

        [Fact]
        public void Volume_below_the_symbol_minimum_no_orders()
        {
            var h = Day(sc => Up(sc, 600), x => { x.VolMin = 1; x.VolStep = 1; });
            h.RunTo(U(1000));
            Assert.Equal(0, h.StopOrdersPlaced);
            Assert.Equal(1, h.Count("SKIP", "reason=volume_below_min"));
            Assert.Contains("vol_units=0|", h.Lines("START").Single());
        }

        [Fact]
        public void Volume_is_rounded_down_to_the_step()
        {
            var h = Day(null, null, new E5Settings { Quantity = 0.37 });
            h.RunTo(U(571));
            Assert.All(h.Orders, o => Assert.Equal(0.3, o.Vol, 9));
        }

        [Fact]
        public void Close_rejected_three_times_is_retried_and_reported()
        {
            var h = Day(sc => Up(sc, 572), x => x.FailCloses = 3);
            h.RunTo(U(965));
            Assert.Empty(h.Own);
            Assert.Equal(3, h.Count("WARN", "code=close_failed"));
            Assert.Equal(4, h.CloseRequests);
            Assert.Equal(1, h.Count("EXIT"));
        }

        // ------------------------------------------------------------------ fault 5: timeframe
        [Fact]
        public void Wrong_chart_timeframe_no_entries()
        {
            var h = Day(sc => Up(sc, 600), x => x.FiveMinute = false);
            h.RunTo(U(1000));
            Assert.Equal(0, h.StopOrdersPlaced);
            Assert.Equal(1, h.Count("WARN", "code=wrong_timeframe"));
        }

        [Fact]
        public void Started_in_a_market_break_still_uses_five_minute_bars()
        {
            // the old code measured the bar length from the gap between the last two bars
            var h = Day(sc => sc.Remove(D, 440, 500));
            h.RunTo(U(571));
            Assert.All(h.Orders, o => Assert.Equal(U(574, 59), o.Expiry));
            Assert.Equal(2, h.Orders.Count);
        }

        [Fact]
        public void Live_account_is_refused_unless_allowed()
        {
            var h = Day(sc => Up(sc, 600), x => x.Live = true);
            h.RunTo(U(1000));
            Assert.Equal(0, h.StopOrdersPlaced);
            Assert.Equal(1, h.Count("WARN", "code=live_account"));
            Assert.Contains("account=live", h.Lines("START").Single());
        }

        // ------------------------------------------------------------------ fault 8: both stops fill
        [Fact]
        public void Hedging_account_both_stops_filled_before_the_cancel_arrives_second_is_closed_at_once()
        {
            var h = Day(sc => sc.Set(D, 572, 20000, 20010, 19990, 20000), x => x.BothFillSameMinute = true);
            h.RunTo(U(573));
            Assert.Single(h.Own);                                      // never left long and short
            Assert.True(h.Own.Single().Buy);                           // the first fill is kept
            Assert.Equal(1, h.Count("WARN", "code=both_filled"));
            Assert.Equal(2, h.Count("FILL"));
            Assert.Equal("both_filled", F(h.Lines("EXIT").Single(), "reason"));
            h.RunTo(U(1000));
            Assert.Empty(h.Own);
            Assert.Equal(2, h.OwnHistory.Count);
            Assert.Equal(2, h.StopOrdersPlaced);
        }

        [Fact]
        public void Netting_account_both_stops_filled_ends_flat_and_does_not_trade_again()
        {
            var h = Day(sc => { sc.Set(D, 572, 20000, 20010, 19990, 20000); Up(sc, 700); }, x => { x.BothFillSameMinute = true; x.Netting = true; });
            h.RunTo(U(1000));
            Assert.Empty(h.Positions);
            Assert.Equal(2, h.StopOrdersPlaced);                       // no further orders that day
            Assert.Single(h.History);                                  // the second fill closed the first
            Assert.Equal(1, h.Count("SKIP", "reason=already_traded"));
        }

        [Fact]
        public void Position_opened_event_never_arrives_the_timer_finds_the_position_and_cancels_the_other_stop()
        {
            var h = Day(sc => Up(sc, 572), x => x.ReportOpenedEvents = false);
            h.RunTo(U(573));
            Assert.Single(h.Own);
            Assert.Empty(h.Orders);
            Assert.Equal("stop", F(h.Lines("FILL").Single(), "kind"));
            h.RunTo(U(1000));
            Assert.Equal(1, h.Count("FILL"));
            Assert.Single(h.OwnHistory);
        }

        [Fact]
        public void Market_fill_is_logged_once_whether_it_comes_by_result_by_event_or_by_timer()
        {
            foreach (var mode in new[] { 0, 1, 2 })
            {
                var h = Day(sc => sc.Set(D, 575, 20010, 20012, 20009, 20010), x => { x.MarketOrderReturnsPosition = mode != 1; x.ReportOpenedEvents = mode != 2; if (mode == 1) x.ReportOpenedEvents = false; });
                h.RunTo(U(1000));
                Assert.Equal(1, h.Count("FILL"));
                Assert.Equal("market", F(h.Lines("FILL").Single(), "kind"));
                Assert.Equal("20010.0", F(h.Lines("FILL").Single(), "ref"));
                Assert.Single(h.OwnHistory);
            }
        }

        // ------------------------------------------------------------------ fault 9: partial fills
        [Fact]
        public void Partial_fill_is_reported_the_rest_is_cancelled_and_the_whole_position_is_closed()
        {
            var h = Day(sc => Up(sc, 572), x => { x.PartialFillFraction = 0.5; x.PartialRemainderStays = true; }, new E5Settings { Quantity = 0.4 });
            h.RunTo(U(573));
            Assert.Equal(0.2, h.Own.Single().Vol, 9);
            Assert.Empty(h.Orders);                                    // remainder and the other side both gone
            Assert.Equal(1, h.Count("WARN", "code=partial_fill"));
            Assert.Equal("0.2", F(h.Lines("FILL").Single(), "vol_units"));
            h.RunTo(U(1000));
            Assert.Empty(h.Own);
            Assert.Single(h.OwnHistory);
        }

        // ------------------------------------------------------------------ connection loss
        [Fact]
        public void Connection_frozen_across_1600_position_is_closed_when_events_resume()
        {
            var h = Day(sc => Up(sc, 572));
            h.RunTo(U(900));
            h.Frozen = true;
            h.RunTo(U(963));
            Assert.Single(h.Own);
            h.Frozen = false;
            h.RunTo(U(964));
            Assert.Empty(h.Own);
            var exit = h.Lines("EXIT").Single();
            Assert.Equal("session", F(exit, "reason"));
            Assert.Equal("16:03:00", F(exit, "time"));
        }

        [Fact]
        public void Disconnected_at_1600_the_close_fails_and_goes_through_after_reconnect()
        {
            var h = Day(sc => Up(sc, 572));
            h.RunTo(U(958));
            h.Disconnected = true;
            h.RunTo(U(965));
            Assert.Single(h.Own);
            Assert.True(h.Count("WARN", "code=close_failed") >= 1);
            h.Disconnected = false;
            h.RunTo(U(967));
            Assert.Empty(h.Own);
        }

        [Fact]
        public void Fill_during_a_freeze_other_stop_expires_at_the_server_position_is_adopted_and_closed_on_time()
        {
            var h = Day(sc => { Up(sc, 572); Down(sc, 576); });
            h.RunTo(U(571));
            h.Frozen = true;
            h.RunTo(U(580));
            Assert.Single(h.Positions);                                // the sell stop expired at 09:34:59 before the 09:36 drop
            Assert.Empty(h.Orders);
            h.Frozen = false;
            h.RunTo(U(1000));
            Assert.Single(h.OwnHistory);
            Assert.Equal("stop", F(h.Lines("FILL").Single(), "kind"));
            Assert.Equal("09:32:20", F(h.Lines("FILL").Single(), "time"));
            Assert.Equal("session", F(h.Lines("EXIT").Single(), "reason"));
        }

        [Fact]
        public void Both_stops_fill_during_a_freeze_on_a_hedging_account_resolved_when_events_resume()
        {
            var h = Day(sc => { Up(sc, 572); Down(sc, 573); });
            h.RunTo(U(571));
            h.Frozen = true;
            h.RunTo(U(580));
            Assert.Equal(2, h.Own.Count);
            h.Frozen = false;
            h.RunTo(U(581));
            Assert.Single(h.Own);
            Assert.True(h.Own.Single().Buy);
            Assert.Equal(1, h.Count("WARN", "code=both_filled"));
        }

        [Fact]
        public void Fill_after_1555_from_an_order_the_server_failed_to_expire_is_closed_at_once()
        {
            var h = Day(sc => Up(sc, 956), x => x.ExpiryEnforced = false);
            h.RunTo(U(951));
            h.Frozen = true;                                           // the bot cannot cancel client-side either
            h.RunTo(U(957));
            Assert.Single(h.Own);
            h.Frozen = false;
            h.RunTo(U(958));
            Assert.Empty(h.Own);
            Assert.Equal(1, h.Count("WARN", "code=late_fill"));
            Assert.Equal("late_fill", F(h.Lines("EXIT").Single(), "reason"));
        }

        // ------------------------------------------------------------------ the user's own positions, stopping the bot
        [Fact]
        public void Manual_position_on_the_same_symbol_is_never_touched()
        {
            var h = Day(sc => Up(sc, 572), start: false);
            var manual = h.AddManualPosition(false, 5);
            h.StartLogic();
            h.RunTo(U(1000));
            Assert.Single(h.OwnHistory);
            Assert.Equal(new[] { manual }, h.Positions);
            h.StopLogic();
            Assert.Equal(new[] { manual }, h.Positions);
            Assert.Equal(0, h.Count("WARN"));
        }

        [Fact]
        public void Netting_account_with_a_manual_position_no_entries()
        {
            var h = Day(sc => Up(sc, 600), x => x.Netting = true, start: false);
            h.AddManualPosition(true, 5);
            h.StartLogic();
            h.RunTo(U(1000));
            Assert.Equal(0, h.StopOrdersPlaced);
            Assert.Equal(5, h.Positions.Single().Vol);
            Assert.True(h.Count("WARN", "code=foreign_position") >= 1);
        }

        [Fact]
        public void User_stops_the_bot_orders_are_cancelled()
        {
            var h = Day();
            h.RunTo(U(571));
            Assert.Equal(2, h.Orders.Count);
            h.StopLogic();
            Assert.Empty(h.Orders);
        }

        [Fact]
        public void User_stops_the_bot_with_a_position_open_it_is_closed()
        {
            var h = Day(sc => Up(sc, 572));
            h.RunTo(U(600));
            h.StopLogic();
            Assert.Empty(h.Own);
            Assert.Equal("stop_requested", F(h.Lines("EXIT").Single(), "reason"));
        }

        [Fact]
        public void User_stops_the_bot_with_closing_switched_off_position_stays_and_a_warning_says_so()
        {
            var h = Day(sc => Up(sc, 572), null, new E5Settings { ClosePositionOnStop = false });
            h.RunTo(U(600));
            h.StopLogic();
            Assert.Single(h.Own);
            Assert.Equal(1, h.Count("WARN", "code=position_left_open"));
        }

        [Fact]
        public void Stop_requested_but_the_close_fails_a_warning_tells_the_user_to_close_by_hand()
        {
            var h = Day(sc => Up(sc, 572), x => { });
            h.RunTo(U(600));
            h.FailCloses = 1;
            h.StopLogic();
            Assert.Single(h.Own);
            Assert.Equal(1, h.Count("WARN", "code=position_left_open"));
        }

        // ------------------------------------------------------------------ data problems
        [Fact]
        public void No_ATR_yet_at_the_open_is_a_warning_and_the_bot_trades_once_the_ATR_exists()
        {
            // fault 7: a condition of one bar must not block the day (the backtest has NaN levels on those bars only)
            var sc = new Scenario();
            sc.Flat(D, fromMinute: 540);                               // only six bars before 09:30; the 15th completes at 10:15
            Up(sc, 700);
            var h = sc.Host();
            h.StartLogic();
            h.RunTo(U(614));
            Assert.Equal(0, h.StopOrdersPlaced);
            h.RunTo(U(616));
            Assert.Equal(2, h.Orders.Count);                           // first pair at the 10:15 bar
            h.RunToEnd();
            Assert.Equal(0, h.Count("SKIP"));
            Assert.InRange(h.Count("WARN", "code=no_atr"), 1, 2);      // rate-limited, not one per bar
            Assert.Equal(1, h.Count("FILL"));
            Assert.Single(h.OwnHistory);
        }

        [Fact]
        public void An_exception_inside_the_host_does_not_escape_the_logic()
        {
            var h = Day(sc => Up(sc, 572));
            var bad = new Entry5Logic(null, new E5Settings());         // every host call throws
            bad.OnStart(); bad.OnBar(); bad.OnTimer(); bad.OnPositionOpened(new E5Position()); bad.OnStop();
            h.RunTo(U(1000));
            Assert.Single(h.OwnHistory);
        }

        [Fact]
        public void Every_log_line_follows_the_format()
        {
            var h = Day(sc => Up(sc, 577), x => { x.RejectSellStops = 1; });
            h.RunTo(U(1000));
            var d = @"date=\d{4}-\d\d-\d\d\|time=\d\d:\d\d:\d\d";
            var n = @"-?\d+(\.\d+)?";
            foreach (var l in h.Log)
            {
                string pat;
                if (l.StartsWith("E5|START|")) pat = @"^E5\|START\|v1\|symbol=[^|]+\|tf=[^|]+\|qty=" + n + @"\|vol_units=" + n + @"\|atr_len=\d+\|atr_mult=" + n + @"\|open=\d+\|close=\d+\|account=(demo|live)\|netting=(true|false)\|recovered=(none|position|traded)$";
                else if (l.StartsWith("E5|PLAN|")) pat = @"^E5\|PLAN\|v1\|" + d + @"\|symbol=[^|]+\|close=" + n + @"\|atr=" + n + @"\|buy=" + n + @"\|sell=" + n + @"\|bid=" + n + @"\|ask=" + n + @"\|expiry=\d\d:\d\d:\d\d$";
                else if (l.StartsWith("E5|FILL|")) pat = @"^E5\|FILL\|v1\|" + d + @"\|symbol=[^|]+\|side=(BUY|SELL)\|kind=(stop|market|)\|level=(" + n + @")?\|ref=(" + n + @")?\|fill=" + n + @"\|gap_pts=(" + n + @")?\|gap_bp=(" + n + @")?\|spread_pts=" + n + @"\|vol_units=" + n + "$";
                else if (l.StartsWith("E5|EXIT|")) pat = @"^E5\|EXIT\|v1\|" + d + @"\|symbol=[^|]+\|side=(BUY|SELL)\|reason=[a-z_]+\|entry=" + n + @"\|ref=" + n + @"\|exit=" + n + @"\|gap_pts=" + n + @"\|gap_bp=" + n + @"\|spread_pts=" + n + @"\|net=" + n + @"\|ccy=[A-Z]+$";
                else if (l.StartsWith("E5|SKIP|")) pat = @"^E5\|SKIP\|v1\|" + d + @"\|symbol=[^|]+\|reason=[a-z_]+$";
                else pat = @"^E5\|WARN\|v1\|" + d + @"\|symbol=[^|]+\|code=[a-z_]+\|detail=[^|]*$";
                Assert.Matches(pat, l);
            }
            Assert.True(h.Count("WARN") >= 1 && h.Count("PLAN") >= 1 && h.Count("FILL") == 1 && h.Count("EXIT") == 1);
        }
    }

    /// <summary>The faults found by the independent tester (numbering as in the fix list).</summary>
    public class FaultFixTests
    {
        private static readonly DateTime D = new DateTime(2026, 12, 29);
        private static DateTime U(int minute, int sec = 0) { return Scenario.Utc(D, minute, sec); }
        private static string F(string line, string key) { var m = Regex.Match(line, @"\|" + key + @"=([^|]*)"); Assert.True(m.Success, key + " missing in " + line); return m.Groups[1].Value; }

        private static SimHost Day(Action<Scenario> setup = null, Action<SimHost> cfg = null, E5Settings s = null, bool start = true)
        {
            var sc = new Scenario();
            sc.Flat(D);
            if (setup != null) setup(sc);
            var h = sc.Host();
            if (cfg != null) cfg(h);
            h.RunTo(U(500));
            if (start) h.StartLogic(s);
            return h;
        }
        private static void Up(Scenario sc, int minute) { sc.Set(D, minute, 20000, 20010, 19999, 20008); }

        // ---- 1. close retries
        [Fact]
        public void F1a_Close_rejected_for_eight_seconds_before_a_1600_market_close_is_retried_every_second_and_gets_out()
        {
            var h = Day(sc => Up(sc, 572), x =>
            {
                x.ScheduleReported = false;
                x.FineTimerFromUtc = U(958); x.FineTimerToUtc = U(966);
                x.CloseRejectedFromUtc = U(959, 50); x.CloseRejectedToUtc = U(959, 58);
                x.ClosedFromUtc = U(960);                              // the broker stops trading the symbol at 16:00:00
            });
            h.RunTo(U(960));
            Assert.Empty(h.Own);                                       // flat before the market shut
            Assert.Equal("15:59:58", F(h.Lines("EXIT").Single(), "time"));
            Assert.Equal(9, h.CloseRequests);                          // :50 ... :58, one a second
            Assert.InRange(h.Count("WARN", "code=close_failed"), 1, 4);
            Assert.Equal(h.Lines("WARN").Count(), h.Lines("WARN").Distinct().Count());
        }

        [Fact]
        public void F1b_Close_rejected_until_160310_is_flat_within_a_second_of_it()
        {
            var h = Day(sc => Up(sc, 572), x =>
            {
                x.FineTimerFromUtc = U(958); x.FineTimerToUtc = U(970);
                x.CloseRejectedFromUtc = U(959, 50); x.CloseRejectedToUtc = U(963, 10);
            });
            h.RunTo(U(963));
            Assert.Single(h.Own);
            h.RunTo(U(964));
            Assert.Empty(h.Own);
            Assert.Equal("16:03:10", F(h.Lines("EXIT").Single(), "time"));
            Assert.Equal(202, h.CloseRequests);                        // every second from 15:59:50 to 16:03:10, plus once more on the 16:00 bar event
            Assert.InRange(h.Count("WARN", "code=close_failed"), 3, 12);   // first three, then one per 30 seconds
        }

        [Fact]
        public void F1c_Long_after_the_session_end_the_close_is_still_tried_every_ten_seconds()
        {
            var h = Day(sc => Up(sc, 572), x =>
            {
                x.FineTimerFromUtc = U(958); x.FineTimerToUtc = U(1000);
                x.CloseRejectedFromUtc = U(959, 50); x.CloseRejectedToUtc = U(990);
            });
            h.RunTo(U(965));                                           // 16:05:00: end of the every-second phase
            int fast = h.CloseRequests;
            Assert.Equal(311, fast);                                   // 15:59:50 ... 16:04:59, plus once more on the 16:00 bar event
            h.RunTo(U(975));
            Assert.Equal(60, h.CloseRequests - fast);                  // then one per 10 seconds, never slower
            h.RunTo(U(991));
            Assert.Empty(h.Own);
            Assert.True(h.Count("WARN", "code=close_failed") < 20);
        }

        [Fact]
        public void F1d_A_close_failing_since_the_morning_is_tried_every_second_again_around_the_session_close()
        {
            var d2 = D.AddDays(1);
            var sc = new Scenario();
            sc.Flat(D); sc.Flat(d2);
            var h = sc.Host();
            h.RunTo(U(600));
            h.MarketOrder(true, 0.1);                                  // yesterday's position, nobody watching
            h.RunTo(Scenario.Utc(d2, 600));
            h.FineTimerFromUtc = Scenario.Utc(d2, 958); h.FineTimerToUtc = Scenario.Utc(d2, 961);
            h.CloseRejectedFromUtc = Scenario.Utc(d2, 600); h.CloseRejectedToUtc = Scenario.Utc(d2, 959, 55);
            h.StartLogic();                                            // 10:00 the next day: the stale close is rejected all day
            h.RunTo(Scenario.Utc(d2, 959));
            Assert.Single(h.Own);
            h.RunTo(Scenario.Utc(d2, 960));
            Assert.Empty(h.Own);
            Assert.Equal("15:59:55", F(h.Lines("EXIT").Single(), "time"));   // not the next 10-second slot
        }

        // ---- 2. cancel before logging; a failing Print or a failing cancel cannot keep the other side alive
        [Fact]
        public void F2a_On_a_fill_the_cancel_of_the_other_side_is_sent_before_anything_is_printed()
        {
            var h = Day(sc => Up(sc, 572), x => x.Journal = new System.Collections.Generic.List<string>());
            h.RunTo(U(573));
            int begin = h.Journal.IndexOf("event:opened:begin"), end = h.Journal.IndexOf("event:opened:end");
            Assert.True(begin >= 0 && end > begin);
            Assert.StartsWith("cancel:", h.Journal[begin + 1]);        // first request in the handler
            Assert.Contains(h.Journal.Skip(begin).Take(end - begin), j => j.StartsWith("print:E5|FILL|"));
            Assert.Empty(h.Orders);
        }

        [Fact]
        public void F2b_Print_throws_on_the_FILL_line_the_other_side_is_still_cancelled_in_the_same_callback()
        {
            var h = Day(sc => Up(sc, 572), x => { x.Journal = new System.Collections.Generic.List<string>(); x.PrintThrowsOn = "E5|FILL|"; });
            h.RunTo(U(573));
            int begin = h.Journal.IndexOf("event:opened:begin"), end = h.Journal.IndexOf("event:opened:end");
            Assert.Contains(h.Journal.Skip(begin).Take(end - begin), j => j.StartsWith("cancel:"));
            Assert.Empty(h.Orders);
            h.RunTo(U(1000));
            Assert.Empty(h.Own);                                       // and the exit still happens
            Assert.Single(h.OwnHistory);
        }

        [Fact]
        public void F2c_Print_throws_on_every_line_the_bot_still_trades_and_exits()
        {
            var h = Day(sc => Up(sc, 572), x => x.PrintThrowsOn = "E5|");
            h.RunTo(U(573));
            Assert.Single(h.Own);
            Assert.Empty(h.Orders);
            h.RunTo(U(1000));
            Assert.Empty(h.Own);
            Assert.Single(h.OwnHistory);
            Assert.Equal(2, h.StopOrdersPlaced);
        }

        [Fact]
        public void F2d_Cancel_of_the_already_filled_order_fails_the_other_side_is_cancelled_all_the_same()
        {
            var h = Day(sc => Up(sc, 572), x => { x.FilledOrderStaysListed = true; x.CancelOfFilledOrderFails = true; });
            h.RunTo(U(573));
            Assert.Single(h.Own);
            Assert.Empty(h.Orders);
            Assert.True(h.Count("WARN", "code=cancel_failed") >= 1);
            Assert.Equal(1, h.Count("FILL"));
        }

        [Fact]
        public void F2e_Placing_the_sell_stop_throws_the_buy_stop_does_not_stay_alone()
        {
            var h = Day(sc => Up(sc, 572), x => x.ThrowOnSellStops = 1);
            h.RunTo(U(571));
            Assert.Empty(h.Orders);
            Assert.Equal(1, h.Count("WARN", "code=order_rejected"));
            h.RunTo(U(575));
            Assert.Empty(h.Own);                                       // the 09:32 move found no lone buy stop
            h.RunTo(U(576));
            Assert.Equal(2, h.Orders.Count);                           // next bar: a normal pair
        }

        // ---- 3. the fill is measured against the plan its order belonged to
        [Fact]
        public void F3_Fill_event_arriving_after_the_next_bar_event_is_measured_against_its_own_plan()
        {
            // 10:00 pair 20004 / 19996 fills at 10:04. The 10:05 bar (last close 20030 after a jump) reaches the bot
            // first, with the position not yet in the list, so a new pair goes in; then the fill event arrives.
            var h = Day(sc => { sc.Set(D, 604, 20000, 20032, 19999, 20030); sc.Flat(D, 20030, 2, 605, 1020); }, x => { x.DelayFillEvents = true; x.Slippage = 0.4; });
            h.RunTo(U(605));
            Assert.Equal(0, h.Count("FILL"));
            h.RunTo(U(606));
            var plans = h.Lines("PLAN").ToList();
            Assert.Equal("10:05:00", F(plans.Last(), "time"));         // the 10:05 pair was planned before the fill was known
            Assert.NotEqual("20004.0", F(plans.Last(), "buy"));
            var fill = h.Lines("FILL").Single();
            Assert.Equal("10:04:20", F(fill, "time"));
            Assert.Equal("stop", F(fill, "kind"));
            Assert.Equal("20004.0", F(fill, "level"));
            Assert.Equal("20004.0", F(fill, "ref"));
            Assert.Equal("20004.4", F(fill, "fill"));
            Assert.Equal("0.400", F(fill, "gap_pts"));
            Assert.Single(h.Own);
            Assert.Empty(h.Orders);                                    // the new pair is cancelled
        }

        [Fact]
        public void F3b_A_position_no_plan_explains_is_logged_with_empty_level_and_ref()
        {
            var h = Day();
            h.RunTo(U(700));
            h.KillLogic();
            h.StartLogic(new E5Settings { AllowLateStart = true });    // a fresh instance has no plans
            h.MarketOrder(true, 0.1);                                  // e.g. an order sent by a second instance
            var fill = h.Lines("FILL").Single();
            Assert.Equal("", F(fill, "kind"));
            Assert.Equal("", F(fill, "level"));
            Assert.Equal("", F(fill, "ref"));
            Assert.Equal("", F(fill, "gap_pts"));
            Assert.Equal("", F(fill, "gap_bp"));
        }

        // ---- 4. both levels already through at the bar open
        [Theory]
        [InlineData(19995.5, 20005.0, false)]    // |buy - ask| = 1.0, |bid - sell| = 0.5: sell
        [InlineData(19995.0, 20004.5, true)]     // 0.5 against 1.0: buy
        [InlineData(19995.0, 20005.0, true)]     // tie: buy (<=), as run_idx_robust.sim
        public void F4_Both_levels_through_at_the_open_the_nearer_level_wins_as_in_the_backtest(double bid, double ask, bool buy)
        {
            var h = Day(sc => sc.Rows[Scenario.Utc(D, 570)] = new M1 { T = Scenario.Utc(D, 570), BO = bid, BH = bid, BL = bid, BC = bid, AO = ask, AH = ask, AL = ask, AC = ask });
            h.RunTo(U(571));
            Assert.Equal(1, h.MarketOrdersSent);
            Assert.Equal(0, h.StopOrdersPlaced);
            Assert.Equal(buy, h.Own.Single().Buy);
            var fill = h.Lines("FILL").Single();
            Assert.Equal("market", F(fill, "kind"));
            Assert.Equal(buy ? ask.ToString("F1") : bid.ToString("F1"), F(fill, "ref"));
        }

        [Fact]
        public void F4b_Only_the_buy_level_through_at_the_open_is_still_a_market_buy()
        {
            var h = Day(sc => sc.Rows[Scenario.Utc(D, 570)] = new M1 { T = Scenario.Utc(D, 570), BO = 19997, BH = 19997, BL = 19997, BC = 19997, AO = 20005, AH = 20005, AL = 20005, AC = 20005 });
            h.RunTo(U(571));
            Assert.True(h.Own.Single().Buy);
        }

        // ---- 5. repeated bar event
        [Fact]
        public void F5_A_repeated_bar_event_does_nothing()
        {
            var h = Day(sc => Up(sc, 700), x => { x.DuplicateBarEvents = true; x.Journal = new System.Collections.Generic.List<string>(); });
            h.RunTo(U(571));
            Assert.Equal(2, h.StopOrdersPlaced);
            Assert.Equal(1, h.Count("PLAN"));
            int second = h.Journal.LastIndexOf("event:bar");
            Assert.Equal(h.Journal.Count - 1, second);                 // nothing at all after the second event: no request, no line
            h.RunTo(U(1000));
            Assert.Equal(h.Count("PLAN"), h.Lines("PLAN").Distinct().Count());
            Assert.Single(h.OwnHistory);
        }

        // ---- 6. last completed bar is not the one just before
        [Fact]
        public void F6_Bars_missing_before_the_open_orders_are_placed_from_the_last_bar_with_a_warning()
        {
            var h = Day(sc => sc.Remove(D, 550, 570));                 // 09:10 ... 09:25 missing: the last bar opened at 09:05
            h.RunTo(U(571));
            Assert.Equal(2, h.Orders.Count);
            Assert.Equal(1, h.Count("WARN", "code=stale_bar"));
            Assert.Contains("09:05", h.Lines("WARN").Single());
            h.RunTo(U(1000));
            Assert.Equal(1, h.Count("WARN", "code=stale_bar"));        // only for that bar
            Assert.Equal(0, h.Count("SKIP"));
        }

        // ---- 7. conditions of one bar do not block the day
        [Fact]
        public void F7a_Zero_quote_at_one_bar_is_a_warning_and_the_next_bar_places_orders()
        {
            var h = Day(sc => Up(sc, 700), x => { x.ZeroQuoteFromUtc = U(570); x.ZeroQuoteToUtc = U(570, 30); });
            h.RunTo(U(571));
            Assert.Equal(0, h.StopOrdersPlaced);
            Assert.Equal(1, h.Count("WARN", "code=bad_quote"));
            h.RunTo(U(576));
            Assert.Equal(2, h.Orders.Count);
            h.RunTo(U(1000));
            Assert.Equal(0, h.Count("SKIP"));
            Assert.Single(h.OwnHistory);
        }

        [Fact]
        public void F7b_Market_reported_closed_at_one_bar_is_a_warning_and_the_next_bar_places_orders()
        {
            var h = Day(sc => Up(sc, 700), x => { x.ReportClosedFromUtc = U(570); x.ReportClosedToUtc = U(570, 30); });
            h.RunTo(U(571));
            Assert.Equal(0, h.StopOrdersPlaced);
            Assert.Equal(1, h.Count("WARN", "code=market_closed"));
            h.RunTo(U(1000));
            Assert.Equal(0, h.Count("SKIP"));
            Assert.Single(h.OwnHistory);
        }

        [Fact]
        public void F7c_Market_reported_closed_all_session_warns_at_most_once_in_30_minutes_and_never_trades()
        {
            var h = Day(sc => Up(sc, 700), x => { x.ReportClosedFromUtc = U(500); x.ReportClosedToUtc = U(1000); });
            h.RunTo(U(1000));
            Assert.Equal(0, h.StopOrdersPlaced);
            Assert.InRange(h.Count("WARN", "code=market_closed"), 12, 14);
        }

        [Fact]
        public void F7d_After_a_whole_day_SKIP_there_is_never_a_FILL_that_day()
        {
            // broker early close seen at 09:30 only; later bars would look normal again
            var h = Day(sc => Up(sc, 700));
            h.ClosedFromUtc = U(780);
            h.RunTo(U(571));
            h.ClosedFromUtc = null;
            h.RunTo(U(1000));
            Assert.Equal(1, h.Count("SKIP", "reason=half_day"));
            Assert.Equal(0, h.Count("FILL"));
            Assert.Equal(0, h.StopOrdersPlaced);
        }

        // ---- 8. late start after closing a stale position
        [Fact]
        public void F8_Restart_after_0930_that_closes_a_stale_position_is_still_a_late_start()
        {
            var d2 = D.AddDays(1);
            var sc = new Scenario();
            sc.Flat(D); sc.Flat(d2);
            sc.Set(d2, 700, 20000, 20010, 19999, 20008);
            var h = sc.Host();
            h.RunTo(U(600));
            h.MarketOrder(true, 0.1);                                  // yesterday's position, nobody watching
            h.RunTo(Scenario.Utc(d2, 600));
            h.StartLogic();                                            // 10:00 the next day
            Assert.Empty(h.Own);
            Assert.Equal("stale", F(h.Lines("EXIT").Single(), "reason"));
            Assert.Equal(1, h.Count("WARN", "code=late_start"));
            h.RunToEnd();
            Assert.Single(h.OwnHistory);                               // no entry on the restart day
            Assert.Equal(0, h.StopOrdersPlaced);
        }

        [Fact]
        public void F8b_Same_restart_with_late_start_allowed_trades_that_day()
        {
            var d2 = D.AddDays(1);
            var sc = new Scenario();
            sc.Flat(D); sc.Flat(d2);
            sc.Set(d2, 700, 20000, 20010, 19999, 20008);
            var h = sc.Host();
            h.RunTo(U(600));
            h.MarketOrder(true, 0.1);
            h.RunTo(Scenario.Utc(d2, 600));
            h.StartLogic(new E5Settings { AllowLateStart = true });
            h.RunToEnd();
            Assert.Equal(2, h.OwnHistory.Count);
        }
    }
}
