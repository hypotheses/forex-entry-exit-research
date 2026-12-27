using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using cAlgo.Robots;
using Xunit;

namespace Entry5.IndependentTests
{
    /// <summary>Second round: aimed at the code changed after the first failure list.</summary>
    public class AttackTests
    {
        const string D = "2026-12-28"; const string Fri = "2027-01-08";
        static string F(string line, string key) { foreach (var kv in line.Split('|')) if (kv.StartsWith(key + "=")) return kv.Substring(key.Length + 1); return null; }
        static FHost Long(string d, E5Settings s = null) { var h = MoneyTests.Day(d, "09:00:00", s); h.Quote(d + " 10:00:30", 27838.8, 27840.0); h.Quote(d + " 10:01:00", 27800, 27801.2); return h; }
        static List<DateTime> CloseTimes(FHost h) { return h.Calls.Where(c => c.Contains(" close ")).Select(c => FHost.Ny(DateTime.Parse(c.Split(' ')[0], null, DateTimeStyles.RoundtripKind))).ToList(); }
        static void WriteLog(FHost h, string name) { var dir = Environment.GetEnvironmentVariable("E5_LOG_DIR"); if (!string.IsNullOrEmpty(dir)) File.WriteAllLines(Path.Combine(dir, name), h.Log); }

        [Fact] public void A1_friday_close_rejected_until_160310_retried_every_second()
        {
            var h = Long(Fri); var ok = FHost.U(Fri + " 16:03:10"); h.CloseHook = p => h.Now < ok ? "Timeout" : null;
            h.Run(Fri + " 16:03:10"); var t = CloseTimes(h); Assert.InRange(t.Count, 200, 202);            // 15:59:50 .. 16:03:09, at least one per second (the 16:00 bar event adds one)
            for (int i = 1; i < t.Count; i++) Assert.True((t[i] - t[i - 1]).TotalSeconds <= 1.0); Assert.Equal(200, t.Select(x => x.ToString("HH:mm:ss")).Distinct().Count());
            h.Run(Fri + " 16:03:11"); Assert.Empty(h.OwnP); Assert.Equal(1, h.N("EXIT")); Assert.Contains("time=16:03:10", h.Lines("EXIT").Single());
            Assert.InRange(h.N("WARN", "close_failed"), 1, 12); Assert.Equal(0, h.N("WARN", "exception"));
            WriteLog(h, "faulty_close_rejected.log");
        }

        [Fact] public void A2_close_rejected_past_1605_then_every_10_seconds_until_it_works()
        {
            var h = Long(Fri); var ok = FHost.U(Fri + " 16:20:03"); h.CloseHook = p => h.Now < ok ? "THROW" : null;      // the platform throws instead of returning an error
            h.Run(Fri + " 16:05:00"); Assert.Equal(310, CloseTimes(h).Select(x => x.ToString("HH:mm:ss")).Distinct().Count());
            h.Run(Fri + " 16:20:03"); var t = CloseTimes(h).Where(x => x >= DateTime.Parse(Fri + " 16:05:00")).ToList();
            Assert.InRange(t.Count, 89, 92); for (int i = 1; i < t.Count; i++) Assert.True((t[i] - t[i - 1]).TotalSeconds <= 10.001);
            h.Run(Fri + " 16:20:13"); Assert.Empty(h.OwnP); Assert.Equal(1, h.N("EXIT")); Assert.InRange(h.N("WARN", "close_failed"), 1, 20);
        }

        [Fact] public void A3_close_impossible_from_friday_1559_until_sunday_reopen()
        {
            var h = Long(Fri); var reopen = FHost.U("2027-01-10 18:00:00"); var from = FHost.U(Fri + " 15:59:00"); h.OpenAt = t => t < from || t >= reopen; h.BarsEnabled = true;
            h.Run("2027-01-10 18:00:00"); Assert.Single(h.OwnP); Assert.InRange(h.N("WARN"), 1, 80);
            h.Run("2027-01-10 18:00:11"); Assert.Empty(h.OwnP); Assert.Equal(1, h.N("EXIT")); Assert.Equal(0, h.CallsN("place_") - h.Calls.Count(c => c.StartsWith("2027-01-08") && c.Contains(" place_")));
            h.Run("2027-01-11 09:30:02"); Assert.Equal(2, h.OwnO.Count);                                    // Monday is a normal day again
        }

