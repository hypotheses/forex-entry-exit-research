// Parity with the Python backtest on real 1-minute prices (not in the repository: third-party data).
//
// Set E5_PARITY_DATA to a folder that holds, per instrument NAME (OANDA_NAS100, OANDA_SPX500):
//   NAME_m1.csv              t,o,h,l,c   (t = Unix seconds UTC, start of the minute; mid prices)
//   pytrades_NAME.csv        date,side,minute,px,ex,gross_bp,both   (the Python rule's trades with prices), or
//   trades_entry5_NAME.csv   date,side,gross_bp,long_same_time_gross,minute,...   (the committed trade list)
// The test is skipped when the variable is not set. A report is written to E5_PARITY_OUT (a folder) if set.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using cAlgo.Robots;
using Xunit;
using Xunit.Abstractions;

namespace Entry5.Tests
{
    public sealed class ParityFactAttribute : TheoryAttribute
    {
        public ParityFactAttribute()
        {
            if (string.IsNullOrEmpty(Environment.GetEnvironmentVariable("E5_PARITY_DATA")))
                Skip = "E5_PARITY_DATA is not set (folder with the 1-minute bars and the Python trade lists)";
        }
    }

    public class ParityTests
    {
        private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
        private readonly ITestOutputHelper _out;
        public ParityTests(ITestOutputHelper output) { _out = output; }

        private sealed class PyTrade { public DateTime Date; public int Side, Minute; public double Px = double.NaN, Ex = double.NaN, Bp; }

        private static M1[] LoadBars(string path)
        {
            var list = new List<M1>(4500000);
            using (var r = new StreamReader(path))
            {
                r.ReadLine();
                string line;
                while ((line = r.ReadLine()) != null)
                {
                    var p = line.Split(',');
                    var t = DateTime.SpecifyKind(DateTime.UnixEpoch.AddSeconds(long.Parse(p[0], Inv)), DateTimeKind.Utc);
                    list.Add(M1.Mid(t, double.Parse(p[1], Inv), double.Parse(p[2], Inv), double.Parse(p[3], Inv), double.Parse(p[4], Inv)));
                }
            }
            return list.ToArray();
        }

        private static List<PyTrade> LoadPy(string dir, string name)
        {
            var res = new List<PyTrade>();
            string a = Path.Combine(dir, "pytrades_" + name + ".csv"), b = Path.Combine(dir, "trades_entry5_" + name + ".csv");
            bool withPx = File.Exists(a);
            var lines = File.ReadAllLines(withPx ? a : b);
            var head = lines[0].Split(',').ToList();
            int iD = head.IndexOf("date"), iS = head.IndexOf("side"), iM = head.IndexOf("minute"), iB = head.IndexOf("gross_bp"), iP = head.IndexOf("px"), iE = head.IndexOf("ex");
            foreach (var l in lines.Skip(1))
            {
                var p = l.Split(',');
                var t = new PyTrade { Date = DateTime.ParseExact(p[iD], "yyyy-MM-dd", Inv), Side = int.Parse(p[iS], Inv), Minute = int.Parse(p[iM], Inv), Bp = double.Parse(p[iB], Inv) };
                if (withPx) { t.Px = double.Parse(p[iP], Inv); t.Ex = double.Parse(p[iE], Inv); }
                res.Add(t);
            }
            return res;
        }

