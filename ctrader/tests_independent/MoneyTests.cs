using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using cAlgo.Robots;
using Xunit;

namespace Entry5.IndependentTests
{
    public class MoneyTests
    {
        const string D = "2026-12-28";
        internal static FHost Day(string date = D, string start = "09:00:00", E5Settings s = null, bool startLogic = true)
        { var h = new FHost(date + " " + start); if (startLogic) h.Start(s); return h; }
        internal static void Invariants(FHost h)
        {
            foreach (var c in h.Calls.Where(c => c.Contains(" place_")))
            {
                var parts = c.Split(' ');
                var sent = DateTime.Parse(parts[0], CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind);
                var exp = DateTime.Parse(parts[4], CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind);
                var barEnd = new DateTime(sent.Ticks - sent.Ticks % TimeSpan.FromMinutes(5).Ticks, DateTimeKind.Utc).AddMinutes(5);
                Assert.True(exp <= barEnd && exp > sent, "G3 expiry " + c);
                var ny = FHost.Ny(sent); int sec = (int)ny.TimeOfDay.TotalSeconds;
                Assert.True(ny.DayOfWeek != DayOfWeek.Saturday && ny.DayOfWeek != DayOfWeek.Sunday && sec >= 570 * 60 - 1 && sec < 955 * 60, "G7 " + c);
                Assert.True(FHost.Ny(exp).TimeOfDay <= new TimeSpan(15, 55, 0), "G3 last expiry " + c);
            }
            foreach (var c in h.Calls.Where(c => c.Contains(" market_")))
            { var ny = FHost.Ny(DateTime.Parse(c.Split(' ')[0], CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind)); int sec = (int)ny.TimeOfDay.TotalSeconds; Assert.True(sec >= 570 * 60 - 1 && sec < 955 * 60, "G7 " + c); }
        }
        static void FillBuy(FHost h, string at) { h.Quote(D + " " + at, 27838.9, 27840.1); }   // touches the 27840.0 buy stop
        static string T(int secOfDay) { return TimeSpan.FromSeconds(secOfDay).ToString(@"hh\:mm\:ss"); }

        [Fact] public void S01_kill_with_orders_resting_they_expire_server_side()
        {
            var h = Day(); h.Run(D + " 09:31:10");
            Assert.Equal(2, h.OwnO.Count);
            foreach (var o in h.OwnO) { Assert.True(o.Expiry.HasValue); Assert.True(o.Expiry.Value <= FHost.U(D + " 09:35:00") && o.Expiry.Value > FHost.U(D + " 09:34:00")); }
            Assert.Contains(h.OwnO, o => o.Buy && o.Price == 27840.0); Assert.Contains(h.OwnO, o => !o.Buy && o.Price == 27760.0);
            h.Kill(); h.Quote(D + " 09:36:00", 27843.8, 27845.0); h.Run(D + " 09:36:02");
            Assert.Empty(h.OwnP); Assert.Empty(h.OwnO);
            var h2 = Day(); h2.Run(D + " 15:50:02"); Assert.Equal(2, h2.OwnO.Count);
            foreach (var o in h2.OwnO) Assert.True(o.Expiry.Value <= FHost.U(D + " 15:55:00"));
            h2.Kill(); h2.Quote(D + " 15:56:10", 27843.8, 27845.0); h2.Run(D + " 15:57:00"); Assert.Empty(h2.OwnP); Assert.Empty(h2.OwnO);
            Invariants(h); Invariants(h2);
        }

        [Fact] public void S02_fill_while_dead_then_restart_adopts_and_closes_at_session_end()
        {
            var h = Day(); h.Run(D + " 09:31:00"); h.Kill();
            FillBuy(h, "09:33:20"); h.Run(D + " 10:02:30");
            Assert.Single(h.OwnP); Assert.Empty(h.OwnO);
            int before = h.Calls.Count; h.Start(); 
            Assert.Contains("recovered=position", h.Lines("START").Last());
            h.Quote(D + " 13:00:00", 27700, 27701.2); h.Quote(D + " 13:10:00", 27900, 27901.2);
            h.Run(D + " 15:59:00"); Assert.Single(h.OwnP);
            h.Run(D + " 16:00:10"); Assert.Empty(h.OwnP);
            Assert.Equal(0, h.Calls.Skip(before).Count(c => c.Contains(" place_") || c.Contains(" market_")));
            Assert.Equal(1, h.N("EXIT")); Assert.Contains("reason=session", h.Lines("EXIT").Single()); Assert.Contains("side=BUY", h.Lines("EXIT").Single());
            Assert.Equal(1, h.Entries(D)); Invariants(h);
        }

        [Fact] public void S03_restart_with_position_and_orphan_opposite_order()
        {
            var h = Day(); h.ExpiryEnforced = false;      // the orphan is still resting when the bot comes back
            h.Run(D + " 09:31:00"); h.Kill(); FillBuy(h, "09:33:20"); h.Run(D + " 09:34:00");
            Assert.Single(h.OwnP); Assert.Single(h.OwnO);
            h.Start();
            Assert.Empty(h.OwnO); Assert.True(h.N("WARN", "orphan_order_cancelled") >= 1);
            h.Quote(D + " 09:34:30", 27755, 27756.2); h.Run(D + " 09:34:32");
            Assert.Single(h.OwnP); Assert.True(h.OwnP[0].Buy); Assert.Equal(1, h.Entries(D));
        }

