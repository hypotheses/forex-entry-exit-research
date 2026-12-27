using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using cAlgo.Robots;
using Xunit;

namespace Entry5.IndependentTests
{
    public class RuleTests
    {
        const string D = "2026-12-28";
        static FHost Day(string date = D, string start = "09:00:00", E5Settings s = null, bool startLogic = true) { return MoneyTests.Day(date, start, s, startLogic); }
        static string F(string line, string key) { foreach (var kv in line.Split('|')) if (kv.StartsWith(key + "=")) return kv.Substring(key.Length + 1); return null; }

        [Fact] public void S15_duplicate_bar_event_is_idempotent()
        {
            var h = Day(); h.Run(D + " 10:00:00"); h.Second(FHost.U(D + " 10:00:00")); h.BarEvent(FHost.U(D + " 10:00:00")); h.TimerEvent();
            Assert.Equal(2, h.OwnO.Count);
            Assert.Equal(1, h.N("PLAN", "time=10:00:00"));
        }

        [Fact] public void S17_missing_bars_before_the_open_are_not_used_silently()
        {
            var h = Day(); h.LastBarOpenFn = b => b == FHost.U(D + " 09:30:00") ? FHost.U(D + " 09:05:00") : b.AddMinutes(-5);
            h.Run(D + " 09:30:02");
            bool planned = h.N("PLAN", "time=09:30:00") == 1;
            Assert.True(!planned || h.N("WARN") + h.N("SKIP") >= 1, "09:30 orders were placed from a bar that opened at 09:05, with no WARN or SKIP");
        }

        [Fact] public void S18_bar_event_late_or_clock_slightly_behind()
        {
            var h = Day(); h.Run(D + " 09:30:00"); h.Now = FHost.U(D + " 09:30:42"); h.BarEvent(FHost.U(D + " 09:30:00"));
            Assert.Equal(2, h.OwnO.Count); foreach (var o in h.OwnO) Assert.True(o.Expiry.Value <= FHost.U(D + " 09:35:00") && o.Expiry.Value >= FHost.U(D + " 09:34:00"));
            var g = Day(); g.Run(D + " 09:30:00"); g.ClockSkew = t => t.AddMilliseconds(-300); g.Now = FHost.U(D + " 09:30:00"); g.BarEvent(FHost.U(D + " 09:30:00"));
            Assert.Equal(2, g.OwnO.Count); Assert.Equal(1, g.N("PLAN"));
        }

        [Fact] public void S19_1555_bar_event_with_clock_reading_155459()
        {
            var h = Day(); h.Run(D + " 15:55:00"); h.ClockSkew = t => t.AddMilliseconds(-200); h.Now = FHost.U(D + " 15:55:00"); h.Expire(); h.BarEvent(h.Now); h.TimerEvent();
            Assert.Empty(h.OwnO); Assert.Equal(0, h.N("PLAN", "time=15:55")); Assert.Equal(0, h.N("PLAN", "time=15:54:59"));
        }

        [Fact] public void S22_started_mid_session()
        {
            var h = Day(D, "11:17:00"); h.BidV = 27843.8; h.AskV = 27845.0; h.TimerEvent();
            Assert.Equal(0, h.CallsN("market")); Assert.Equal(1, h.N("WARN", "late_start"));
            h.BidV = 27800; h.AskV = 27801.2; h.Run(D + " 16:01:00");
            Assert.Equal(0, h.CallsN("place") + h.CallsN("market"));          // by design: no entry that day
            var g = Day(D, "11:17:00", new E5Settings { AllowLateStart = true }); g.Run(D + " 11:19:59"); Assert.Equal(0, g.CallsN("place") + g.CallsN("market"));
            g.Run(D + " 11:20:02"); Assert.Equal(2, g.OwnO.Count); Assert.Equal(1, g.N("WARN", "late_start")); MoneyTests.Invariants(g);
        }

        [Theory] [InlineData("Minute")] [InlineData("Minute15")] [InlineData("Hour")]
        public void S26_wrong_timeframe(string tf)
        {
            var h = Day(D, "09:00:00", null, false); h.Five = false; h.Tf = tf; h.Start(); h.Quote(D + " 10:00:30", 27838.9, 27840.1); h.Run(D + " 16:01:00");
            Assert.Equal(0, h.CallsN("place") + h.CallsN("market")); Assert.True(h.N("WARN", "wrong_timeframe") >= 1);
        }