        [ParityFact]
        [InlineData("OANDA_NAS100", false)]
        [InlineData("OANDA_SPX500", false)]
        [InlineData("OANDA_NAS100", true)]
        [InlineData("OANDA_SPX500", true)]
        public void Replay_matches_the_Python_backtest(string name, bool ruleCalendar)
        {
            string dir = Environment.GetEnvironmentVariable("E5_PARITY_DATA");
            var bars = LoadBars(Path.Combine(dir, name + "_m1.csv"));
            var py = LoadPy(dir, name).ToDictionary(t => t.Date);

            // session minutes per New York weekday, as in the backtest's days()
            var sessionMinutes = new Dictionary<DateTime, int>();
            foreach (var b in bars)
            {
                var ny = E5Calendar.ToNewYork(b.T);
                int m = ny.Hour * 60 + ny.Minute;
                if (m < 570 || m >= 960 || ny.DayOfWeek == DayOfWeek.Saturday || ny.DayOfWeek == DayOfWeek.Sunday) continue;
                int c;
                sessionMinutes.TryGetValue(ny.Date, out c);
                sessionMinutes[ny.Date] = c + 1;
            }

            var host = new SimHost(bars) { DigitsCfg = 6, VolMin = 1, VolStep = 1, LotSize = 1, Symbol = name };
            var settings = new E5Settings { Quantity = 1 };
            if (!ruleCalendar)   // test-only switch: trade any weekday with at least 300 session minutes of data
                settings.CalendarOverride = d => { int c; return sessionMinutes.TryGetValue(d.Date, out c) && c >= 300 ? E5DayKind.Normal : E5DayKind.Holiday; };
            host.StartLogic(settings);
            host.RunToEnd();

            var bot = new Dictionary<DateTime, SimTrade>();
            int extraSameDay = 0;
            foreach (var t in host.OwnHistory)
            {
                var d = E5Calendar.ToNewYork(t.EntryTime).Date;
                if (bot.ContainsKey(d)) extraSameDay++; else bot[d] = t;
            }

            int both = 0, sameSide = 0, sameMinute = 0, sameSideMinute = 0, exitOk = 0;
            var pxDiff = new List<double>();
            var bpDiff = new List<double>();
            var pyOnly = new List<DateTime>();
            var botOnly = bot.Keys.Where(d => !py.ContainsKey(d)).OrderBy(d => d).ToList();
            var sideMiss = new List<string>();
            var cls = new SortedDictionary<string, int>();
            Action<string> count = k => { int c; cls.TryGetValue(k, out c); cls[k] = c + 1; };
            foreach (var p in py.Values.OrderBy(t => t.Date))
            {
                SimTrade b;
                if (!bot.TryGetValue(p.Date, out b))
                {
                    pyOnly.Add(p.Date);
                    var k = E5Calendar.DayKind(p.Date);
                    count("python trade, bot none: " + (ruleCalendar && k != E5DayKind.Normal ? "own calendar says " + k + " (data has >= 300 session minutes)" : "other"));
                    continue;
                }
                both++;
                var eNy = E5Calendar.ToNewYork(b.EntryTime);
                int minute = eNy.Hour * 60 + eNy.Minute, side = b.Buy ? 1 : -1;
                bool s = side == p.Side, m = minute == p.Minute;
                if (s) sameSide++;
                if (m) sameMinute++;
                if (s && m) sameSideMinute++;
                else
                {
                    sideMiss.Add(p.Date.ToString("yyyy-MM-dd") + " py " + p.Side + "@" + p.Minute + " bot " + side + "@" + minute);
                    count("both traded, different " + (!s && !m ? "side and minute" : !s ? "side" : "minute"));
                }
                double bp = side * (b.Exit - b.Entry) / b.Entry * 1e4;
                if (s && m)
                {
                    bpDiff.Add(Math.Abs(bp - p.Bp));
                    if (!double.IsNaN(p.Px)) { pxDiff.Add(Math.Abs(b.Entry - p.Px)); if (Math.Abs(b.Exit - p.Ex) < 1e-6) exitOk++; }
                    if (Math.Abs(bp - p.Bp) > 0.01) count("same side and minute, gross result differs by more than 0.01 bp");
                }
                int exitMinute = (int)E5Calendar.ToNewYork(b.ExitTime).TimeOfDay.TotalMinutes;
                if (exitMinute != 959) count("bot exit not in minute 15:59 (" + exitMinute + ")");
            }
            foreach (var d in botOnly)
            {
                int c;
                sessionMinutes.TryGetValue(d, out c);
                count("bot trade, python none: " + (c < 300 ? "data has fewer than 300 session minutes (" + (c < 200 ? "<200" : "200-299") + "), own calendar says Normal" : "other"));
            }

            Func<List<double>, double, double> q = (l, f) => l.Count == 0 ? double.NaN : l.OrderBy(x => x).ElementAt((int)Math.Min(l.Count - 1, Math.Floor(f * l.Count)));
            int daysCompared = sessionMinutes.Count;
            int sameDayStatus = sessionMinutes.Keys.Count(d => py.ContainsKey(d) == bot.ContainsKey(d));
            var sb = new StringBuilder();
            sb.AppendLine("PARITY " + name + " calendar=" + (ruleCalendar ? "own rule (NYSE holidays, half days)" : "test switch: any weekday with >= 300 session minutes"));
            sb.AppendLine("  bars " + bars.Length + ", weekdays with session data " + daysCompared + ", python trades " + py.Count + ", bot trades " + bot.Count + ", second trades on a day " + extraSameDay);
            sb.AppendLine("  same traded/not-traded status: " + sameDayStatus + "/" + daysCompared + " = " + (100.0 * sameDayStatus / daysCompared).ToString("0.000", Inv) + " %");
            sb.AppendLine("  python-only days " + pyOnly.Count + ", bot-only days " + botOnly.Count + ", traded by both " + both);
            sb.AppendLine("  of days traded by both: same side " + (100.0 * sameSide / Math.Max(1, both)).ToString("0.000", Inv) + " %, same minute " + (100.0 * sameMinute / Math.Max(1, both)).ToString("0.000", Inv)
                + " %, same side and minute " + (100.0 * sameSideMinute / Math.Max(1, both)).ToString("0.000", Inv) + " %");
            sb.AppendLine("  entry price |bot - python|: median " + q(pxDiff, 0.5).ToString("g3", Inv) + ", max " + (pxDiff.Count > 0 ? pxDiff.Max() : double.NaN).ToString("g3", Inv) + " (n=" + pxDiff.Count + "); exit price equal on " + exitOk);
            sb.AppendLine("  gross bp |bot - python|: median " + q(bpDiff, 0.5).ToString("g3", Inv) + ", max " + (bpDiff.Count > 0 ? bpDiff.Max() : double.NaN).ToString("g3", Inv));
            foreach (var kv in cls) sb.AppendLine("  class: " + kv.Key + ": " + kv.Value);
            if (pyOnly.Count > 0) sb.AppendLine("  python-only: " + string.Join(" ", pyOnly.Take(40).Select(d => d.ToString("yyyy-MM-dd"))));
            if (botOnly.Count > 0) sb.AppendLine("  bot-only: " + string.Join(" ", botOnly.Take(40).Select(d => d.ToString("yyyy-MM-dd"))));
            if (sideMiss.Count > 0) sb.AppendLine("  side/minute differences: " + string.Join("; ", sideMiss.Take(20)));
            sb.AppendLine("  log: WARN " + host.Count("WARN") + ", SKIP " + host.Count("SKIP") + " (" + string.Join(", ", host.Lines("SKIP").GroupBy(l => l.Substring(l.LastIndexOf('=') + 1)).Select(g => g.Key + " " + g.Count())) + ")");
            foreach (var g in host.Lines("WARN").GroupBy(l => l.Split('|').First(x => x.StartsWith("code="))).Take(10)) sb.AppendLine("  warn " + g.Key + ": " + g.Count() + "  e.g. " + g.First());
            _out.WriteLine(sb.ToString());
            string outDir = Environment.GetEnvironmentVariable("E5_PARITY_OUT");
            if (!string.IsNullOrEmpty(outDir)) File.WriteAllText(Path.Combine(outDir, "parity_" + name + (ruleCalendar ? "_rule_calendar" : "_data_days") + ".txt"), sb.ToString());

            Assert.Equal(0, extraSameDay);                       // never two trades on one day
            Assert.Empty(host.Own);
            Assert.Empty(host.Orders);
            Assert.True(sameSideMinute >= 0.99 * both, "side and minute agree on " + sameSideMinute + " of " + both);
            if (!ruleCalendar)
            {
                Assert.True(sameDayStatus >= 0.999 * daysCompared, "day status agrees on " + sameDayStatus + " of " + daysCompared);
                Assert.True(q(bpDiff, 0.99) < 0.01, "gross bp differs");
            }
            else
            {
                // With the real calendar the bot also trades weekdays on which the data file has gaps (fewer than 300
                // session minutes) but the exchange was open. It must never sit out a day the backtest trades.
                Assert.Empty(pyOnly);
                Assert.All(botOnly, d => Assert.True(sessionMinutes[d] < 300, d.ToString("yyyy-MM-dd")));
            }
        }