        [Fact] public void S04_restart_with_position_open_no_early_close_no_reentry()
        {
            var h = Day(); FillBuy(h, "09:41:05"); h.Run(D + " 11:16:00"); Assert.Single(h.OwnP); h.Kill();
            h.Run(D + " 11:17:00"); int before = h.Calls.Count; h.Start();
            Assert.Contains("recovered=position", h.Lines("START").Last());
            h.Quote(D + " 12:00:00", 27700, 27701.2); h.Quote(D + " 12:30:00", 27900, 27901.2); h.Quote(D + " 14:00:00", 27800, 27801.2);
            h.Run(D + " 15:59:00"); Assert.Single(h.OwnP); Assert.Equal(0, h.Calls.Skip(before).Count(c => c.Contains(" close ")));
            h.Run(D + " 16:00:10"); Assert.Empty(h.OwnP);
            Assert.Equal(0, h.Calls.Skip(before).Count(c => c.Contains(" place_") || c.Contains(" market_")));
            Assert.Equal(1, h.N("EXIT", "reason=session")); Assert.Equal(1, h.Entries(D)); Invariants(h);
        }

        [Fact] public void S05_restart_after_1600_with_todays_position()
        {
            var h = Day(); FillBuy(h, "09:41:05"); h.Run(D + " 15:40:00"); h.Kill(); h.Run(D + " 16:20:00");
            Assert.Single(h.OwnP); h.Start(); h.Run(D + " 16:20:05");
            Assert.Empty(h.OwnP); Assert.Equal(1, h.N("EXIT")); Assert.Equal(1, h.Entries(D)); Invariants(h);
        }

        [Theory] [InlineData("08:10:00")] [InlineData("10:30:00")]
        public void S06_restart_next_day_with_yesterdays_position(string restart)
        {
            var h = Day(); FillBuy(h, "09:41:05"); h.Run(D + " 15:40:00"); h.Kill();
            h.Quote(D + " 16:30:00", 27800, 27801.2);
            h.Run("2026-12-29 " + restart); Assert.Single(h.OwnP); h.Start(); h.Run("2026-12-29 " + restart.Substring(0, 6) + "05");
            Assert.Empty(h.OwnP); Assert.Equal(1, h.N("EXIT", "reason=stale")); Assert.Contains("date=2026-12-29", h.Lines("EXIT").Single());
            h.Quote("2026-12-29 11:47:00", 27838.9, 27840.1);
            h.Run("2026-12-29 16:00:10");
            Assert.True(h.Entries("2026-12-29") <= 1); Assert.Empty(h.OwnP); Assert.Empty(h.OwnO);
            if (restart == "08:10:00") { Assert.Equal(1, h.Entries("2026-12-29")); Assert.Contains(h.Lines("PLAN"), l => l.Contains("date=2026-12-29|time=09:30:00")); }
            Invariants(h);
        }

        [Fact] public void S07_restart_after_todays_trade_closed()
        {
            var h = Day(); FillBuy(h, "09:41:05"); h.Run(D + " 12:00:00"); h.Stop(); h.Run(D + " 12:00:05");
            Assert.Empty(h.OwnP); Assert.Equal(1, h.N("EXIT", "reason=stop_requested"));
            h.Run(D + " 12:30:00"); int before = h.Calls.Count; h.Start();
            Assert.Contains("recovered=traded", h.Lines("START").Last());
            h.Quote(D + " 12:40:00", 27800, 27801.2); h.Quote(D + " 12:42:00", 27838.9, 27840.1); h.Quote(D + " 13:42:00", 27700, 27701.2);
            h.Run(D + " 16:01:00");
            Assert.Equal(0, h.Calls.Skip(before).Count(c => c.Contains(" place_") || c.Contains(" market_")));
            Assert.Equal(1, h.Entries(D)); Assert.True(h.N("SKIP", "already_traded") >= 1); Assert.True(h.N("SKIP", "already_traded") <= 3);
        }

        [Fact] public void S08_summer_trade_closed_restart_in_the_evening_next_day_trades()
        {
            var d1 = "2026-07-07"; var d2 = "2026-07-08";
            var h = Day(d1); h.Quote(d1 + " 15:52:00", 27838.9, 27840.1); h.Quote(d1 + " 15:53:00", 27800, 27801.2);
            h.Run(d1 + " 16:00:10"); Assert.Empty(h.OwnP); Assert.Equal(1, h.Entries(d1)); h.Kill();
            h.Run(d1 + " 20:05:00"); int before = h.Calls.Count; h.Start();
            h.Quote(d2 + " 10:02:00", 27838.9, 27840.1);
            Assert.Equal(0, h.Calls.Skip(before).Count(c => c.Contains(" place_") || c.Contains(" market_")));
            h.Run(d2 + " 16:00:10");
            Assert.Contains(h.Lines("PLAN"), l => l.Contains("date=" + d2 + "|time=09:30:00"));
            Assert.Equal(1, h.Entries(d2)); Assert.Empty(h.OwnP); Invariants(h);
            // 8b: restart on Wednesday 09:00 must not skip as already traded
            var g = Day(d1); g.Quote(d1 + " 10:52:00", 27838.9, 27840.1); g.Quote(d1 + " 10:53:00", 27800, 27801.2); g.Run(d1 + " 16:00:10"); g.Kill();
            g.Run(d2 + " 09:00:00"); g.Start(); g.Run(d2 + " 09:31:00");
            Assert.Equal(2, g.OwnO.Count); Assert.Equal(0, g.Lines("SKIP").Count(l => l.Contains("date=" + d2)));
        }