        [Theory]
        [InlineData("2026-11-26")] [InlineData("2026-12-25")] [InlineData("2027-01-01")] [InlineData("2027-01-18")] [InlineData("2027-02-15")] [InlineData("2027-03-26")]
        [InlineData("2027-05-31")] [InlineData("2027-06-18")] [InlineData("2027-07-05")] [InlineData("2027-09-06")] [InlineData("2027-11-25")] [InlineData("2027-12-24")]
        [InlineData("2026-11-27")] [InlineData("2026-12-24")] [InlineData("2027-11-26")]
        public void S27_S28_holidays_and_half_days_are_not_traded_even_if_the_broker_says_nothing(string d)
        {
            var h = Day(d); h.Quote(d + " 09:44:00", 27838.9, 27840.1); h.Run(d + " 16:01:00");
            Assert.Equal(0, h.CallsN("place") + h.CallsN("market")); Assert.Empty(h.OwnP); Assert.Equal(1, h.N("SKIP")); Assert.True(h.N("SKIP", "holiday") + h.N("SKIP", "half_day") == 1);
        }

        [Theory] [InlineData("2027-11-24")] [InlineData("2026-12-28")] [InlineData("2026-12-31")] [InlineData("2027-12-23")] [InlineData("2027-12-31")] [InlineData("2026-10-12")] [InlineData("2026-11-11")]
        public void S28_control_full_days_trade(string d)
        {
            var h = Day(d); h.Run(d + " 09:30:02"); Assert.Equal(2, h.OwnO.Count); Assert.Equal(0, h.N("SKIP"));
        }

        [Fact] public void S27_broker_reports_early_close_on_a_day_the_calendar_thinks_is_normal()
        {
            var h = Day(); var close = FHost.U(D + " 13:00:00"); h.OpenAt = t => t < close; h.Ttc = t => t < close ? close - t : TimeSpan.Zero; h.Run(D + " 13:01:00");
            Assert.Equal(0, h.CallsN("place") + h.CallsN("market")); Assert.Equal(1, h.N("SKIP", "half_day"));
        }

        [Theory]
        [InlineData("2026-03-06", 14, 21)] [InlineData("2026-03-09", 13, 20)] [InlineData("2026-03-27", 13, 20)] [InlineData("2026-03-30", 13, 20)]
        [InlineData("2026-10-30", 13, 20)] [InlineData("2026-11-02", 14, 21)] [InlineData("2027-03-12", 14, 21)] [InlineData("2027-03-15", 13, 20)]
        public void S32_S33_dst_weeks(string d, int openUtcHour, int closeUtcHour)
        {
            var h = Day(d, "08:00:00"); var dd = DateTime.ParseExact(d, "yyyy-MM-dd", CultureInfo.InvariantCulture);
            var openUtc = new DateTime(dd.Year, dd.Month, dd.Day, openUtcHour, 30, 0, DateTimeKind.Utc); var closeUtc = new DateTime(dd.Year, dd.Month, dd.Day, closeUtcHour, 0, 0, DateTimeKind.Utc);
            Assert.Equal(openUtc, FHost.U(d + " 09:30:00"));
            h.Quote(d + " 11:00:00", 27838.9, 27840.1); h.Quote(d + " 11:01:00", 27800, 27801.2);
            h.Run(d + " 16:00:10");
            var first = h.Calls.First(c => c.Contains(" place_")); Assert.Equal(openUtc, DateTime.Parse(first.Split(' ')[0], null, DateTimeStyles.RoundtripKind));
            Assert.Contains("date=" + d + "|time=09:30:00", h.Lines("PLAN").First());
            var closeCall = h.Calls.Single(c => c.Contains(" close ")); var ct = DateTime.Parse(closeCall.Split(' ')[0], null, DateTimeStyles.RoundtripKind);
            Assert.True(ct >= closeUtc.AddMinutes(-1) && ct <= closeUtc.AddSeconds(1)); Assert.Empty(h.OwnP); MoneyTests.Invariants(h);
        }

        [Fact] public void S33c_running_continuously_across_fall_back()
        {
            var h = Day("2026-10-30", "08:00:00"); h.OpenAt = t => { var n = FHost.Ny(t); return n.DayOfWeek != DayOfWeek.Saturday && !(n.DayOfWeek == DayOfWeek.Sunday && n.Hour < 18) && !(n.DayOfWeek == DayOfWeek.Friday && n.Hour >= 17); };
            h.Run("2026-11-02 09:29:59"); int n0 = h.CallsN("place");
            Assert.Equal(0, h.Calls.Count(c => c.StartsWith("2026-11-02T13:")));
            h.Run("2026-11-02 09:30:02"); Assert.Equal(n0 + 2, h.CallsN("place")); Assert.Contains(h.Calls, c => c.StartsWith("2026-11-02T14:30:00") && c.Contains("place_"));
        }

        [Fact] public void S35_first_orders_at_0930_from_the_completed_bar()
        {
            var h = Day(); h.BarFn = t => t == FHost.U(D + " 09:25:00") ? (27800.0, 40.0) : (27500.0, 99.0);
            h.Run(D + " 09:29:59"); Assert.Equal(0, h.Calls.Count);
            h.Run(D + " 09:30:01"); Assert.Equal(2, h.OwnO.Count); Assert.Contains(h.OwnO, o => o.Buy && o.Price == 27840.0); Assert.Contains(h.OwnO, o => !o.Buy && o.Price == 27760.0);
        }