        [Fact] public void A4_hard_1600_shut_with_rejections_until_155958()
        {
            var h = Long(D); var shut = FHost.U(D + " 16:00:00"); h.OpenAt = t => t < shut; var b = FHost.U(D + " 15:59:58"); h.CloseHook = p => h.Now < b ? "Timeout" : null;
            h.Run(D + " 15:59:59"); Assert.Empty(h.OwnP); Assert.Contains("time=15:59:58", h.Lines("EXIT").Single());
        }

        [Theory] [InlineData(1)] [InlineData(2)]
        public void B1_fill_event_delayed_across_bar_events(int bars)
        {
            // 10:00 pair 27840.0/27760.0 fills at 10:04:58 @27840.4; the event and the position list reach the bot only after
            // one or two further bar events (which use other levels).
            var h = MoneyTests.Day(); h.BarFn = t => t >= FHost.U(D + " 10:00:00") ? (27810.0 + (t.Minute - 0) * 2, 40.0) : (27800.0, 40.0);
            h.Run(D + " 10:04:58");
            h.Frozen = true; h.HidePositions = true; h.SlipIn = 0.4; h.Quote(D + " 10:04:58", 27838.8, 27840.0); h.Run(D + " 10:04:59"); h.SlipIn = 0; h.BidV = 27800; h.AskV = 27801.2;
            h.Frozen = false; h.FillEvents = false;
            for (int i = 1; i <= bars; i++) { h.Now = FHost.U(D + " 10:" + (5 * i).ToString("00") + ":00"); h.Expire(); h.BarEvent(h.Now); h.TimerEvent(); }
            h.FillEvents = true; h.HidePositions = false; var p = h.Positions[0];
            h.L.OnPositionOpened(new E5Position { Id = p.Id, IsBuy = true, Volume = p.Vol, EntryPrice = p.Entry, EntryTimeUtc = p.EntryTime });
            Assert.Single(h.OwnP); Assert.Empty(h.OwnO);
            var f = h.Lines("FILL").Single(); Assert.Equal("27840.0", F(f, "level")); Assert.Equal("stop", F(f, "kind")); Assert.Equal(0.4, double.Parse(F(f, "gap_pts"), CultureInfo.InvariantCulture), 6);
            int calls = h.CallsN("place"); h.Run(D + " 16:00:10"); Assert.Equal(calls, h.CallsN("place")); Assert.Empty(h.OwnP); Assert.Equal(1, h.Entries(D));
        }

        [Fact] public void C1_fill_of_an_order_from_the_previous_run_after_restart()
        {
            // run 1 places the 10:00 pair and dies; the server does not expire it; run 2 starts 10:02 and its cancel of the buy stop fails; the buy fills at 10:03.
            var h = MoneyTests.Day(); h.ExpiryEnforced = false; h.Run(D + " 10:01:00"); h.Kill(); h.Run(D + " 10:02:00");
            int n = 2; h.CancelHook = o => o.Buy && n-- > 0 ? "Timeout" : null; h.Start(new E5Settings { AllowLateStart = true });     // both cancels made during start fail
            Assert.Single(h.OwnO);
            h.Quote(D + " 10:02:00", 27838.8, 27840.0); h.Quote(D + " 10:02:02", 27800, 27801.2); h.SlipIn = 0.2;
            h.Run(D + " 10:02:03"); h.SlipIn = 0;
            Assert.Single(h.OwnP); Assert.Empty(h.OwnO);
            if (h.OwnP.Count == 1)
            {
                var f = h.Lines("FILL").Single(); Assert.Equal("", F(f, "level")); Assert.Equal("", F(f, "ref")); Assert.Equal("", F(f, "kind")); Assert.Equal("", F(f, "gap_pts"));   // not attributable: empty, never a made-up level
                LogTests.Conforms(h.Log);
            }
            int c = h.CallsN("place") + h.CallsN("market"); h.Quote(D + " 11:00:30", 27755, 27756.2); h.Run(D + " 16:00:10");
            Assert.Equal(c, h.CallsN("place") + h.CallsN("market")); Assert.Empty(h.OwnP); Assert.Equal(1, h.Entries(D)); Assert.Equal(h.N("FILL"), h.N("EXIT"));
        }