        [Fact] public void S09_user_stop_with_position_open()
        {
            var h = Day(); FillBuy(h, "09:41:05"); h.Run(D + " 13:05:00"); h.Stop(); h.Run(D + " 13:05:05");
            Assert.Empty(h.OwnP); Assert.Equal(1, h.N("EXIT", "reason=stop_requested"));
            // closing on stop switched off: must warn
            var g = Day(D, "09:00:00", new E5Settings { ClosePositionOnStop = false }); g.Quote(D + " 09:41:05", 27838.9, 27840.1); g.Run(D + " 13:05:00"); g.Stop();
            Assert.Single(g.OwnP); Assert.True(g.N("WARN", "position_left_open") >= 1); Assert.Empty(g.OwnO);
        }

        [Fact] public void S10_user_stop_with_orders_resting()
        {
            var h = Day(); h.Run(D + " 10:16:30"); Assert.Equal(2, h.OwnO.Count); h.Stop(); Assert.Empty(h.OwnO);
            var g = Day(); g.Run(D + " 10:16:30"); int fails = 1; g.CancelHook = o => fails-- > 0 ? "Timeout" : null; g.Stop();
            Assert.True(g.OwnO.Count <= 1); Assert.True(g.N("WARN", "cancel_failed") >= 1);
            foreach (var o in g.OwnO) Assert.True(o.Expiry.Value <= FHost.U(D + " 10:20:00"));
        }

        [Fact] public void S11_fill_arrives_during_stop()
        {
            var h = Day(); h.Run(D + " 10:16:30");
            h.CancelHook = o => { if (!o.Buy) return null; h.Orders.Remove(o); h.Open(true, o.Vol, 27840.2, FHost.Own); return "already filled"; };
            h.Stop();
            Assert.Empty(h.OwnO);
            Assert.True(h.OwnP.Count == 0 || h.N("WARN", "position_left_open") >= 1, "position left open silently after stop");
            Assert.Empty(h.OwnP);
        }

        [Theory] [InlineData(false)] [InlineData(true)]
        public void S12_frozen_across_1600(bool firstEventIsBar)
        {
            var h = Day(); FillBuy(h, "09:41:05"); h.Run(D + " 15:57:00"); h.Frozen = true;
            if (!firstEventIsBar) { h.Run(D + " 16:07:30"); h.Frozen = false; int c = h.Calls.Count; h.Run(D + " 16:07:31"); Assert.Empty(h.OwnP); Assert.Contains(h.Calls.Skip(c), x => x.Contains(" close ")); }
            else { h.Run(D + " 16:10:00"); h.Frozen = false; h.TimerOn = false; h.Run(D + " 16:10:01"); Assert.Empty(h.OwnP); }
            Assert.Equal(1, h.N("EXIT"));
        }

        [Fact] public void S13_frozen_with_orders_resting_across_1555()
        {
            var h = Day(); h.Run(D + " 15:51:00"); Assert.Equal(2, h.OwnO.Count); h.Frozen = true;
            h.Quote(D + " 15:56:10", 27843.8, 27845.0); h.Run(D + " 16:07:00"); h.Frozen = false; h.Run(D + " 16:08:00");
            Assert.Empty(h.OwnP); Assert.Empty(h.OwnO); Assert.Equal(0, h.Entries(D)); Invariants(h);
        }

        [Fact] public void S14_frozen_across_bar_boundary_midsession()
        {
            var h = Day(); h.Run(D + " 11:01:00"); h.Frozen = true; h.BarsEnabled = false; h.Run(D + " 11:05:00"); Assert.Empty(h.OwnO);
            h.Run(D + " 11:13:20"); Assert.Empty(h.OwnO); h.Frozen = false;
            h.BarOpen = FHost.U(D + " 11:10:00"); h.Now = FHost.U(D + " 11:13:20"); h.BarEvent(FHost.U(D + " 11:10:00"));
            foreach (var o in h.OwnO) { Assert.True(o.Expiry.Value <= FHost.U(D + " 11:15:00")); Assert.True(o.Expiry.Value > h.Now); }
            Invariants(h);
        }

        [Fact] public void S16_duplicate_bar_event_after_fill()
        {
            foreach (bool fillFirst in new[] { true, false })
            {
                var h = Day(); h.Run(D + " 10:00:00"); h.Second(FHost.U(D + " 10:00:00")); Assert.Equal(2, h.OwnO.Count);
                h.BidV = 27838.9; h.AskV = 27840.1;
                if (fillFirst) { h.Match(); h.BarEvent(FHost.U(D + " 10:00:00")); }
                else { h.FillEvents = true; h.Frozen = true; h.Match(); h.Frozen = false; h.BarEvent(FHost.U(D + " 10:00:00")); }
                h.TimerEvent();
                Assert.Single(h.OwnP); Assert.Empty(h.OwnO); Assert.Equal(1, h.Entries(D));
            }
        }

        [Fact] public void S20_started_on_weekend()
        {
            var h = new FHost("2026-12-26 11:00:00"); h.OpenAt = t => false; h.LastOpen = FHost.U("2026-12-24 16:55:00"); h.BarOpen = FHost.U("2026-12-24 16:55:00"); h.Start();
            h.Run("2026-12-26 11:01:00");
            Assert.Equal(0, h.Calls.Count); Assert.Equal(0, h.N("WARN", "wrong_timeframe")); Assert.Equal(1, h.N("START"));
        }