        // Second check, against the repository's own functions (research/src/run_idx_robust.py e5_levels, days, sim) with
        // costs: bid = mid - spread/2, ask = mid + spread/2, and the backtest's slippage on entry and exit.
        // pysim_NAME.csv (date,side,minute,bp) is written by a script that imports run_idx_robust unchanged.
        [ParityFact]
        [InlineData("OANDA_NAS100", 1.0, 1.0)]     // spread in index points, pip (slippage = 0.1 pip a side, as config.py)
        [InlineData("OANDA_SPX500", 0.4, 0.1)]
        public void Replay_with_spread_and_slippage_matches_the_repository_backtest(string name, double spread, double pip)
        {
            string dir = Environment.GetEnvironmentVariable("E5_PARITY_DATA");
            string pyFile = Path.Combine(dir, "pysim_" + name + ".csv");
            Assert.True(File.Exists(pyFile), "missing " + pyFile);
            double slip = 0.1 * pip, half = spread / 2;
            var mid = LoadBars(Path.Combine(dir, name + "_m1.csv"));
            var bars = new M1[mid.Length];
            for (int i = 0; i < mid.Length; i++)       // same arithmetic as the Python side: mid - s/2 and mid + s/2
                bars[i] = new M1 { T = mid[i].T, BO = mid[i].BO - half, BH = mid[i].BH - half, BL = mid[i].BL - half, BC = mid[i].BC - half,
                    AO = mid[i].BO + half, AH = mid[i].BH + half, AL = mid[i].BL + half, AC = mid[i].BC + half };

            var py = new Dictionary<DateTime, PyTrade>();
            var lines = File.ReadAllLines(pyFile);
            var head = lines[0].Split(',').ToList();
            int iD = head.IndexOf("date"), iS = head.IndexOf("side"), iM = head.IndexOf("minute"), iB = head.IndexOf("bp");
            foreach (var l in lines.Skip(1))
            {
                var c = l.Split(',');
                var t = new PyTrade { Date = DateTime.ParseExact(c[iD], "yyyy-MM-dd", Inv), Side = int.Parse(c[iS], Inv), Minute = int.Parse(c[iM], Inv), Bp = double.Parse(c[iB], Inv) };
                py[t.Date] = t;
            }

            var sessionMinutes = new Dictionary<DateTime, int>();
            foreach (var b in bars)
            {
                var ny = E5Calendar.ToNewYork(b.T);
                int m = ny.Hour * 60 + ny.Minute;
                if (m < 570 || m >= 960 || ny.DayOfWeek == DayOfWeek.Saturday || ny.DayOfWeek == DayOfWeek.Sunday) continue;
                int n;
                sessionMinutes.TryGetValue(ny.Date, out n);
                sessionMinutes[ny.Date] = n + 1;
            }

            var host = new SimHost(bars) { DigitsCfg = 6, VolMin = 1, VolStep = 1, LotSize = 1, Symbol = name, Slippage = slip };
            host.StartLogic(new E5Settings { Quantity = 1,
                CalendarOverride = d => { int n; return sessionMinutes.TryGetValue(d.Date, out n) && n >= 300 ? E5DayKind.Normal : E5DayKind.Holiday; } });
            host.RunToEnd();

            var bot = new Dictionary<DateTime, SimTrade>();
            int extraSameDay = 0;
            foreach (var t in host.OwnHistory)
            {
                var d = E5Calendar.ToNewYork(t.EntryTime).Date;
                if (bot.ContainsKey(d)) extraSameDay++; else bot[d] = t;
            }
            int same = 0, pyOnly = 0, market = host.Count("FILL", "kind=market"), diffSide = 0, diffMinute = 0, over = 0;
            var bpDiff = new List<double>();
            var notes = new List<string>();
            foreach (var p in py.Values.OrderBy(t => t.Date))
            {
                SimTrade b;
                if (!bot.TryGetValue(p.Date, out b)) { pyOnly++; notes.Add(p.Date.ToString("yyyy-MM-dd") + " python only"); continue; }
                var eNy = E5Calendar.ToNewYork(b.EntryTime);
                int minute = eNy.Hour * 60 + eNy.Minute, side = b.Buy ? 1 : -1;
                if (side != p.Side) diffSide++;
                if (minute != p.Minute) diffMinute++;
                if (side != p.Side || minute != p.Minute) { notes.Add(p.Date.ToString("yyyy-MM-dd") + " py " + p.Side + "@" + p.Minute + " bot " + side + "@" + minute); continue; }
                same++;
                double bp = side * (b.Exit - b.Entry) / b.Entry * 1e4;      // entry and exit already carry spread and slippage
                double dd = Math.Abs(bp - p.Bp);
                bpDiff.Add(dd);
                if (dd > 0.05) { over++; notes.Add(p.Date.ToString("yyyy-MM-dd") + " bp py " + p.Bp.ToString("0.0000", Inv) + " bot " + bp.ToString("0.0000", Inv)); }
            }
            int botOnly = bot.Keys.Count(d => !py.ContainsKey(d));
            bpDiff.Sort();
            var sb = new StringBuilder();
            sb.AppendLine("PARITY-WITH-COSTS " + name + " spread " + spread.ToString(Inv) + " slippage/side " + slip.ToString("0.###", Inv) + " (repo run_idx_robust.sim, unchanged)");
            sb.AppendLine("  repo sim trades " + py.Count + ", bot trades " + bot.Count + ", second trades on a day " + extraSameDay + ", python-only days " + pyOnly + ", bot-only days " + botOnly);
            sb.AppendLine("  same day, side and minute: " + same + " (" + (100.0 * same / Math.Max(1, py.Count)).ToString("0.000", Inv) + " %); different side " + diffSide + ", different minute " + diffMinute);
            sb.AppendLine("  |net bp bot - python|: median " + (bpDiff.Count > 0 ? bpDiff[bpDiff.Count / 2] : double.NaN).ToString("g3", Inv) + ", max " + (bpDiff.Count > 0 ? bpDiff[bpDiff.Count - 1] : double.NaN).ToString("g3", Inv) + ", above 0.05 bp: " + over);
            sb.AppendLine("  bot entries: market (gap through the level at the bar open) " + market + ", stop " + host.Count("FILL", "kind=stop") + "; WARN " + host.Count("WARN"));
            if (notes.Count > 0) sb.AppendLine("  differences: " + string.Join("; ", notes.Take(30)));
            _out.WriteLine(sb.ToString());
            string outDir = Environment.GetEnvironmentVariable("E5_PARITY_OUT");
            if (!string.IsNullOrEmpty(outDir)) File.WriteAllText(Path.Combine(outDir, "parity_costs_" + name + ".txt"), sb.ToString());

            Assert.Equal(0, extraSameDay);
            Assert.Empty(host.Own);
            Assert.Empty(host.Orders);
            Assert.Equal(0, pyOnly);
            Assert.Equal(0, botOnly);
            Assert.True(same >= 0.99 * py.Count, "day, side and minute agree on " + same + " of " + py.Count);
            Assert.Equal(0, over);       // net result within 0.05 bp on every reproduced trade
        }
    }
}