        [Fact] public void S36_last_placement_1550_nothing_at_1555()
        {
            var h = Day(); h.Run(D + " 15:50:02"); Assert.Equal(2, h.OwnO.Count); foreach (var o in h.OwnO) Assert.True(o.Expiry.Value <= FHost.U(D + " 15:55:00") && o.Expiry.Value >= FHost.U(D + " 15:54:00"));
            h.Run(D + " 15:55:02"); Assert.Empty(h.OwnO); h.Quote(D + " 15:56:30", 27843.8, 27845.0); h.Run(D + " 16:00:10");
            Assert.Empty(h.OwnP); Assert.Equal(0, h.Entries(D)); Assert.Equal(0, h.N("PLAN", "time=15:55")); Assert.Equal(77, h.N("PLAN")); MoneyTests.Invariants(h);
            var g = Day(); g.Quote(D + " 15:50:00", 27843.8, 27845.0); g.Run(D + " 15:50:02"); Assert.Single(g.OwnP);     // gap entry at 15:50 still allowed
        }

        [Fact] public void S39_close_time_and_timer_jitter()
        {
            var h = Day(); h.Quote(D + " 09:41:05", 27838.9, 27840.1); h.Run(D + " 15:59:00"); Assert.Single(h.OwnP); Assert.Equal(0, h.CallsN("close"));
            h.Run(D + " 16:00:01"); Assert.Empty(h.OwnP);
            var g = Day(); g.Quote(D + " 09:41:05", 27838.9, 27840.1); g.Run(D + " 15:58:59"); g.TimerOn = false; g.Run(D + " 16:00:00"); Assert.Single(g.OwnP);
            g.ClockSkew = t => t.AddMilliseconds(100); g.Now = FHost.U(D + " 16:00:00"); g.TimerEvent(); Assert.Empty(g.OwnP);
            var k = Day(); k.Quote(D + " 09:41:05", 27838.9, 27840.1); k.TimerOn = false; k.Run(D + " 16:00:01"); Assert.Empty(k.OwnP);   // no timer at all: the 16:00 bar event closes
        }

        [Fact] public void S50_atr_not_usable()
        {
            // Re-derived from the backtest: NaN / non-positive ATR gives no level for that bar only (no trigger possible);
            // the first bar with a usable ATR trades again. No orders while unusable; a WARN (rate-limited), not a day SKIP.
            foreach (var bad in new[] { double.NaN, 0.0, -5.0, double.PositiveInfinity })
            {
                var h = Day(); var ok = FHost.U(D + " 09:40:00"); h.BarFn = t => t < ok ? (27800.0, bad) : (27800.0, 40.0); h.Run(D + " 09:44:59");
                Assert.Equal(0, h.CallsN("place") + h.CallsN("market")); Assert.Equal(0, h.N("PLAN")); Assert.True(h.N("WARN", "no_atr") >= 1 && h.N("WARN", "no_atr") <= 3); Assert.Equal(0, h.N("SKIP"));
                h.Run(D + " 09:45:02"); Assert.Equal(2, h.OwnO.Count); Assert.Contains("time=09:45:00", h.Lines("PLAN").Single());
                h.Run(D + " 16:01:00");
                foreach (var l in h.Lines("PLAN")) { Assert.True(double.Parse(F(l, "atr"), CultureInfo.InvariantCulture) > 0); Assert.True(double.Parse(F(l, "buy"), CultureInfo.InvariantCulture) > double.Parse(F(l, "sell"), CultureInfo.InvariantCulture)); }
            }
        }

        [Fact] public void S50c_tiny_atr_is_an_immediate_market_entry_as_in_the_backtest()
        {
            // DESIGNED BEHAVIOUR (was left red on purpose in the first round): ATR 0.04 gives buy 27800.1 / sell 27799.9.
            // The ask (27801.2) is already above the buy level, so the backtest fills a long at the open of the first
            // minute (ah >= buy, price max(buy, ask open)); the bid (27800.0) is not below the sell level. The bot does the same.
            var h = Day(); h.BarFn = t => (27800.0, 0.04); h.Run(D + " 09:30:02");
            Assert.Equal(1, h.CallsN("market_buy")); Assert.Equal(0, h.CallsN("market_sell")); Assert.Equal(0, h.CallsN("place")); Assert.Single(h.OwnP);
            Assert.Contains("kind=market", h.Lines("FILL").Single()); Assert.Contains("level=27800.1", h.Lines("FILL").Single());
        }