        [Fact] public void S21_started_in_daily_break_then_next_day_normal()
        {
            var h = new FHost(D + " 17:20:00"); h.OpenAt = t => { var n = FHost.Ny(t); return !(n.Hour == 17); }; h.Start();
            h.Run("2026-12-29 09:29:59"); Assert.Equal(0, h.Calls.Count);
            h.Run("2026-12-29 09:30:02"); Assert.Equal(2, h.OwnO.Count); Assert.Contains(h.Lines("PLAN"), l => l.Contains("date=2026-12-29|time=09:30:00"));
        }

        [Fact] public void S23_manual_position_and_order_untouched_and_bot_still_trades()
        {
            var h = Day(D, "09:00:00", null, false);
            var mp = h.Open(true, 1.0, 27700, ""); var mo = h.AddOrder(false, 1.0, 27500, null, "");
            var op = h.Open(false, 0.5, 27700, "Entry7"); var oo = h.AddOrder(true, 0.5, 28500, null, "Entry7");
            var xp = h.Open(true, 0.5, 6000, "Entry5", "US500"); var xo = h.AddOrder(true, 0.5, 6500, null, "Entry5", "US500");
            h.Start(); Assert.Contains("recovered=none", h.Lines("START").Last());
            FillBuy(h, "11:42:00"); h.Run(D + " 16:01:00");
            foreach (var p in new[] { mp, op, xp }) Assert.Contains(p, h.Positions);
            foreach (var o in new[] { mo, oo, xo }) Assert.Contains(o, h.Orders);
            Assert.Equal(1.0, mp.Vol); Assert.Empty(h.OwnP); Assert.Equal(1, h.Entries(D)); Assert.Equal(1, h.N("EXIT", "reason=session"));
        }

        [Theory] [InlineData(false)] [InlineData(true)]
        public void S25_two_instances_same_symbol(bool reverse)
        {
            var h = Day(D, "09:00:00", null, false); h.Start(); h.Start(); if (reverse) h.Logics.Reverse();
            h.Run(D + " 09:30:02"); Assert.True(h.OwnO.Count <= 4);
            FillBuy(h, "09:41:00"); h.Quote(D + " 09:50:00", 27755, 27756.2); h.Run(D + " 09:50:05");
            Assert.Single(h.OwnP); Assert.Empty(h.OwnO); Assert.Equal(0.1, h.OwnP[0].Vol, 6);
            h.Run(D + " 16:00:10"); Assert.Empty(h.OwnP); Assert.Empty(h.OwnO); Assert.Equal(1, h.Entries(D)); Invariants(h);
        }

        [Fact] public void S29_half_day_with_position_is_closed_before_1300()
        {
            foreach (bool brokerKnows in new[] { true, false })
            {
                var d = "2026-11-27"; var h = Day(d, "10:00:00", null, false);
                var close = FHost.U(d + " 13:00:00"); h.OpenAt = t => t < close || t >= FHost.U("2026-11-29 18:00:00");
                if (brokerKnows) h.Ttc = t => t < close ? close - t : TimeSpan.Zero;
                h.Open(true, 0.1, 27800, FHost.Own); h.Start(); h.Run(d + " 12:59:59.0".Substring(0, 9));
                h.Run(d + " 13:00:00");
                Assert.Empty(h.OwnP); Assert.Equal(1, h.N("EXIT", "reason=early_close"));
            }
        }

        [Fact] public void S30_friday_close_rejected_for_minutes_then_accepted()
        {
            var d = "2027-01-08"; var h = Day(d); h.Quote(d + " 10:00:00", 27838.9, 27840.1); h.Quote(d + " 10:01:00", 27800, 27801.2);
            var ok = FHost.U(d + " 16:03:10"); h.CloseHook = p => h.Now < ok ? "Timeout" : null;
            h.Run(d + " 16:03:10"); Assert.Single(h.OwnP); Assert.True(h.CallsN("close") >= 2); Assert.Equal(0, h.N("EXIT")); Assert.True(h.N("WARN", "close_failed") >= 1);
            h.Run(d + " 16:03:16");
            Assert.True(h.OwnP.Count == 0, "still open 5 s after the broker accepts closes again; close attempts: " + string.Join(", ", h.Calls.Where(c => c.Contains(" close ")).Select(c => FHost.Ny(DateTime.Parse(c.Split(' ')[0], null, DateTimeStyles.RoundtripKind)).ToString("HH:mm:ss"))));
            Assert.Equal(1, h.N("EXIT"));
        }

        [Fact] public void S30b_position_is_eventually_closed_after_long_rejection()
        {
            var d = "2027-01-08"; var h = Day(d); h.Quote(d + " 10:00:00", 27838.9, 27840.1); h.Quote(d + " 10:01:00", 27800, 27801.2);
            var ok = FHost.U(d + " 16:03:10"); h.CloseHook = p => h.Now < ok ? "Timeout" : null;
            h.Run(d + " 16:05:00"); Assert.Empty(h.OwnP); Assert.Equal(1, h.N("EXIT"));
        }

