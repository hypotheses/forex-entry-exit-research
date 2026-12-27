using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using cAlgo.Robots;
using Xunit;

namespace Entry5.IndependentTests
{
    public class LogTests
    {
        static readonly Dictionary<string, string[]> Keys = new Dictionary<string, string[]>
        {
            { "START", "symbol,tf,qty,vol_units,atr_len,atr_mult,open,close,account,netting,recovered".Split(',') },
            { "PLAN", "date,time,symbol,close,atr,buy,sell,bid,ask,expiry".Split(',') },
            { "FILL", "date,time,symbol,side,kind,level,ref,fill,gap_pts,gap_bp,spread_pts,vol_units".Split(',') },
            { "EXIT", "date,time,symbol,side,reason,entry,ref,exit,gap_pts,gap_bp,spread_pts,net,ccy".Split(',') },
            { "SKIP", "date,time,symbol,reason".Split(',') },
            { "WARN", "date,time,symbol,code,detail".Split(',') },
        };
        static string F(string line, string key) { foreach (var kv in line.Split('|')) if (kv.StartsWith(key + "=")) return kv.Substring(key.Length + 1); return null; }
        static double N(string line, string key) { return double.Parse(F(line, key), NumberStyles.Float, CultureInfo.InvariantCulture); }

        internal static void Conforms(IEnumerable<string> log)
        {
            foreach (var l in log)
            {
                Assert.StartsWith("E5|", l); Assert.DoesNotContain("\n", l); Assert.DoesNotContain("\r", l);
                var p = l.Split('|'); Assert.True(Keys.ContainsKey(p[1]), l); Assert.Equal("v1", p[2]);
                var ks = Keys[p[1]]; Assert.True(p.Length == ks.Length + 3, "field count: " + l);
                for (int i = 0; i < ks.Length; i++) Assert.True(p[i + 3].StartsWith(ks[i] + "="), "field " + ks[i] + " expected at position " + i + ": " + l);
                if (p[1] != "START") { Assert.Matches(@"^\d{4}-\d{2}-\d{2}$", F(l, "date")); Assert.Matches(@"^\d{2}:\d{2}:\d{2}$", F(l, "time")); }
                if (p[1] != "WARN") Assert.DoesNotContain(",", l);
                foreach (var k in new[] { "close", "atr", "buy", "sell", "bid", "ask", "fill", "exit", "entry", "net", "vol_units", "qty", "spread_pts" })
                { var v = p[1] == "START" && k == "close" ? null : F(l, k); if (!string.IsNullOrEmpty(v) && p[1] != "WARN") Assert.Matches(@"^-?\d+(\.\d+)?$", v); }
            }
        }

        /// <summary>Six-day run with known spread 1.2, entry slippage 0.7 and exit slippage 0.3.</summary>
        internal static FHost MultiDay()
        {
            var h = new FHost("2026-11-23 09:00:00"); h.SlipIn = 0.7; h.SlipOut = 0.3;
            h.OpenAt = t => { var n = FHost.Ny(t); return n.DayOfWeek != DayOfWeek.Saturday && !(n.DayOfWeek == DayOfWeek.Sunday && n.Hour < 18) && !(n.DayOfWeek == DayOfWeek.Friday && n.Hour >= 17) && n.Hour != 17; };
            h.Start();
            // Mon: buy stop touched exactly at the level
            h.Quote("2026-11-23 09:41:00", 27838.8, 27840.0); h.Quote("2026-11-23 15:59:00", 27905.0, 27906.2);
            // Tue: price already through the buy level when the 10:00 bar opens
            h.Quote("2026-11-24 09:25:00", 27800.0, 27801.2); h.Quote("2026-11-24 10:00:00", 27846.0, 27847.2); h.Quote("2026-11-24 15:59:00", 27790.0, 27791.2);
            // Wed: buy stop fills, then the sell level is crossed in the same bar; bot killed and restarted with the position open
            h.Quote("2026-11-25 09:25:00", 27800.0, 27801.2); h.Quote("2026-11-25 10:01:10", 27838.8, 27840.0); h.Quote("2026-11-25 10:03:30", 27755.0, 27756.2);
            h.At("2026-11-25 11:16:00", () => h.Kill()); h.At("2026-11-25 11:17:00", () => h.Start()); h.Quote("2026-11-25 15:59:00", 27850.0, 27851.2);
            // Thu holiday, Fri half day: prices move through the levels, nothing may happen
            h.Quote("2026-11-26 09:25:00", 27800.0, 27801.2); h.Quote("2026-11-26 09:44:00", 27850.0, 27851.2); h.Quote("2026-11-27 09:25:00", 27800.0, 27801.2); h.Quote("2026-11-27 09:44:00", 27750.0, 27751.2);
            // Mon: sell stop touched exactly at the level
            h.Quote("2026-11-30 09:25:00", 27800.0, 27801.2); h.Quote("2026-11-30 12:10:00", 27760.0, 27761.2); h.Quote("2026-11-30 15:59:00", 27700.0, 27701.2);
            h.Run("2026-11-30 16:05:00");
            return h;
        }