        [Fact] public void C2_restart_mid_bar_new_plan_does_not_claim_an_earlier_fill()
        {
            // AllowLateStart: restart 11:17 with a position that opened at 11:16:30 while the bot was down: adopted, no FILL line, no new plan
            var h = MoneyTests.Day(); h.Run(D + " 11:16:00"); h.Kill(); h.Quote(D + " 11:16:30", 27838.8, 27840.0); h.Run(D + " 11:17:00");
            Assert.Single(h.OwnP); int fills = h.N("FILL"); h.Start(new E5Settings { AllowLateStart = true }); h.Run(D + " 11:25:02");
            Assert.Equal(fills, h.N("FILL")); Assert.Equal(0, h.CallsAfter(D + " 11:17:00", "place")); h.Run(D + " 16:00:10"); Assert.Empty(h.OwnP); Assert.Equal(1, h.Entries(D));
        }

        [Theory] [InlineData("|EXIT|")] [InlineData("E5|")]
        public void D1_print_throws_during_the_exit_or_always(string what)
        {
            var h = Long(D); h.PrintHook = l => { if (l.Contains(what)) throw new InvalidOperationException("print failed"); };
            h.Quote(D + " 12:00:00", 27755, 27756.2); h.Quote(D + " 12:01:00", 27800, 27801.2);
            h.Run(D + " 16:01:00");
            Assert.Empty(h.OwnP); Assert.Empty(h.OwnO); Assert.Equal(1, h.Entries(D)); Assert.Equal(1, h.CallsN("close")); Assert.Equal(1, h.History.Count);
            Assert.Equal(0, h.CallsAfter(D + " 10:00:31", "place"));
        }

        [Fact] public void E1_bad_bar_then_retry_never_gives_a_second_trade()
        {
            var h = MoneyTests.Day();
            h.Quote(D + " 10:00:00", 27800, double.NaN); h.Quote(D + " 10:00:01", 27800, 27801.2);                       // bad quote at the 10:00 bar
            h.Run(D + " 10:04:59"); Assert.Equal(0, h.CallsAfter(D + " 10:00:00", "place") + h.CallsN("market")); Assert.True(h.N("WARN", "bad_quote") == 1); Assert.Equal(0, h.N("SKIP"));
            h.Run(D + " 10:05:02"); Assert.Equal(2, h.OwnO.Count);                                                       // next bar tries again
            h.Quote(D + " 10:07:00", 27838.8, 27840.0); h.Quote(D + " 10:08:00", 27800, 27801.2);
            h.Quote(D + " 11:00:00", 0, 27801.2); h.Quote(D + " 11:00:01", 27800, 27801.2); h.Quote(D + " 11:30:00", 27755, 27756.2); h.Quote(D + " 11:31:00", 27800, 27801.2);
            var gone = FHost.U(D + " 12:00:00"); h.At(D + " 12:00:00", () => { h.ManualClose(h.OwnP[0]); });               // closed by hand, then more bad bars
            h.OpenAt = t => !(t >= FHost.U(D + " 12:05:00") && t < FHost.U(D + " 12:06:00"));
            h.Quote(D + " 12:10:00", 27800, double.NaN); h.Quote(D + " 12:10:01", 27800, 27801.2); h.Quote(D + " 12:16:00", 27838.8, 27840.0);
            h.Run(D + " 16:01:00");
            Assert.Equal(1, h.Entries(D)); Assert.Empty(h.OwnP); Assert.Equal(0, h.CallsAfter(D + " 10:07:01", "place") + h.CallsAfter(D + " 10:07:01", "market"));
        }