        [Fact] public void S31_weekend_gap_stale_position()
        {
            var h = new FHost("2027-01-10 18:05:00"); var p = h.Open(true, 0.1, 27800, FHost.Own); p.EntryTime = FHost.U("2027-01-08 10:00:00"); h.BidV = 27650; h.AskV = 27651.2;
            h.Start(); h.Run("2027-01-10 18:05:10"); Assert.Empty(h.OwnP); Assert.Equal(1, h.N("EXIT", "reason=stale")); Assert.Equal(0, h.CallsN("place") + h.CallsN("market"));
            h.Quote("2027-01-11 09:47:00", 27838.9, 27840.1); h.BidV = 27800; h.AskV = 27801.2; h.Run("2027-01-11 16:00:10"); Assert.Equal(1, h.Entries("2027-01-11")); Assert.Empty(h.OwnP);
            // 31b: start Saturday, market closed until Sunday 18:00
            var g = new FHost("2027-01-09 12:00:00"); var reopen = FHost.U("2027-01-10 18:00:00"); g.OpenAt = t => t >= reopen; g.BarsEnabled = false;
            var q = g.Open(true, 0.1, 27800, FHost.Own); q.EntryTime = FHost.U("2027-01-08 10:00:00"); g.Start();
            g.Run("2027-01-10 18:00:00"); Assert.Single(g.OwnP); Assert.True(g.N("WARN") < 200, "WARN lines over the weekend: " + g.N("WARN"));
            g.Run("2027-01-10 18:01:05"); Assert.Empty(g.OwnP); Assert.Equal(1, g.N("EXIT", "reason=stale"));
        }

        [Fact] public void S37_fill_in_last_second_of_entry_window_is_kept_and_closed_at_session_end()
        {
            var h = Day(); h.Quote(D + " 15:54:58", 27838.9, 27840.1); h.Run(D + " 15:55:02");
            Assert.Single(h.OwnP); Assert.Empty(h.OwnO); Assert.Equal(1, h.N("FILL"));
            h.Run(D + " 15:59:00"); Assert.Single(h.OwnP);
            h.Run(D + " 16:00:10"); Assert.Empty(h.OwnP); Assert.Equal(1, h.N("EXIT", "reason=session")); Invariants(h);
        }

        [Fact] public void S38_fill_reported_after_1555_is_managed_not_ignored()
        {
            var h = Day(); h.ExpiryEnforced = false; h.Run(D + " 15:54:59"); h.Frozen = true; h.Quote(D + " 15:55:00", 27838.9, 27840.1); h.Run(D + " 15:55:01"); h.Frozen = false;
            Assert.Single(h.OwnP);
            h.Run(D + " 16:00:10"); Assert.Empty(h.OwnP); Assert.Empty(h.OwnO); Assert.Equal(1, h.N("FILL")); Assert.Equal(1, h.N("EXIT"));
        }

        [Fact] public void S40_market_shuts_exactly_at_1600()
        {
            var h = Day(); FillBuy(h, "09:41:05"); var shut = FHost.U(D + " 16:00:00"); h.OpenAt = t => t < shut; h.Ttc = t => t < shut ? shut - t : TimeSpan.Zero;
            h.Run(D + " 16:00:00"); Assert.Empty(h.OwnP); Assert.Equal(1, h.N("EXIT", "reason=session"));
        }

        [Fact] public void S40b_hard_1600_close_with_transient_rejections_just_before()
        {
            // broker rejects closes for 8 seconds (15:59:50-15:59:57), then accepts until the market shuts at 16:00:00
            var h = Day(); FillBuy(h, "09:41:05"); var shut = FHost.U(D + " 16:00:00"); h.OpenAt = t => t < shut;
            var a = FHost.U(D + " 15:59:50"); var b = FHost.U(D + " 15:59:58"); h.CloseHook = p => h.Now >= a && h.Now < b ? "Timeout" : null;
            h.Run(D + " 16:00:00");
            Assert.True(h.OwnP.Count == 0, "position still open when the market shut; close attempts: " + string.Join(", ", h.Calls.Where(c => c.Contains(" close ")).Select(c => FHost.Ny(DateTime.Parse(c.Split(' ')[0], null, DateTimeStyles.RoundtripKind)).ToString("HH:mm:ss"))));
        }

        [Fact] public void S41_both_stops_touched_in_one_bar_sequentially()
        {
            var h = Day(); h.Quote(D + " 10:01:10", 27838.9, 27840.1); h.Quote(D + " 10:03:30", 27755, 27756.2); h.Run(D + " 10:03:32");
            Assert.Single(h.OwnP); Assert.True(h.OwnP[0].Buy); Assert.Empty(h.OwnO); Assert.Equal(1, h.Entries(D));
        }

        [Fact] public void S42_both_orders_filled_before_cancel_hedging()
        {
            var h = Day(); h.BothFillRace = true; h.Quote(D + " 10:01:10", 27759.0, 27840.1);     // spike: both levels touched before any event is delivered
            h.Run(D + " 10:01:12");
            Assert.Single(h.OwnP); Assert.True(h.N("WARN", "both_filled") >= 1); Assert.Empty(h.OwnO);
            h.BidV = 27800; h.AskV = 27801.2; h.Run(D + " 16:00:10"); Assert.Empty(h.OwnP);
            Assert.Equal(h.N("FILL"), h.N("EXIT")); Assert.Equal(0, h.CallsAfter(D + " 10:01:10", "place") + h.CallsAfter(D + " 10:01:10", "market")); Assert.Equal(2, h.Entries(D)); Assert.Equal(1, h.N("EXIT", "reason=both_filled")); Assert.Equal(1, h.N("EXIT", "reason=session")); Invariants(h);
        }