        [Fact] public void S62_to_S69_multi_day_log_conforms_and_matches_what_the_broker_did()
        {
            var h = MultiDay();
            var dir = Environment.GetEnvironmentVariable("E5_LOG_DIR"); if (!string.IsNullOrEmpty(dir)) File.WriteAllLines(Path.Combine(dir, "multiday.log"), h.Log.Select(l => "27/11/2026 14:30:00.123 | Info | " + l));
            Conforms(h.Log);
            Assert.Empty(h.OwnP); Assert.Empty(h.OwnO);
            var fills = h.Lines("FILL").ToList(); var exits = h.Lines("EXIT").ToList();
            Assert.Equal(4, fills.Count); Assert.Equal(4, exits.Count); Assert.Equal(4, h.History.Count);
            Assert.Equal(new[] { "2026-11-23", "2026-11-24", "2026-11-25", "2026-11-30" }, fills.Select(f => F(f, "date")).ToArray());
            Assert.Equal(1, h.N("SKIP", "date=2026-11-26")); Assert.Contains("reason=holiday", h.Lines("SKIP", "date=2026-11-26").Single());
            Assert.Equal(1, h.N("SKIP", "date=2026-11-27")); Assert.Contains("reason=half_day", h.Lines("SKIP", "date=2026-11-27").Single());
            Assert.Equal(0, h.N("PLAN", "date=2026-11-26") + h.N("PLAN", "date=2026-11-27"));
            for (int i = 0; i < 4; i++)
            {
                var f = fills[i]; var x = exits[i]; var t = h.History[i]; bool buy = F(f, "side") == "BUY";
                Assert.Equal(F(f, "date"), F(x, "date")); Assert.Equal(F(f, "side"), F(x, "side")); Assert.Equal(F(f, "fill"), F(x, "entry"));
                Assert.Equal(t.Entry, N(f, "fill"), 6); Assert.Equal(t.Exit, N(x, "exit"), 6); Assert.Equal(t.Buy, buy);
                Assert.Equal(0.7, N(f, "gap_pts"), 6); Assert.Equal(0.3, N(x, "gap_pts"), 6);                 // exactly the injected slippage
                Assert.Equal(Math.Round(0.7 / t.Entry * 1e4, 2), N(f, "gap_bp"), 6); Assert.Equal(Math.Round(0.3 / t.Exit * 1e4, 2), N(x, "gap_bp"), 6);
                Assert.Equal(1.2, N(x, "spread_pts"), 6); Assert.Equal(1.2, N(f, "spread_pts"), 6);
                Assert.Equal(buy ? N(f, "fill") - N(f, "ref") : N(f, "ref") - N(f, "fill"), N(f, "gap_pts"), 6);
                Assert.Equal(buy ? N(x, "ref") - N(x, "exit") : N(x, "exit") - N(x, "ref"), N(x, "gap_pts"), 6);
                Assert.Equal(Math.Round(t.Net, 2), N(x, "net"), 6); Assert.Equal("USD", F(x, "ccy")); Assert.Equal("session", F(x, "reason")); Assert.Equal("15:59:50", F(x, "time"));
                // the PLAN the fill belongs to
                var plan = h.Lines("PLAN").Last(p => F(p, "date") == F(f, "date") && string.CompareOrdinal(F(p, "time"), F(f, "time")) <= 0);
                Assert.True(string.CompareOrdinal(F(f, "time"), F(plan, "expiry")) <= 0);
                Assert.Equal(F(f, "level"), buy ? F(plan, "buy") : F(plan, "sell"));
                if (F(f, "kind") == "stop") Assert.Equal(F(f, "level"), F(f, "ref")); else Assert.Equal(F(f, "ref"), buy ? F(plan, "ask") : F(plan, "bid"));
                Assert.Equal(0, h.Lines("PLAN").Count(p => F(p, "date") == F(f, "date") && string.CompareOrdinal(F(p, "time"), F(f, "time")) > 0));
            }
            Assert.Equal("market", F(fills[1], "kind")); Assert.Equal("27847.2", F(fills[1], "ref")); Assert.Equal("27847.9", F(fills[1], "fill")); Assert.Equal("27840.0", F(fills[1], "level"));
            Assert.Equal("stop", F(fills[0], "kind")); Assert.Equal("27840.7", F(fills[0], "fill")); Assert.Equal("27759.3", F(fills[3], "fill")); Assert.Equal("SELL", F(fills[3], "side"));
            Assert.Equal("27904.7", F(exits[0], "exit")); Assert.Equal("27905.0", F(exits[0], "ref")); Assert.Equal("27701.5", F(exits[3], "exit")); Assert.Equal("27701.2", F(exits[3], "ref"));
            // PLAN content = what was sent
            foreach (var p in h.Lines("PLAN")) { Assert.Equal(N(p, "close") + N(p, "atr"), N(p, "buy"), 6); Assert.Equal(N(p, "close") - N(p, "atr"), N(p, "sell"), 6); Assert.Matches(@"^\d\d:\d[49]:59$", F(p, "expiry")); }
            Assert.Equal(h.Calls.Count(c => c.Contains(" place_buy")) + h.Calls.Count(c => c.Contains(" market_")), h.N("PLAN"));
            // START lines
            Assert.Equal(2, h.N("START")); Assert.Contains("recovered=none", h.Lines("START").First()); Assert.Contains("recovered=position", h.Lines("START").Last());
            foreach (var s in h.Lines("START")) { Assert.Contains("symbol=NAS100|tf=Minute5|qty=0.1|vol_units=0.1|atr_len=15|atr_mult=1|open=570|close=960|account=demo|netting=false", s); }
            Assert.True(h.Log.Count < 6 * 200, "log volume " + h.Log.Count);
            Assert.Equal(0, h.N("WARN"));
        }