        [Theory] [InlineData("2026-11-26", false)] [InlineData("2026-11-27", false)] [InlineData("2026-12-28", true)]
        public void E2_bad_bars_first_on_a_skip_day_never_lead_to_an_entry(string d, bool brokerEarlyClose)
        {
            // holiday / half day / broker-reported early close, with the first bars bad in every way before a good one
            var h = MoneyTests.Day(d, "09:00:00", null, false);
            var close = FHost.U(d + " 13:00:00"); if (brokerEarlyClose) h.Ttc = t => t < close ? close - t : TimeSpan.Zero;
            var t935 = FHost.U(d + " 09:35:00"); var t940 = FHost.U(d + " 09:40:00"); var t945 = FHost.U(d + " 09:45:00");
            h.OpenAt = t => !(t >= FHost.U(d + " 09:30:00") && t < t935);                                          // 09:30: market reported closed
            h.BarFn = t => t == t935.AddMinutes(-5) ? (27800.0, double.NaN) : (27800.0, 40.0);                     // 09:35: no ATR
            h.Quote(d + " 09:40:00", double.NaN, 27801.2); h.Quote(d + " 09:40:01", 27800, 27801.2);              // 09:40: bad quote
            h.Start(); h.Quote(d + " 09:47:00", 27838.8, 27840.0); h.Quote(d + " 10:30:00", 27755, 27756.2);
            h.Run(d + " 12:59:00");
            Assert.Equal(0, h.CallsN("place") + h.CallsN("market")); Assert.Empty(h.OwnP); Assert.Equal(1, h.N("SKIP")); Assert.Equal(0, h.N("PLAN")); Assert.Equal(0, h.N("FILL"));
        }

        [Fact] public void E3_skip_then_restart_with_late_start_allowed_still_no_entry()
        {
            var d = "2026-11-27"; var h = MoneyTests.Day(d); h.Run(d + " 10:00:00"); Assert.Equal(1, h.N("SKIP", "half_day")); h.Kill();
            h.Start(new E5Settings { AllowLateStart = true }); h.Quote(d + " 10:07:00", 27838.8, 27840.0); h.Run(d + " 12:59:00");
            Assert.Equal(0, h.CallsN("place") + h.CallsN("market")); Assert.Empty(h.OwnP);
        }

        [Fact] public void E4_stale_position_closed_after_the_open_then_late_start_rule_applies()
        {
            // DESIGNED BEHAVIOUR (README): a restart after 09:30 makes no entry that day, also when it first closes a stale position.
            var h = MoneyTests.Day(); h.Quote(D + " 09:41:05", 27838.8, 27840.0); h.Quote(D + " 09:42:00", 27800, 27801.2); h.Run(D + " 15:40:00"); h.Kill();
            h.Run("2026-12-29 10:30:00"); h.Start(); h.Quote("2026-12-29 11:47:00", 27838.8, 27840.0); h.Run("2026-12-29 16:00:10");
            Assert.Equal(1, h.N("EXIT", "reason=stale")); Assert.Equal(0, h.Entries("2026-12-29")); Assert.Equal(1, h.N("WARN", "late_start")); Assert.Equal(0, h.CallsAfter("2026-12-29 00:00:00", "place"));
        }