        [Fact] public void S43_netting_second_fill_nets_to_flat()
        {
            var h = Day(D, "09:00:00", null, false); h.Netting = true; h.Start(); h.BothFillRace = true; h.Quote(D + " 10:01:10", 27759.0, 27840.1);
            h.Run(D + " 10:01:12"); Assert.Empty(h.Positions); Assert.Empty(h.OwnO);
            int c = h.Calls.Count; h.BidV = 27800; h.AskV = 27801.2; h.Quote(D + " 11:00:00", 27838.9, 27840.1); h.Quote(D + " 11:01:00", 27800, 27801.2); h.Run(D + " 16:01:00");
            Assert.Equal(c, h.Calls.Count); Assert.Empty(h.Positions);
            Assert.True(h.N("WARN", "both_filled") + h.N("WARN", "closed_externally") >= 1);
        }

        [Fact] public void S44_one_placement_rejected()
        {
            var h = Day(); var t0 = FHost.U(D + " 10:00:00"); h.PlaceHook = buy => !buy && h.Now == t0 ? "TRADING_BAD_STOPS" : null;
            h.Run(D + " 10:00:02"); Assert.True(h.OwnO.Count <= 1); Assert.True(h.N("WARN", "order_rejected") >= 1);
            foreach (var o in h.OwnO) Assert.True(o.Expiry.Value <= FHost.U(D + " 10:05:00"));
            h.Run(D + " 10:05:02"); Assert.Equal(2, h.OwnO.Count); Invariants(h);
            // both rejected
            var g = Day(); g.PlaceHook = buy => g.Now == t0 ? "TRADING_BAD_STOPS" : null; g.Run(D + " 10:00:02"); Assert.Empty(g.OwnO); Assert.True(g.N("WARN", "order_rejected") >= 1);
            g.Run(D + " 10:05:02"); Assert.Equal(2, g.OwnO.Count);
            // host throws on the sell
            var k = Day(); k.PlaceHook = buy => !buy && k.Now == t0 ? "THROW" : null; k.Run(D + " 10:00:02"); Assert.True(k.OwnO.Count <= 1);
            foreach (var o in k.OwnO) Assert.True(o.Expiry.Value <= FHost.U(D + " 10:05:00"));
            Assert.True(k.N("WARN") >= 1);
            k.Quote(D + " 10:01:10", 27838.9, 27840.1); k.Run(D + " 16:00:10"); Assert.Empty(k.OwnP); Assert.True(k.Entries(D) <= 1); Assert.Equal(k.N("FILL"), k.N("EXIT"));
        }

        [Fact] public void S45_market_entry_rejected()
        {
            var h = Day(); var t0 = FHost.U(D + " 10:00:00"); h.Quote(D + " 10:00:00", 27843.8, 27845.0); h.MarketHook = buy => h.Now == t0 ? "NoLiquidity" : null;
            h.Quote(D + " 10:00:30", 27800, 27801.2);
            h.Run(D + " 10:04:59"); Assert.Empty(h.OwnP); Assert.Empty(h.OwnO); Assert.True(h.N("WARN", "order_rejected") >= 1); Assert.True(h.CallsN("market") <= 2);
            h.Run(D + " 10:05:02"); Assert.Equal(2, h.OwnO.Count); Assert.Equal(0, h.Entries(D));
            h.Quote(D + " 10:06:00", 27838.9, 27840.1); h.Run(D + " 16:00:10"); Assert.Equal(1, h.Entries(D)); Assert.Empty(h.OwnP);
        }

        [Fact] public void S46_market_order_timeout_but_filled()
        {
            foreach (bool ev in new[] { true, false })
            {
                var h = Day(); h.FillEvents = ev; h.Quote(D + " 10:00:00", 27843.8, 27845.0); h.MarketHook = buy => "TIMEOUT_BUT_FILLED";
                h.Run(D + " 10:00:05"); Assert.Single(h.OwnP); h.Run(D + " 10:10:01"); Assert.Single(h.OwnP); Assert.Equal(1, h.CallsN("market")); Assert.Equal(1, h.Entries(D));
                Assert.Equal(1, h.N("FILL", "kind=market"));
                h.Run(D + " 16:00:10"); Assert.Empty(h.OwnP); Assert.Equal(1, h.N("EXIT"));
            }
        }

        [Fact] public void S47_close_rejected_then_accepted()
        {
            var h = Day(); FillBuy(h, "09:41:05"); int n = 2; h.CloseHook = p => n-- > 0 ? "Timeout" : null; h.Quote(D + " 15:59:00", 27905.0, 27906.2);
            h.Run(D + " 15:59:56"); Assert.Empty(h.OwnP); Assert.Equal(3, h.CallsN("close")); Assert.Equal(1, h.N("EXIT")); Assert.Contains("exit=27905.0", h.Lines("EXIT").Single()); Assert.True(h.N("WARN", "close_failed") >= 1);
            // 47b close throws once
            var g = Day(); g.Quote(D + " 09:41:05", 27838.9, 27840.1); int m = 1; g.CloseHook = p => m-- > 0 ? "THROW" : null; g.Run(D + " 16:00:00"); Assert.Empty(g.OwnP); Assert.Equal(1, g.N("EXIT"));
            // 47c closed by hand at 15:58:50
            var k = Day(); k.Quote(D + " 09:41:05", 27838.9, 27840.1); k.At(D + " 15:58:50", () => k.ManualClose(k.OwnP[0])); k.Run(D + " 16:01:00");
            Assert.Equal(0, k.CallsN("market")); Assert.True(k.CallsN("close") <= 1); Assert.True(k.N("EXIT") <= 1); Assert.Equal(0, k.N("WARN", "exception"));
        }