        [Fact] public void S63_numbers_use_invariant_culture()
        {
            var old = CultureInfo.CurrentCulture;
            try
            {
                foreach (var c in new[] { "de-DE", "fr-FR" })
                {
                    CultureInfo.CurrentCulture = new CultureInfo(c);
                    var h = MultiDay(); Conforms(h.Log); foreach (var l in h.Log) Assert.DoesNotContain(",", l);
                }
            }
            finally { CultureInfo.CurrentCulture = old; }
        }

        [Fact] public void S66_gap_sign_convention()
        {
            Func<bool, double, double, string> run = (buy, slipIn, slipOut) =>
            {
                var h = MoneyTests.Day(); h.SlipIn = slipIn; h.SlipOut = slipOut;
                if (buy) h.Quote("2026-12-28 10:01:00", 27838.8, 27840.0); else h.Quote("2026-12-28 10:01:00", 27760.0, 27761.2);
                h.Quote("2026-12-28 15:59:00", 27910.2, 27911.4); h.Run("2026-12-28 16:00:10");
                return h.Lines("FILL").Single() + "#" + h.Lines("EXIT").Single();
            };
            var a = run(true, 0.5, 0.3).Split('#'); Assert.Equal(0.5, N(a[0], "gap_pts"), 6); Assert.Equal("27840.5", F(a[0], "fill")); Assert.Equal(0.3, N(a[1], "gap_pts"), 6); Assert.Equal("27909.9", F(a[1], "exit")); Assert.Equal("0.11", F(a[1], "gap_bp")); Assert.Equal("0.18", F(a[0], "gap_bp"));
            var b = run(true, -0.2, -0.5).Split('#'); Assert.Equal(-0.2, N(b[0], "gap_pts"), 6); Assert.Equal(-0.5, N(b[1], "gap_pts"), 6);
            var c = run(false, 0.6, 0.6).Split('#'); Assert.Equal(0.6, N(c[0], "gap_pts"), 6); Assert.Equal("27759.4", F(c[0], "fill")); Assert.Equal(0.6, N(c[1], "gap_pts"), 6); Assert.Equal("27911.4", F(c[1], "ref")); Assert.Equal("27912.0", F(c[1], "exit"));
            var d = run(false, -0.3, -0.5).Split('#'); Assert.Equal(-0.3, N(d[0], "gap_pts"), 6); Assert.Equal(-0.5, N(d[1], "gap_pts"), 6);
        }