        [Fact] public void F1_market_side_at_bar_open_matches_the_backtest_on_a_grid()
        {
            // levels 27802.0 / 27798.0 (close 27800.0, ATR 2.0); every bid/ask on a 0.1 grid around them
            int marketCases = 0;
            for (int b = -40; b <= 40; b += 3)
                for (int sp = 1; sp <= 70; sp += 2)
                {
                    double bid = Math.Round(27800.0 + b / 10.0, 1), ask = Math.Round(bid + sp / 10.0, 1);
                    var h = MoneyTests.Day(); h.BarFn = t => (27800.0, 2.0); h.Quote(D + " 09:30:00", bid, ask); h.Run(D + " 09:30:01");
                    bool buyT = ask >= 27802.0, sellT = bid <= 27798.0;
                    int expect = buyT && sellT ? (Math.Abs(27802.0 - ask) <= Math.Abs(bid - 27798.0) ? 1 : -1) : buyT ? 1 : sellT ? -1 : 0;
                    string what = "bid " + bid + " ask " + ask + ": " + string.Join("; ", h.Calls.Select(c => c.Substring(c.IndexOf(' ') + 1)));
                    Assert.True(h.CallsN("market_buy") == (expect == 1 ? 1 : 0), what); Assert.True(h.CallsN("market_sell") == (expect == -1 ? 1 : 0), what);
                    Assert.True(h.CallsN("place") == (expect == 0 ? 2 : 0), what); Assert.True(h.OwnP.Count == (expect == 0 ? 0 : 1), what);
                    if (expect != 0) { marketCases++; Assert.Equal(expect == 1, h.OwnP[0].Buy); }
                }
            Assert.True(marketCases > 100);
        }

        [Fact] public void F2_both_through_with_an_off_grid_atr_matches_the_backtest_on_unrounded_levels()
        {
            // Bar closes are prices on the grid; the ATR is not. The bot rounds the buy level up and the sell level down by the
            // same amount, so the nearer-side comparison must equal the backtest's on the unrounded levels (exact ties left out).
            // (A close that is itself off the grid, which a real feed cannot produce, can flip a sub-tick near-tie: noted in results.md.)
            int n = 0;
            foreach (var atr in new[] { 2.02, 2.07, 1.91 })
                for (int b = -45; b <= -19; b += 2)
                    for (int a = 19; a <= 45; a += 2)
                    {
                        double bid = Math.Round(27800.0 + b / 10.0, 1), ask = Math.Round(27800.0 + a / 10.0, 1), buy = 27800.0 + atr, sell = 27800.0 - atr;
                        if (!(ask >= buy && bid <= sell)) continue;
                        double d1 = Math.Abs(buy - ask), d2 = Math.Abs(bid - sell); if (Math.Abs(d1 - d2) < 1e-6) continue;
                        var h = MoneyTests.Day(); h.BarFn = t => (27800.0, atr); h.Quote(D + " 09:30:00", bid, ask); h.Run(D + " 09:30:01");
                        Assert.True(h.CallsN(d1 <= d2 ? "market_buy" : "market_sell") == 1 && h.CallsN("market") == 1, "atr " + atr + " bid " + bid + " ask " + ask + ": " + h.Calls.Last());
                        n++;
                    }
            Assert.True(n > 200);
        }

        [Fact] public void G1_duplicate_bar_event_ignored_but_next_bar_still_handled()
        {
            var h = MoneyTests.Day(); h.Run(D + " 10:00:00"); h.Second(FHost.U(D + " 10:00:00")); int c = h.Calls.Count; h.BarEvent(FHost.U(D + " 10:00:00")); h.BarEvent(FHost.U(D + " 10:00:00"));
            Assert.Equal(c, h.Calls.Count); Assert.Equal(1, h.N("PLAN", "time=10:00:00")); h.Run(D + " 10:05:02"); Assert.Equal(1, h.N("PLAN", "time=10:05:00")); Assert.Equal(2, h.OwnO.Count);
        }

        [Fact] public void H1_faulty_day_both_filled_log_for_the_report()
        {
            var h = MoneyTests.Day(); h.BothFillRace = true; h.Quote(D + " 10:01:10", 27759.0, 27840.1); h.Quote(D + " 10:01:12", 27800, 27801.2); h.Run(D + " 16:00:10");
            Assert.Empty(h.OwnP); WriteLog(h, "faulty_both_filled.log");
        }
    }
}