        [Fact] public void S48_position_closed_by_hand_midday_no_reentry()
        {
            var h = Day(); FillBuy(h, "09:41:05"); h.At(D + " 11:30:00", () => { h.ManualClose(h.OwnP[0]); h.BidV = 27800; h.AskV = 27801.2; });
            h.Quote(D + " 11:42:00", 27838.9, 27840.1); h.Quote(D + " 12:42:00", 27755, 27756.2);
            h.Run(D + " 16:01:00"); Assert.Equal(1, h.Entries(D)); Assert.Equal(0, h.CallsAfter(D + " 11:30:00", "place") + h.CallsAfter(D + " 11:30:00", "market") + h.CallsAfter(D + " 11:30:00", "close"));
        }

        [Fact] public void S49_volume_below_minimum_and_off_step()
        {
            var h = Day(D, "09:00:00", new E5Settings { Quantity = 0.01 }); FillBuy(h, "10:00:30"); h.Run(D + " 16:01:00");
            Assert.Equal(0, h.CallsN("place") + h.CallsN("market")); Assert.True(h.N("SKIP", "volume_below_min") >= 1); Assert.True(h.N("SKIP") <= 2);
            var g = Day(D, "09:00:00", new E5Settings { Quantity = 0.25 }); g.Run(D + " 09:31:00"); Assert.Equal(2, g.OwnO.Count); foreach (var o in g.OwnO) Assert.Equal(0.2, o.Vol, 9);
            Assert.Contains("vol_units=0.2|", g.Lines("START").Single());
            var k = Day(D, "09:00:00", new E5Settings { Quantity = 0.29999 }); k.Run(D + " 09:31:00"); foreach (var o in k.OwnO) Assert.Equal(0.2, o.Vol, 9);
            var z = Day(D, "09:00:00", null, false); z.Lot = 10; z.VMin = 1; z.VStep = 1; z.Start(); z.Run(D + " 09:31:00"); Assert.Equal(2, z.OwnO.Count); foreach (var o in z.OwnO) Assert.Equal(1.0, o.Vol, 9);
        }

        [Fact] public void S54_fill_of_old_order_surfaces_after_new_pair_is_placed()
        {
            // 10:00 pair 27840/27760. The buy fills at 10:04:58.8 @27840.4 but neither the event nor the position list
            // reach the bot before the 10:05 bar event (new levels 27850/27770 from close 27810).
            var h = Day(); h.BarFn = t => t == FHost.U(D + " 10:00:00") ? (27810.0, 40.0) : (27800.0, 40.0);
            h.Run(D + " 10:04:58"); Assert.Equal(2, h.OwnO.Count);
            h.Frozen = true; h.HidePositions = true; h.SlipIn = 0.3; h.Quote(D + " 10:04:58", 27838.9, 27840.1); h.Run(D + " 10:04:59"); h.SlipIn = 0;
            Assert.Single(h.Positions); h.BidV = 27800; h.AskV = 27801.2;
            h.Frozen = false; h.FillEvents = false; h.Now = FHost.U(D + " 10:05:00"); h.Expire(); h.BarEvent(h.Now);     // bar event first; position not yet visible
            h.FillEvents = true; h.HidePositions = false;
            var p = h.Positions[0]; h.L.OnPositionOpened(new E5Position { Id = p.Id, IsBuy = true, Volume = p.Vol, EntryPrice = p.Entry, EntryTimeUtc = p.EntryTime });
            h.TimerEvent();
            Assert.Single(h.OwnP); Assert.Empty(h.OwnO); Assert.Equal(1, h.Entries(D));     // MONEY part
        }

        [Fact] public void S55_position_list_lags_or_fill_event_lost()
        {
            var h = Day(); h.Run(D + " 10:01:10"); h.HidePositions = true; h.BidV = 27838.9; h.AskV = 27840.1; h.Now = FHost.U(D + " 10:01:10"); h.Match(); h.TimerEvent();
            h.HidePositions = false; h.BidV = 27800; h.AskV = 27801.2; h.Run(D + " 10:05:02");
            Assert.Single(h.OwnP); Assert.Empty(h.OwnO); Assert.Equal(0, h.CallsAfter(D + " 10:05:00", "place"));
            var g = Day(); g.FillEvents = false; g.Quote(D + " 10:01:10", 27838.9, 27840.1); g.Quote(D + " 10:03:00", 27755, 27756.2); g.Run(D + " 10:05:02");
            Assert.Single(g.OwnP); Assert.Empty(g.OwnO); Assert.Equal(1, g.N("FILL")); g.Run(D + " 16:00:10"); Assert.Empty(g.OwnP); Assert.Equal(1, g.Entries(D));
        }