        [Fact] public void S65_one_exit_when_timer_and_bar_event_both_try_to_close()
        {
            var h = MoneyTests.Day(D0, "09:00:00", new E5Settings { ExitLeadSeconds = 0 }); h.Quote(D0 + " 10:01:00", 27838.8, 27840.0); h.Run(D0 + " 16:00:05");
            Assert.Equal(1, h.N("EXIT")); Assert.Equal(1, h.CallsN("close")); Assert.Empty(h.OwnP);
            var g = MoneyTests.Day(); g.Quote(D0 + " 10:01:00", 27838.8, 27840.0); int n = 3; g.CloseHook = p => n-- > 0 ? "Timeout" : null; g.Run(D0 + " 16:01:00");
            Assert.Equal(1, g.N("EXIT")); Assert.Equal(3, g.N("WARN", "close_failed"));
        }
        const string D0 = "2026-12-28";

        [Fact] public void S54_log_fill_of_old_order_is_measured_against_its_own_plan()
        {
            var h = MoneyTests.Day(); h.BarFn = t => t == FHost.U(D0 + " 10:00:00") ? (27810.0, 40.0) : (27800.0, 40.0);
            h.Run(D0 + " 10:04:58");
            h.Frozen = true; h.HidePositions = true; h.SlipIn = 0.4; h.Quote(D0 + " 10:04:58", 27838.8, 27840.0); h.Run(D0 + " 10:04:59"); h.SlipIn = 0;
            h.BidV = 27800; h.AskV = 27801.2;
            h.Frozen = false; h.FillEvents = false; h.Now = FHost.U(D0 + " 10:05:00"); h.Expire(); h.BarEvent(h.Now);
            h.FillEvents = true; h.HidePositions = false;
            var p = h.Positions[0]; h.L.OnPositionOpened(new E5Position { Id = p.Id, IsBuy = true, Volume = p.Vol, EntryPrice = p.Entry, EntryTimeUtc = p.EntryTime });
            var f = h.Lines("FILL").Single();
            Assert.True(F(f, "level") == "27840.0" && Math.Abs(N(f, "gap_pts") - 0.4) < 1e-6, "fill 27840.4 of the 10:00 order (level 27840.0, filled 10:04:58) was logged as: " + f);
        }

        [Fact] public void Exit_is_not_logged_for_a_failed_close_and_adopted_position_has_no_fabricated_fill()
        {
            var h = new FHost(D0 + " 10:00:00"); h.Open(true, 0.1, 27811.0, FHost.Own); h.Start(); h.Run(D0 + " 16:00:10");
            Assert.Equal(0, h.N("FILL")); Assert.Equal(1, h.N("EXIT")); Assert.Contains("entry=27811.0", h.Lines("EXIT").Single()); Conforms(h.Log);
        }
    }
}