        [Fact] public void S51_S52_gap_through_a_level_at_bar_open()
        {
            var h = Day(); h.SlipIn = 0.3; h.Quote(D + " 10:00:00", 27846.0, 27847.2); h.Run(D + " 10:00:02");
            Assert.Single(h.OwnP); Assert.Empty(h.OwnO); Assert.Equal(1, h.CallsN("market_buy")); Assert.Equal(0, h.CallsAfter(D + " 10:00:00", "place"));
            var f = h.Lines("FILL").Single(); Assert.Equal("BUY", F(f, "side")); Assert.Equal("market", F(f, "kind")); Assert.Equal("27840.0", F(f, "level")); Assert.Equal("27847.2", F(f, "ref")); Assert.Equal("27847.5", F(f, "fill"));
            Assert.Equal(0.30, double.Parse(F(f, "gap_pts"), CultureInfo.InvariantCulture), 6); Assert.Equal("0.11", F(f, "gap_bp"));
            var g = Day(); g.SlipIn = 0.4; g.Quote(D + " 10:00:00", 27752.0, 27753.2); g.Run(D + " 10:00:02");
            var f2 = g.Lines("FILL").Single(); Assert.Equal("SELL", F(f2, "side")); Assert.Equal("market", F(f2, "kind")); Assert.Equal("27752.0", F(f2, "ref")); Assert.Equal("27751.6", F(f2, "fill"));
            Assert.Equal(0.40, double.Parse(F(f2, "gap_pts"), CultureInfo.InvariantCulture), 6); Assert.Equal(1, g.CallsN("market_sell"));
        }

        [Fact] public void S53_both_levels_through_at_bar_open_side_as_in_backtest()
        {
            var h = Day(); h.BarFn = t => (27800.0, 2.0); h.Quote(D + " 09:30:00", 27797.5, 27803.0); h.Run(D + " 09:30:02");
            Assert.True(h.CallsN("market") <= 1); Assert.True(h.OwnP.Count <= 1);
            // backtest: |buy - ask open| = 1.0 > |bid open - sell| = 0.5 -> short
            Assert.True(h.CallsN("market") == 0 || h.CallsN("market_sell") == 1, "both levels through at the bar open: backtest takes the nearer side (sell); bot sent " + h.Calls.Last());
        }

        [Fact] public void S58_levels_on_tick_and_plan_equals_orders()
        {
            var h = Day(); h.BarFn = t => (27800.03, 40.07); h.Run(D + " 09:30:02"); Assert.Equal(2, h.OwnO.Count);
            var pl = h.Lines("PLAN").Single(); double buy = h.OwnO.Single(o => o.Buy).Price, sell = h.OwnO.Single(o => !o.Buy).Price;
            Assert.Equal(buy.ToString("F1", CultureInfo.InvariantCulture), F(pl, "buy")); Assert.Equal(sell.ToString("F1", CultureInfo.InvariantCulture), F(pl, "sell"));
            Assert.Equal(27840.1, buy, 6); Assert.True(Math.Abs(sell - 27759.96) <= 0.1 + 1e-9);
            Assert.True(sell <= 27759.96 + 1e-9, "sell level not rounded away from the market");
        }

        [Fact] public void S72_level_exactly_touched_at_bar_open()
        {
            var h = Day(); h.Quote(D + " 10:00:00", 27838.9, 27840.0); h.Run(D + " 10:00:02"); Assert.Equal(1, h.CallsN("market_buy")); Assert.Contains("kind=market", h.Lines("FILL").Single()); Assert.Contains("ref=27840.0", h.Lines("FILL").Single());
            var g = Day(); g.Quote(D + " 10:00:00", 27760.0, 27761.2); g.Run(D + " 10:00:02"); Assert.Equal(1, g.CallsN("market_sell"));
            var k = Day(); k.Quote(D + " 10:00:00", 27838.7, 27839.9); k.Run(D + " 10:00:02"); Assert.Equal(0, k.CallsN("market")); Assert.Equal(2, k.OwnO.Count);
        }

        [Fact] public void S73_bad_parameters()
        {
            foreach (var s in new[] { new E5Settings { OpenMinute = 960, CloseMinute = 570 }, new E5Settings { AtrLength = 1 }, new E5Settings { AtrMultiple = 0 }, new E5Settings { Quantity = -1 } })
            { var h = Day(D, "09:00:00", s); h.Quote(D + " 10:00:30", 27838.9, 27840.1); h.Run(D + " 16:01:00"); Assert.Equal(0, h.CallsN("place") + h.CallsN("market")); Assert.True(h.N("WARN") >= 1); }
        }

        [Fact] public void Live_account_is_refused_unless_allowed()
        {
            var h = Day(D, "09:00:00", null, false); h.Live = true; h.Start(); h.Run(D + " 10:00:00"); Assert.Equal(0, h.CallsN("place") + h.CallsN("market")); Assert.Contains("account=live", h.Lines("START").Single());
        }
    }
}