        [Fact] public void S56_partial_fill()
        {
            var h = Day(D, "09:00:00", new E5Settings { Quantity = 1.0 }); h.Run(D + " 10:01:10");
            var buy = h.OwnO.Single(o => o.Buy); buy.Vol = 0.6;                                   // 0.4 filled, 0.6 still resting
            var p = h.Open(true, 0.4, 27840.0, FHost.Own); p.EntryTime = FHost.U(D + " 10:01:10");
            h.Now = FHost.U(D + " 10:01:10"); h.L.OnPositionOpened(new E5Position { Id = p.Id, IsBuy = true, Volume = 0.4, EntryPrice = 27840.0, EntryTimeUtc = p.EntryTime });
            Assert.Empty(h.OwnO.Where(o => !o.Buy));
            h.Run(D + " 10:05:00"); Assert.Empty(h.OwnO); Assert.Equal(0, h.N("WARN", "both_filled"));
            h.Run(D + " 16:00:10"); Assert.Empty(h.OwnP);
            // remainder fills as a second same-side position before the cancel lands
            var g = Day(D, "09:00:00", new E5Settings { Quantity = 1.0 }); g.Run(D + " 10:01:10"); g.Orders.RemoveAll(o => o.Buy);
            var p1 = g.Open(true, 0.4, 27840.0, FHost.Own); var p2 = g.Open(true, 0.6, 27841.0, FHost.Own);
            g.L.OnPositionOpened(new E5Position { Id = p1.Id, IsBuy = true, Volume = 0.4, EntryPrice = 27840.0, EntryTimeUtc = g.Now });
            g.L.OnPositionOpened(new E5Position { Id = p2.Id, IsBuy = true, Volume = 0.6, EntryPrice = 27841.0, EntryTimeUtc = g.Now });
            Assert.Equal(2, g.OwnP.Count); Assert.Empty(g.OwnO); Assert.Equal(0, g.N("WARN", "both_filled"));
            g.Run(D + " 16:00:10"); Assert.Empty(g.OwnP); Assert.Equal(g.N("FILL"), g.N("EXIT"));
        }

        [Fact] public void S57_cancel_rejected_at_bar_change_with_expiry_not_enforced()
        {
            var h = Day(); h.ExpiryEnforced = false; h.Run(D + " 10:05:00"); int n = 1; h.CancelHook = o => o.Buy && n-- > 0 ? "Timeout" : null;
            h.Run(D + " 10:05:05");
            Assert.True(h.OwnO.Count <= 2); foreach (var o in h.OwnO) Assert.True(o.Expiry.Value > h.Now && o.Expiry.Value <= FHost.U(D + " 10:10:00"), "an order past its expiry is still resting");
            Assert.True(h.N("WARN", "cancel_failed") >= 1);
        }

        [Fact] public void S59_every_placement_rejected_all_day()
        {
            var h = Day(); h.PlaceHook = b => "NOT_ENOUGH_MONEY"; h.Run(D + " 16:01:00");
            Assert.True(h.CallsN("place") <= 156); Assert.True(h.N("WARN") <= 156); Assert.Empty(h.OwnP); Assert.Equal(0, h.N("WARN", "exception"));
        }

        [Fact] public void S60_one_trade_per_day_over_three_days()
        {
            var h = Day(); foreach (var d in new[] { "2026-12-28", "2026-12-29", "2026-12-30" })
            { h.Quote(d + " 09:41:00", 27838.9, 27840.1); h.Quote(d + " 09:42:00", 27800, 27801.2); h.Quote(d + " 13:10:00", 27755, 27756.2); h.Quote(d + " 13:11:00", 27800, 27801.2); }
            foreach (var d in new[] { "2026-12-28", "2026-12-29", "2026-12-30" }) { h.Run(d + " 16:00:10"); Assert.Empty(h.OwnP); Assert.Equal(1, h.Entries(d)); }
            Assert.Equal(3, h.N("FILL")); Assert.Equal(3, h.N("EXIT")); Invariants(h);
            Assert.Contains(h.Lines("PLAN"), l => l.Contains("date=2026-12-30|time=09:30:00"));
            Assert.Equal(0, h.Lines("PLAN").Count(l => l.Contains("date=2026-12-29") && string.CompareOrdinal(l.Substring(l.IndexOf("time=") + 5, 8), "09:41:00") > 0));
        }

        [Fact] public void S70_exceptions_in_host_do_not_stop_the_exit()
        {
            var h = Day(); bool thrown = false; h.PrintHook = l => { if (l.Contains("|FILL|") && !thrown) { thrown = true; throw new InvalidOperationException("print failed"); } };
            int histN = 0; h.HistoryThrows = () => FHost.Ny(h.Now).Hour == 12 && histN++ < 3;
            FillBuy(h, "10:01:00"); h.Run(D + " 10:01:02");
            Assert.Single(h.OwnP); Assert.Empty(h.OwnO);       // opposite order gone within a second even though the FILL print threw
            h.Run(D + " 16:00:10"); Assert.Empty(h.OwnP); Assert.Equal(1, h.Entries(D));
        }

        [Fact] public void S71_cancel_is_the_first_thing_done_on_a_fill()
        {
            var h = Day(); h.Run(D + " 10:01:10"); var order = new List<string>();
            h.PrintHook = l => order.Add("print"); h.CancelHook = o => { order.Add("cancel"); return null; };
            h.BidV = 27838.9; h.AskV = 27840.1; h.Now = FHost.U(D + " 10:01:10"); h.Match();
            Assert.Empty(h.OwnO); Assert.True(order.Count > 0 && order[0] == "cancel", "order of operations in the fill handler: " + string.Join(",", order));
        }

        [Fact] public void S74_missing_quote_at_bar_open()
        {
            foreach (var bad in new[] { 0.0, double.NaN })
            {
                var h = Day(); h.Quote(D + " 10:00:00", 27800, bad); h.Quote(D + " 10:00:01", 27800, 27801.2); h.Run(D + " 10:00:03"); Assert.Equal(0, h.CallsN("market")); Assert.Empty(h.OwnP);
                var g = Day(); g.Quote(D + " 10:00:00", bad, 27801.2); g.Quote(D + " 10:00:01", 27800, 27801.2); g.Run(D + " 10:00:03"); Assert.Equal(0, g.CallsN("market")); Assert.Empty(g.OwnP);
            }
        }
    }
}
