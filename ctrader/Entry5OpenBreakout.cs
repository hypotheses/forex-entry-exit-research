// Entry #5 (ATR-based breakout) for US index CFDs, for DEMO testing of fills.
//
// Rule, as backtested on 5-minute bars (research/src/run_idx_robust.py: e5_levels, days, sim):
//   * At the open of every 5-minute bar from 09:30 New York, place a buy stop one ATR(15, Wilder) above the
//     close of the bar that has just completed and a sell stop one ATR below it.
//   * The orders live for that bar only (server-side expiry at the bar's end), then are replaced.
//     The last pair goes in at 15:50 and expires at 15:54:59.
//   * If price is already through a level when the bar opens, enter at market instead.
//   * The first fill is the day's only trade. No stop loss and no target.
//   * The position is closed just before 16:00 New York. NYSE holidays and 13:00 half days are not traded.
//
// Layout of this file (one file, so it can be pasted into cTrader Automate):
//   IEntry5Host   what the logic needs from the platform, and nothing else
//   E5Calendar    New York time from UTC and the NYSE holiday / early-close rules (no time-zone database)
//   Entry5Logic   every decision and all state; plain C#, no cTrader types; tested in ctrader/tests
//   Entry5OpenBreakout   the cBot: a thin adapter from cTrader to IEntry5Host
//
// Status: compiles with 0 warnings against cTrader.Automate 1.0.21 and the logic is covered by the tests in
// ctrader/tests (simulated broker, including a replay of 15 years of 1-minute prices against the Python
// backtest). It has NOT been run against a real cTrader server. What is assumed about the real API is listed
// in ctrader/README.md under "Assumed, to confirm on demo". Run it on a demo account first.
// Log line format: ctrader/LOGFORMAT.md.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using cAlgo.API;
using cAlgo.API.Indicators;
using cAlgo.API.Internals;

namespace cAlgo.Robots
{
    // ------------------------------------------------------------------------------------------------------
    // Plain data passed between the host and the logic
    // ------------------------------------------------------------------------------------------------------
    public sealed class E5Position
    {
        public long Id;
        public bool IsBuy;
        public double Volume;
        public double EntryPrice;
        public DateTime EntryTimeUtc;
        public double NetProfit;
    }

    public sealed class E5Order
    {
        public long Id;
        public bool IsBuy;
        public double Volume;
        public double Price;
        public DateTime? ExpiryUtc;
    }

    public sealed class E5ClosedTrade
    {
        public long PositionId;
        public bool IsBuy;
        public DateTime EntryTimeUtc;
        public DateTime CloseTimeUtc;
        public double EntryPrice;
        public double ClosePrice;
        public double NetProfit;
    }

    public sealed class E5Result
    {
        public bool Ok;
        public string Error;
        public E5Position Position;   // market order: the position opened, if the platform returned it
        public double Price;          // close: the closing price
        public double NetProfit;      // close: net result in account currency
    }

    /// <summary>Everything the logic needs from the platform. "Own" = this bot's label on this symbol.</summary>
    public interface IEntry5Host
    {
        DateTime UtcNow { get; }
        DateTime BarOpenTimeUtc { get; }          // open time of the bar that has just opened
        DateTime LastBarOpenTimeUtc { get; }      // the last completed bar
        double LastBarClose { get; }
        double LastBarAtr { get; }
        bool IsFiveMinuteChart { get; }
        string TimeFrameName { get; }
        double Bid { get; }
        double Ask { get; }
        double Spread { get; }
        string SymbolName { get; }
        int Digits { get; }
        double VolumeMin { get; }
        double VolumeStep { get; }
        double QuantityToVolume(double lots);
        bool IsLiveAccount { get; }
        bool IsNettingAccount { get; }
        string AccountCurrency { get; }
        E5Result PlaceStopOrder(bool buy, double volume, double price, DateTime expiryUtc);
        E5Result MarketOrder(bool buy, double volume);
        E5Result CancelPendingOrder(long orderId);
        E5Result ClosePosition(long positionId);
        IList<E5Position> OwnPositions();
        IList<E5Order> OwnPendingOrders();
        IList<E5ClosedTrade> OwnClosedTrades(DateTime newYorkDate);   // trades ENTERED on that New York date
        int ForeignPositionsOnSymbol();           // positions on this symbol that are not this bot's
        bool MarketIsOpen { get; }
        TimeSpan TimeTillMarketClose { get; }
        void Print(string line);
    }

    public enum E5DayKind { Normal = 0, Holiday = 1, HalfDay = 2, Weekend = 3 }

    public sealed class E5Settings
    {
        public double Quantity = 0.1;
        public int AtrLength = 15;
        public double AtrMultiple = 1.0;
        public int OpenMinute = 570;
        public int CloseMinute = 960;
        public int ExitLeadSeconds = 10;          // send the closing order this many seconds before CloseMinute
        public bool ClosePositionOnStop = true;   // user stops the bot with a position open: close it
        public bool AllowLiveAccount = false;
        public bool AllowLateStart = false;       // started after 09:30 with no trade yet: may it still enter today?
        public Func<DateTime, E5DayKind> CalendarOverride;   // tests only; the cBot never sets it
    }

    // ------------------------------------------------------------------------------------------------------
    // New York time and the NYSE calendar, by rule. No TimeZoneInfo: it may be unavailable in cTrader Cloud.
    // ------------------------------------------------------------------------------------------------------
    public static class E5Calendar
    {
        public const int EarlyCloseMinute = 13 * 60;
        public const int FirstYear = 2005, LastYear = 2030;   // range the one-off closures were checked for

        /// <summary>US daylight time: second Sunday of March 07:00 UTC to first Sunday of November 06:00 UTC
        /// (2007 on); first Sunday of April to last Sunday of October before that.</summary>
        public static bool IsUsDaylightTime(DateTime utc)
        {
            int y = utc.Year;
            DateTime start, end;
            if (y >= 2007)
            {
                start = NthWeekday(y, 3, DayOfWeek.Sunday, 2).AddHours(7);
                end = NthWeekday(y, 11, DayOfWeek.Sunday, 1).AddHours(6);
            }
            else
            {
                start = NthWeekday(y, 4, DayOfWeek.Sunday, 1).AddHours(7);
                end = LastWeekday(y, 10, DayOfWeek.Sunday).AddHours(6);
            }
            return utc >= start && utc < end;
        }

        public static DateTime ToNewYork(DateTime utc)
        {
            return DateTime.SpecifyKind(utc.AddHours(IsUsDaylightTime(utc) ? -4 : -5), DateTimeKind.Unspecified);
        }

        /// <summary>New York wall time to UTC (not meaningful inside the two changeover hours at 02:00).</summary>
        public static DateTime ToUtc(DateTime newYork)
        {
            var guess = DateTime.SpecifyKind(newYork.AddHours(4), DateTimeKind.Utc);
            return IsUsDaylightTime(guess) ? guess : DateTime.SpecifyKind(newYork.AddHours(5), DateTimeKind.Utc);
        }

        public static DateTime NthWeekday(int year, int month, DayOfWeek dow, int n)
        {
            var d = new DateTime(year, month, 1);
            int shift = ((int)dow - (int)d.DayOfWeek + 7) % 7;
            return d.AddDays(shift + 7 * (n - 1));
        }

        public static DateTime LastWeekday(int year, int month, DayOfWeek dow)
        {
            var d = new DateTime(year, month, DateTime.DaysInMonth(year, month));
            int shift = ((int)d.DayOfWeek - (int)dow + 7) % 7;
            return d.AddDays(-shift);
        }

        /// <summary>Easter Sunday, Gregorian calendar (anonymous algorithm).</summary>
        public static DateTime EasterSunday(int year)
        {
            int a = year % 19, b = year / 100, c = year % 100, d = b / 4, e = b % 4;
            int f = (b + 8) / 25, g = (b - f + 1) / 3, h = (19 * a + b - d - g + 15) % 30;
            int i = c / 4, k = c % 4, l = (32 + 2 * e + 2 * i - h - k) % 7, m = (a + 11 * h + 22 * l) / 451;
            int month = (h + l - 7 * m + 114) / 31, day = (h + l - 7 * m + 114) % 31 + 1;
            return new DateTime(year, month, day);
        }

        // Saturday holidays are kept on Friday, Sunday holidays on Monday.
        private static DateTime Observed(DateTime d)
        {
            if (d.DayOfWeek == DayOfWeek.Saturday) return d.AddDays(-1);
            if (d.DayOfWeek == DayOfWeek.Sunday) return d.AddDays(1);
            return d;
        }

        // Unscheduled full closures inside FirstYear..LastYear known when this was written.
        private static readonly DateTime[] OneOffClosures =
        {
            new DateTime(2007, 1, 2),    // mourning, President Ford
            new DateTime(2012, 10, 29),  // hurricane Sandy
            new DateTime(2012, 10, 30),
            new DateTime(2018, 12, 5),   // mourning, President G.H.W. Bush
            new DateTime(2025, 1, 9),    // mourning, President Carter
        };

        // Early closes that do not follow the rules below.
        private static readonly DateTime[] OneOffEarlyCloses =
        {
            new DateTime(2026, 7, 2),    // Thursday before Independence Day kept on Friday 3 July 2026
        };

        public static bool IsFullHoliday(DateTime date)
        {
            var d = date.Date;
            int y = d.Year;
            var newYear = new DateTime(y, 1, 1);
            // New Year's Day on a Saturday is not kept on the Friday before (that is 31 December).
            if (newYear.DayOfWeek == DayOfWeek.Sunday) newYear = newYear.AddDays(1);
            if (d == newYear && newYear.DayOfWeek != DayOfWeek.Saturday) return true;
            if (d == NthWeekday(y, 1, DayOfWeek.Monday, 3)) return true;             // Martin Luther King
            if (d == NthWeekday(y, 2, DayOfWeek.Monday, 3)) return true;             // Presidents' Day
            if (d == EasterSunday(y).AddDays(-2)) return true;                       // Good Friday
            if (d == LastWeekday(y, 5, DayOfWeek.Monday)) return true;               // Memorial Day
            if (y >= 2022 && d == Observed(new DateTime(y, 6, 19))) return true;     // Juneteenth
            if (d == Observed(new DateTime(y, 7, 4))) return true;                   // Independence Day
            if (d == NthWeekday(y, 9, DayOfWeek.Monday, 1)) return true;             // Labor Day
            if (d == NthWeekday(y, 11, DayOfWeek.Thursday, 4)) return true;          // Thanksgiving
            if (d == Observed(new DateTime(y, 12, 25))) return true;                 // Christmas
            return Array.IndexOf(OneOffClosures, d) >= 0;
        }

        /// <summary>13:00 New York close: the Friday after Thanksgiving, 24 December and 3 July when they fall
        /// on Monday to Thursday (on a Friday they are the holiday itself, kept a day early).</summary>
        public static bool IsEarlyClose(DateTime date)
        {
            var d = date.Date;
            if (d.DayOfWeek == DayOfWeek.Saturday || d.DayOfWeek == DayOfWeek.Sunday || IsFullHoliday(d)) return false;
            int y = d.Year;
            if (d == NthWeekday(y, 11, DayOfWeek.Thursday, 4).AddDays(1)) return true;
            bool monToThu = d.DayOfWeek >= DayOfWeek.Monday && d.DayOfWeek <= DayOfWeek.Thursday;
            if (monToThu && d.Month == 12 && d.Day == 24) return true;
            if (monToThu && d.Month == 7 && d.Day == 3) return true;
            return Array.IndexOf(OneOffEarlyCloses, d) >= 0;
        }

        public static E5DayKind DayKind(DateTime newYorkDate)
        {
            var d = newYorkDate.Date;
            if (d.DayOfWeek == DayOfWeek.Saturday || d.DayOfWeek == DayOfWeek.Sunday) return E5DayKind.Weekend;
            if (IsFullHoliday(d)) return E5DayKind.Holiday;
            return IsEarlyClose(d) ? E5DayKind.HalfDay : E5DayKind.Normal;
        }
    }

    // ------------------------------------------------------------------------------------------------------
    // All decisions. Durable facts (is there a position, was there a trade today, are orders resting) are
    // always read from the broker through the host; the fields below only cache or add to that.
    // ------------------------------------------------------------------------------------------------------
    public sealed class Entry5Logic
    {
        public const int BarMinutes = 5;
        public const int LastEntryGapMinutes = 5;      // no entry in the last 5 minutes of the session (backtest: CLOSE - 5)
        private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

        private sealed class Plan
        {
            public DateTime Day, SentUtc, ExpiryUtc;
            public double Buy, Sell, Volume;
            public bool Aborted;
            public bool MarketSent, MarketIsBuy, MarketUsed;
            public double MarketRef;
        }

        private readonly IEntry5Host _h;
        private readonly E5Settings _s;
        private Plan _plan;                                               // the newest plan
        private readonly List<Plan> _plans = new List<Plan>();            // the last few plans, oldest first
        private DateTime _lastBarHandled = DateTime.MinValue;
        private DateTime _tradedDate = DateTime.MinValue;    // New York date on which this instance saw an entry
        private DateTime _noEntryDate = DateTime.MinValue;   // New York date with entries blocked (late start)
        private string _disabled;                            // reason entries are switched off for good, or null
        private readonly HashSet<long> _seen = new HashSet<long>();       // positions whose fill is accounted for
        private readonly HashSet<long> _closedByUs = new HashSet<long>();
        private readonly HashSet<long> _fault = new HashSet<long>();      // filled outside the entry window
        private readonly HashSet<long> _tracked = new HashSet<long>();    // positions seen open on the last check
        private readonly Dictionary<long, int> _closeFails = new Dictionary<long, int>();
        private readonly Dictionary<long, DateTime> _closeFirstFail = new Dictionary<long, DateTime>();
        private readonly Dictionary<long, DateTime> _closeLastTry = new Dictionary<long, DateTime>();
        private readonly Dictionary<long, DateTime> _closeLastWarn = new Dictionary<long, DateTime>();
        private readonly HashSet<string> _skips = new HashSet<string>();
        private readonly Dictionary<string, DateTime> _warned = new Dictionary<string, DateTime>();

        public Entry5Logic(IEntry5Host host, E5Settings settings)
        {
            _h = host;
            _s = settings ?? new E5Settings();
        }

        // ---------------------------------------------------------------- events
        public void OnStart() { Guarded("OnStart", StartCore); }
        public void OnBar() { Guarded("OnBar", BarCore); }
        public void OnTimer() { Guarded("OnTimer", Manage); }
        public void OnPositionOpened(E5Position p) { Guarded("OnPositionOpened", () => { if (p != null) RegisterFill(p); Manage(); }); }
        public void OnStop() { Guarded("OnStop", StopCore); }

        private void Guarded(string where, Action a)
        {
            // An exception that escapes would stop the cBot and leave a position without its 16:00 exit.
            try { a(); }
            catch (Exception ex)
            {
                try { Warn("exception", where + ": " + ex.GetType().Name + ": " + ex.Message); }
                catch { }
            }
        }

        // ---------------------------------------------------------------- start
        private void StartCore()
        {
            var now = _h.UtcNow;
            var ny = E5Calendar.ToNewYork(now);
            double vol = ComputeVolume();

            var orphans = _h.OwnPendingOrders();
            var pos = _h.OwnPositions();
            string recovered = "none";
            bool todaysTrade = _h.OwnClosedTrades(ny.Date).Count > 0;
            if (pos.Count > 0)
            {
                recovered = "position";
                foreach (var p in pos)
                {
                    _seen.Add(p.Id);      // its FILL line belongs to the run that opened it
                    _tracked.Add(p.Id);
                    var d = E5Calendar.ToNewYork(p.EntryTimeUtc).Date;
                    if (d > _tradedDate) _tradedDate = d;
                    if (d == ny.Date) todaysTrade = true;
                }
            }
            else if (todaysTrade)
                recovered = "traded";

            Log(() => "E5|START|v1|symbol=" + _h.SymbolName + "|tf=" + _h.TimeFrameName + "|qty=" + Num(_s.Quantity)
                + "|vol_units=" + Num(vol) + "|atr_len=" + _s.AtrLength.ToString(Inv) + "|atr_mult=" + Num(_s.AtrMultiple)
                + "|open=" + _s.OpenMinute.ToString(Inv) + "|close=" + _s.CloseMinute.ToString(Inv)
                + "|account=" + (_h.IsLiveAccount ? "live" : "demo") + "|netting=" + (_h.IsNettingAccount ? "true" : "false")
                + "|recovered=" + recovered);

            foreach (var o in orphans)
                CancelOrder(o, "orphan_order_cancelled", "found at start");

            if (!_h.IsFiveMinuteChart)
                Disable("wrong_timeframe", "chart is " + _h.TimeFrameName + " but the rule needs 5-minute bars; no entries will be made");
            if (_h.IsLiveAccount && !_s.AllowLiveAccount)
                Disable("live_account", "this is a live account and the parameter that allows it is off; no entries will be made");
            if (_s.OpenMinute < 0 || _s.CloseMinute > 1440 || _s.CloseMinute - _s.OpenMinute < BarMinutes + LastEntryGapMinutes
                || _s.OpenMinute % BarMinutes != 0 || _s.AtrLength < 2 || !(_s.AtrMultiple > 0) || !(_s.Quantity > 0))
                Disable("bad_parameters", "session minutes, ATR settings or quantity are not usable; no entries will be made");
            if (vol < _h.VolumeMin || vol <= 0)
                Warn("volume_below_min", "quantity " + Num(_s.Quantity) + " gives " + Num(vol) + " units; minimum is " + Num(_h.VolumeMin));

            // Late start: after the open with no trade of today's on the books (a stale position from an earlier day
            // does not count), the bot cannot know what the earlier bars would have done.
            int sec = (int)ny.TimeOfDay.TotalSeconds;
            if (!todaysTrade && DayKindOf(ny.Date) == E5DayKind.Normal && sec >= _s.OpenMinute * 60 && sec < _s.CloseMinute * 60)
            {
                if (_s.AllowLateStart)
                    Warn("late_start", "started at " + ny.ToString("HH:mm:ss", Inv) + " after the session open; entries allowed by parameter");
                else
                {
                    _noEntryDate = ny.Date;
                    Warn("late_start", "started at " + ny.ToString("HH:mm:ss", Inv) + " after the session open; no entry today");
                }
            }
            Manage();   // a position left over from an earlier day or past the exit time is closed now
        }

        private void Disable(string code, string detail)
        {
            if (_disabled == null) _disabled = code;
            Warn(code, detail);
        }

        // ---------------------------------------------------------------- a new bar has opened
        private void BarCore()
        {
            var now = _h.UtcNow;
            var barOpen = _h.BarOpenTimeUtc;
            if (barOpen == _lastBarHandled) return;       // a repeated event for a bar already handled does nothing
            _lastBarHandled = barOpen;

            // Orders of the bar before should have expired at the server. Cancel whatever is left anyway.
            foreach (var o in _h.OwnPendingOrders())
            {
                string why = null;
                if (!o.ExpiryUtc.HasValue) why = "no expiry";
                else if (_plan == null || Math.Abs((o.ExpiryUtc.Value - _plan.ExpiryUtc).TotalSeconds) > 1.5) why = "not from this bot's last plan (second instance?)";
                else if (o.ExpiryUtc.Value <= now.AddSeconds(-1)) why = "past its expiry: server-side expiry not enforced?";
                CancelOrder(o, why != null ? "orphan_order_cancelled" : null, why);
            }
            Manage();

            var bny = E5Calendar.ToNewYork(barOpen);
            var day = bny.Date;
            int bm = bny.Hour * 60 + bny.Minute;
            if (bny.DayOfWeek == DayOfWeek.Saturday || bny.DayOfWeek == DayOfWeek.Sunday) return;
            // The session test is on the bar's own open time. Last entry bar opens at CloseMinute - 10 (15:50).
            if (bm < _s.OpenMinute || bm + BarMinutes > _s.CloseMinute - LastEntryGapMinutes) return;
            if (_disabled != null || _noEntryDate == day) return;

            // Server-side expiry one second before the bar ends: the last pair (15:50 bar) is gone before 15:55:00.
            var expiry = barOpen.AddMinutes(BarMinutes).AddSeconds(-1);
            string barName = bny.ToString("HH:mm", Inv);
            if (bm % BarMinutes != 0 || now < barOpen.AddSeconds(-1) || now > expiry.AddSeconds(-3))
            {
                Warn("late_bar", "bar " + barName + " reported at " + E5Calendar.ToNewYork(now).ToString("HH:mm:ss", Inv) + "; no orders for it");
                return;
            }

            // One trade a day, from the broker's books first.
            if (_h.OwnPositions().Count > 0) return;
            if (_tradedDate == day) return;
            if (_h.OwnClosedTrades(day).Count > 0)
            {
                _tradedDate = day;
                Skip(day, "already_traded");
                return;
            }
            if (_h.OwnPendingOrders().Count > 0)
            {
                Warn("cancel_failed", "own pending orders still present; no new orders this bar");
                return;
            }

            // Whole-day decisions (SKIP; no entry for the rest of the day): own calendar first, then the broker's
            // schedule as a second guard, then the volume.
            var kind = DayKindOf(day);
            if (kind == E5DayKind.Holiday) { Skip(day, "holiday"); return; }
            if (kind == E5DayKind.HalfDay) { Skip(day, "half_day"); return; }
            // Conditions of this bar only (WARN; the next bar tries again, as the backtest does).
            if (!_h.MarketIsOpen) { Warn("market_closed", "broker reports the market closed at a bar open; no orders this bar"); return; }
            var sessionCloseUtc = barOpen.AddMinutes(_s.CloseMinute - bm);
            var ttc = _h.TimeTillMarketClose;
            if (now + ttc < sessionCloseUtc.AddSeconds(-1))
            {
                if (Skip(day, "half_day"))
                    Warn("broker_early_close", "broker says the market closes in " + ((int)ttc.TotalMinutes).ToString(Inv) + " min, before the session end");
                return;
            }
            double vol = ComputeVolume();
            if (vol < _h.VolumeMin || vol <= 0) { Skip(day, "volume_below_min"); return; }
            if (_h.IsNettingAccount && _h.ForeignPositionsOnSymbol() > 0)
            {
                Warn("foreign_position", "netting account with another position on this symbol; an entry would merge with it; no orders");
                return;
            }

            double atr = _h.LastBarAtr, close = _h.LastBarClose;
            var lastOpen = _h.LastBarOpenTimeUtc;
            int dg = _h.Digits;
            // Buy level rounded up and sell level rounded down to the price grid: for prices on the grid
            // "ask >= level" is then true exactly when it is true for the unrounded level.
            double buy = RoundUp(close + _s.AtrMultiple * atr, dg), sell = RoundDown(close - _s.AtrMultiple * atr, dg);
            if (double.IsNaN(atr) || double.IsInfinity(atr) || atr <= 0 || double.IsNaN(close) || close <= 0 || lastOpen >= barOpen || !(buy > sell))
            {
                Warn("no_atr", "no usable ATR or close for the last completed bar; no orders this bar");
                return;
            }
            double bid = _h.Bid, ask = _h.Ask;
            if (double.IsNaN(bid) || double.IsNaN(ask) || bid <= 0 || ask <= 0 || ask < bid)
            {
                Warn("bad_quote", "bid or ask missing, zero or crossed at a bar open; no orders this bar");
                return;
            }
            if (lastOpen != barOpen.AddMinutes(-BarMinutes))
                Warn("stale_bar", "last completed bar opened at " + E5Calendar.ToNewYork(lastOpen).ToString("yyyy-MM-dd HH:mm", Inv)
                    + ", not just before the " + barName + " bar; orders placed from it, as the backtest does", true);

            var nyNow = E5Calendar.ToNewYork(now);
            var plan = new Plan { Day = day, SentUtc = now, ExpiryUtc = expiry, Buy = buy, Sell = sell, Volume = vol };
            _plan = plan;
            _plans.Add(plan);
            if (_plans.Count > 8) _plans.RemoveAt(0);
            Log(() => "E5|PLAN|v1|date=" + D(nyNow) + "|time=" + T(nyNow) + "|symbol=" + _h.SymbolName + "|close=" + Px(close) + "|atr=" + Pts(atr)
                + "|buy=" + Px(buy) + "|sell=" + Px(sell) + "|bid=" + Px(bid) + "|ask=" + Px(ask)
                + "|expiry=" + T(E5Calendar.ToNewYork(expiry)));

            try
            {
                bool buyThrough = ask >= buy, sellThrough = bid <= sell;
                if (buyThrough && sellThrough)
                {
                    // Both levels already passed at the open (spread wider than two ATR): the level nearer the open,
                    // buy on a tie, exactly as run_idx_robust.sim decides.
                    if (Math.Abs(buy - ask) <= Math.Abs(bid - sell)) SendMarket(plan, true, vol, ask, day);
                    else SendMarket(plan, false, vol, bid, day);
                    return;
                }
                if (buyThrough) { SendMarket(plan, true, vol, ask, day); return; }
                if (sellThrough) { SendMarket(plan, false, vol, bid, day); return; }

                var r1 = _h.PlaceStopOrder(true, vol, buy, expiry);
                if (r1 == null || !r1.Ok)
                {
                    plan.Aborted = true;
                    Warn("order_rejected", "buy stop " + Px(buy) + ": " + Err(r1) + "; no orders this bar");
                    CancelAllOwn("after a rejected order");
                    return;
                }
                var r2 = _h.PlaceStopOrder(false, vol, sell, expiry);
                if (r2 == null || !r2.Ok)
                {
                    plan.Aborted = true;      // never leave a one-sided bracket
                    Warn("order_rejected", "sell stop " + Px(sell) + ": " + Err(r2) + "; buy stop cancelled");
                    CancelAllOwn("after a rejected order");
                }
            }
            catch (Exception ex)
            {
                // The platform threw instead of returning an error: a lone stop must not stay.
                plan.Aborted = true;
                CancelAllOwn("after a failed placement");
                Warn("order_rejected", "placing orders for the " + barName + " bar threw " + ex.GetType().Name + ": " + ex.Message + "; own orders cancelled", true);
            }
        }

        private void SendMarket(Plan plan, bool isBuy, double vol, double refPrice, DateTime day)
        {
            plan.MarketSent = true;
            plan.MarketIsBuy = isBuy;
            plan.MarketRef = refPrice;
            var r = _h.MarketOrder(isBuy, vol);
            if (r == null || !r.Ok)
            {
                // The order may still have reached the server (timeout): the timer picks up any position.
                Warn("order_rejected", "market " + (isBuy ? "buy" : "sell") + ": " + Err(r));
                return;
            }
            _tradedDate = day;
            if (r.Position != null) RegisterFill(r.Position, plan);
        }

        // ---------------------------------------------------------------- a position of ours exists
        /// <summary>The plan a fill belongs to: the newest plan sent at or before the entry time, if the fill fits it.
        /// Never a plan sent after the entry. Null if the fill cannot be attributed.</summary>
        private Plan PlanFor(E5Position p)
        {
            for (int i = _plans.Count - 1; i >= 0; i--)
            {
                var pl = _plans[i];
                if (pl.SentUtc > p.EntryTimeUtc) continue;
                if (pl.MarketSent)
                    return !pl.MarketUsed && pl.MarketIsBuy == p.IsBuy && p.EntryTimeUtc <= pl.SentUtc.AddSeconds(60) ? pl : null;
                return !pl.Aborted && p.EntryTimeUtc <= pl.ExpiryUtc.AddSeconds(2) ? pl : null;
            }
            return null;
        }

        private void RegisterFill(E5Position p, Plan known = null)
        {
            if (!_seen.Add(p.Id)) return;
            _tracked.Add(p.Id);
            // The action first: one trade a day, so the other side goes now. Logging comes after and cannot prevent it.
            CancelAllOwn("one trade a day: other side removed");

            var eNy = E5Calendar.ToNewYork(p.EntryTimeUtc);
            if (eNy.Date > _tradedDate) _tradedDate = eNy.Date;
            int entrySec = (int)eNy.TimeOfDay.TotalSeconds;
            bool outside = entrySec >= (_s.CloseMinute - LastEntryGapMinutes) * 60 || entrySec < _s.OpenMinute * 60;
            if (outside) _fault.Add(p.Id);     // a fill outside the entry window breaks the rule: get out at once

            var pl = known ?? PlanFor(p);
            if (pl != null && pl.MarketSent) pl.MarketUsed = true;
            Log(() =>
            {
                string kind = "", level = "", refS = "", gapPts = "", gapBp = "";
                if (pl != null)
                {
                    kind = pl.MarketSent ? "market" : "stop";
                    double lv = p.IsBuy ? pl.Buy : pl.Sell, refPrice = pl.MarketSent ? pl.MarketRef : lv;
                    double gap = p.IsBuy ? p.EntryPrice - refPrice : refPrice - p.EntryPrice;
                    level = Px(lv);
                    refS = Px(refPrice);
                    gapPts = Pts(gap);
                    gapBp = (gap / p.EntryPrice * 1e4).ToString("0.00", Inv);
                }
                return "E5|FILL|v1|date=" + D(eNy) + "|time=" + T(eNy) + "|symbol=" + _h.SymbolName + "|side=" + (p.IsBuy ? "BUY" : "SELL")
                    + "|kind=" + kind + "|level=" + level + "|ref=" + refS + "|fill=" + Px(p.EntryPrice) + "|gap_pts=" + gapPts
                    + "|gap_bp=" + gapBp + "|spread_pts=" + Px(_h.Spread) + "|vol_units=" + Num(p.Volume);
            });
            if (outside)
                Warn("late_fill", "position " + p.Id.ToString(Inv) + " filled at " + T(eNy) + ", outside the entry window; closing it", true);
            if (pl != null && p.Volume < pl.Volume - 1e-9)
                Warn("partial_fill", "filled " + Num(p.Volume) + " of " + Num(pl.Volume) + " units; the rest is cancelled");
        }

        // ---------------------------------------------------------------- every second
        private void Manage()
        {
            var now = _h.UtcNow;
            var ny = E5Calendar.ToNewYork(now);
            var pos = _h.OwnPositions();

            for (int i = 0; i < pos.Count; i++)
                if (!_seen.Contains(pos[i].Id)) RegisterFill(pos[i]);    // opened while no event reached us

            if (_tracked.Count > 0)
            {
                foreach (var id in _tracked.ToArray())
                {
                    bool open = false;
                    for (int i = 0; i < pos.Count; i++) if (pos[i].Id == id) open = true;
                    if (open) continue;
                    _tracked.Remove(id);
                    if (!_closedByUs.Contains(id))
                        Warn("closed_externally", "position " + id.ToString(Inv) + " is gone and this bot did not close it (manual close, stop-out or netting)");
                }
            }

            // Pending orders that should not be there: with a position open, past expiry, or not of the current plan.
            var orders = _h.OwnPendingOrders();
            for (int i = 0; i < orders.Count; i++)
            {
                var o = orders[i];
                string why = null;
                if (pos.Count > 0) why = "position open";
                else if (!o.ExpiryUtc.HasValue) why = "no expiry";
                else if (o.ExpiryUtc.Value < now.AddSeconds(-2)) why = "past its expiry: server-side expiry not enforced?";
                else if (_plan == null || _plan.Aborted || Math.Abs((o.ExpiryUtc.Value - _plan.ExpiryUtc).TotalSeconds) > 1.5)
                    why = "not from this bot's current plan (second instance?)";
                if (why != null) CancelOrder(o, "orphan_order_cancelled", why);
            }
            if (pos.Count == 0) return;

            // Opposite positions (both stops filled on a hedging account, or two instances): keep the first.
            if (pos.Count > 1)
            {
                var first = pos[0];
                for (int i = 1; i < pos.Count; i++) if (pos[i].EntryTimeUtc < first.EntryTimeUtc) first = pos[i];
                for (int i = 0; i < pos.Count; i++)
                {
                    var p = pos[i];
                    if (p.Id == first.Id || p.IsBuy == first.IsBuy || _closedByUs.Contains(p.Id)) continue;
                    Warn("both_filled", "second position " + p.Id.ToString(Inv) + " (" + (p.IsBuy ? "BUY" : "SELL") + ") opened against the first; closing it");
                    TryClose(p, "both_filled", now, ny);
                }
            }

            for (int i = 0; i < pos.Count; i++)
            {
                if (_closedByUs.Contains(pos[i].Id)) continue;
                string reason = _fault.Contains(pos[i].Id) ? "late_fill" : ExitReason(pos[i], ny);
                if (reason != null) TryClose(pos[i], reason, now, ny);
            }
        }

        private string ExitReason(E5Position p, DateTime ny)
        {
            var eNy = E5Calendar.ToNewYork(p.EntryTimeUtc);
            if (eNy.Date < ny.Date) return "stale";
            int closeMin = _s.CloseMinute;
            string reason = "session";
            var kind = DayKindOf(ny.Date);
            if (kind == E5DayKind.HalfDay && E5Calendar.EarlyCloseMinute < closeMin) { closeMin = E5Calendar.EarlyCloseMinute; reason = "early_close"; }
            else if (kind == E5DayKind.Holiday || kind == E5DayKind.Weekend) { closeMin = 0; reason = "early_close"; }
            int sec = (int)ny.TimeOfDay.TotalSeconds;
            if (sec >= closeMin * 60 - _s.ExitLeadSeconds) return reason;
            // Second guard: the broker says the market is about to close.
            if (_h.MarketIsOpen && _h.TimeTillMarketClose <= TimeSpan.FromSeconds(Math.Max(60, _s.ExitLeadSeconds + 30)))
                return sec >= (_s.CloseMinute - 2) * 60 ? "session" : "early_close";
            return null;
        }

        private void TryClose(E5Position p, string reason, DateTime now, DateTime ny)
        {
            // After a failure: again on every timer tick (no back-off) for 5 minutes, and at least until 5 minutes
            // after the session close when the failure was near it; after that every 10 seconds, never slower.
            DateTime first, last;
            bool failedBefore = _closeFirstFail.TryGetValue(p.Id, out first);
            bool fast = true, warnOften = true;
            if (failedBefore)
            {
                var fastUntil = first.AddMinutes(5);
                var closeUtc = E5Calendar.ToUtc(E5Calendar.ToNewYork(first).Date.AddMinutes(_s.CloseMinute));
                if (first >= closeUtc.AddMinutes(-15) && first <= closeUtc.AddMinutes(5) && closeUtc.AddMinutes(5) > fastUntil) fastUntil = closeUtc.AddMinutes(5);
                fast = now < fastUntil;
                warnOften = fast;
                // A close that has been failing for longer still gets every tick around today's session close.
                var closeToday = E5Calendar.ToUtc(ny.Date.AddMinutes(_s.CloseMinute));
                if (now >= closeToday.AddMinutes(-15) && now < closeToday.AddMinutes(5)) fast = true;
                if (!fast && _closeLastTry.TryGetValue(p.Id, out last) && (now - last).TotalSeconds < 10) return;
            }
            _closeLastTry[p.Id] = now;
            double refPrice = p.IsBuy ? _h.Bid : _h.Ask, spread = _h.Spread;
            E5Result r = null;
            string thrown = null;
            try { r = _h.ClosePosition(p.Id); }
            catch (Exception ex) { thrown = ex.GetType().Name + ": " + ex.Message; }
            if (r != null && r.Ok)
            {
                _closedByUs.Add(p.Id);
                _closeFails.Remove(p.Id);
                _closeFirstFail.Remove(p.Id);
                _closeLastTry.Remove(p.Id);
                _closeLastWarn.Remove(p.Id);
                double gap = p.IsBuy ? refPrice - r.Price : r.Price - refPrice;
                Log(() => "E5|EXIT|v1|date=" + D(ny) + "|time=" + T(ny) + "|symbol=" + _h.SymbolName + "|side=" + (p.IsBuy ? "BUY" : "SELL")
                    + "|reason=" + reason + "|entry=" + Px(p.EntryPrice) + "|ref=" + Px(refPrice) + "|exit=" + Px(r.Price)
                    + "|gap_pts=" + Pts(gap) + "|gap_bp=" + (gap / r.Price * 1e4).ToString("0.00", Inv) + "|spread_pts=" + Px(spread)
                    + "|net=" + r.NetProfit.ToString("0.00", Inv) + "|ccy=" + _h.AccountCurrency);
                return;
            }
            int n;
            _closeFails.TryGetValue(p.Id, out n);
            n++;
            _closeFails[p.Id] = n;
            if (!failedBefore) _closeFirstFail[p.Id] = now;
            // The retries are not slowed down; the warnings are: the first three, then one per 30 seconds, later one per hour.
            DateTime lastWarn;
            if (n <= 3 || !_closeLastWarn.TryGetValue(p.Id, out lastWarn) || (now - lastWarn).TotalSeconds >= (warnOften ? 30 : 3600))
            {
                _closeLastWarn[p.Id] = now;
                Warn("close_failed", "position " + p.Id.ToString(Inv) + " reason " + reason + " attempt " + n.ToString(Inv) + ": " + (thrown ?? Err(r))
                    + "; will retry", true);
            }
        }

        // ---------------------------------------------------------------- stop
        private void StopCore()
        {
            CancelAllOwn("bot stopped");
            var pos = _h.OwnPositions();
            if (pos.Count == 0) return;
            var now = _h.UtcNow;
            var ny = E5Calendar.ToNewYork(now);
            foreach (var p in pos)
            {
                if (!_s.ClosePositionOnStop)
                {
                    Warn("position_left_open", "bot stopped with position " + p.Id.ToString(Inv) + " open and closing on stop is off; nothing will close it at the session end", true);
                    continue;
                }
                _closeFirstFail.Remove(p.Id);
                TryClose(p, "stop_requested", now, ny);
                if (!_closedByUs.Contains(p.Id))
                    Warn("position_left_open", "bot stopped and position " + p.Id.ToString(Inv) + " could not be closed; close it by hand", true);
            }
        }

        // ---------------------------------------------------------------- helpers
        private E5DayKind DayKindOf(DateTime nyDate)
        {
            if (_s.CalendarOverride != null) return _s.CalendarOverride(nyDate);
            if (nyDate.Year > E5Calendar.LastYear || nyDate.Year < E5Calendar.FirstYear)
                Warn("calendar_out_of_range", "holiday rules were checked for " + E5Calendar.FirstYear.ToString(Inv) + "-" + E5Calendar.LastYear.ToString(Inv) + " only");
            return E5Calendar.DayKind(nyDate);
        }

        private double ComputeVolume()
        {
            double raw = _h.QuantityToVolume(_s.Quantity), step = _h.VolumeStep;
            if (double.IsNaN(raw) || raw <= 0) return 0;
            if (!(step > 0)) return raw;
            return Math.Round(Math.Floor(raw / step + 1e-9) * step, 8);    // down to the step: never more than asked
        }

        private void CancelAllOwn(string why)
        {
            IList<E5Order> orders;
            try { orders = _h.OwnPendingOrders(); }
            catch (Exception ex) { Warn("cancel_failed", "could not list own orders (" + why + "): " + ex.GetType().Name + ": " + ex.Message, true); return; }
            for (int i = 0; i < orders.Count; i++) CancelOrder(orders[i], null, why);
        }

        // Never throws: one order that cannot be cancelled must not keep the others alive.
        private void CancelOrder(E5Order o, string warnCode, string detail)
        {
            E5Result r = null;
            string thrown = null;
            try { r = _h.CancelPendingOrder(o.Id); }
            catch (Exception ex) { thrown = ex.GetType().Name + ": " + ex.Message; }
            string what = (o.IsBuy ? "buy" : "sell") + " stop id " + o.Id.ToString(Inv);
            if (r == null || !r.Ok) Warn("cancel_failed", what + ": " + (thrown ?? Err(r)), true);
            else if (warnCode != null) Warn(warnCode, what + ": " + detail, true);
        }

        /// <summary>A whole-day decision, printed once per day and reason. After any SKIP other than "already traded"
        /// there is no entry on that day at all, so the log never shows such a SKIP and a later FILL.</summary>
        private bool Skip(DateTime day, string reason)
        {
            if (!_skips.Add(day.ToString("yyyyMMdd", Inv) + reason)) return false;
            if (reason != "already_traded") _noEntryDate = day;
            Log(() =>
            {
                var ny = E5Calendar.ToNewYork(_h.UtcNow);
                return "E5|SKIP|v1|date=" + D(ny) + "|time=" + T(ny) + "|symbol=" + _h.SymbolName + "|reason=" + reason;
            });
            return true;
        }

        // Never throws. Unless "always", an identical warning is printed at most once in 30 minutes.
        private void Warn(string code, string detail, bool always = false)
        {
            try
            {
                var now = _h.UtcNow;
                DateTime last;
                if (!always && _warned.TryGetValue(code + detail, out last) && (now - last).TotalMinutes < 30) return;
                _warned[code + detail] = now;
                var ny = E5Calendar.ToNewYork(now);
                _h.Print("E5|WARN|v1|date=" + D(ny) + "|time=" + T(ny) + "|symbol=" + _h.SymbolName + "|code=" + code + "|detail=" + (detail ?? "").Replace('|', '/').Replace('\n', ' ').Replace('\r', ' '));
            }
            catch (Exception) { }
        }

        // Printing must never stop an action or throw out of a handler.
        private void Log(Func<string> line)
        {
            try { _h.Print(line()); }
            catch (Exception) { }
        }

        private static string Err(E5Result r) { return r == null ? "no result" : (string.IsNullOrEmpty(r.Error) ? "failed" : r.Error); }
        private static string D(DateTime ny) { return ny.ToString("yyyy-MM-dd", Inv); }
        private static string T(DateTime ny) { return ny.ToString("HH:mm:ss", Inv); }
        private static string Num(double x) { return x.ToString("0.########", Inv); }
        private string Px(double x) { int d = Math.Max(0, Math.Min(10, _h.Digits)); return Math.Round(x, d).ToString("F" + d.ToString(Inv), Inv); }
        private string Pts(double x) { int d = Math.Max(0, Math.Min(10, _h.Digits)) + 2; return Math.Round(x, d).ToString("F" + d.ToString(Inv), Inv); }
        private static double RoundUp(double x, int digits) { double f = Math.Pow(10, Math.Max(0, Math.Min(10, digits))); return Math.Ceiling(x * f - 1e-7) / f; }
        private static double RoundDown(double x, int digits) { double f = Math.Pow(10, Math.Max(0, Math.Min(10, digits))); return Math.Floor(x * f + 1e-7) / f; }
    }

    // ------------------------------------------------------------------------------------------------------
    // The cBot: adapter only. Attach to a 5-minute chart of the index on a DEMO account.
    // ------------------------------------------------------------------------------------------------------
    [Robot(TimeZone = TimeZones.UTC, AccessRights = AccessRights.None)]
    public class Entry5OpenBreakout : Robot, IEntry5Host
    {
        [Parameter("Quantity (lots)", DefaultValue = 0.1, MinValue = 0.01, Step = 0.01)]
        public double Quantity { get; set; }

        [Parameter("ATR length", DefaultValue = 15, MinValue = 2)]
        public int AtrLength { get; set; }

        [Parameter("ATR multiple", DefaultValue = 1.0, MinValue = 0.1, Step = 0.05)]
        public double AtrMultiple { get; set; }

        [Parameter("Session open (New York, minutes after midnight)", DefaultValue = 570)]
        public int OpenMinute { get; set; }

        [Parameter("Session close (New York, minutes after midnight)", DefaultValue = 960)]
        public int CloseMinute { get; set; }

        [Parameter("Exit this many seconds before the session close", DefaultValue = 10, MinValue = 0, MaxValue = 120)]
        public int ExitLeadSeconds { get; set; }

        [Parameter("Close the position when the bot is stopped", DefaultValue = true)]
        public bool ClosePositionOnStop { get; set; }

        [Parameter("Enter after a late start (bot started after the open)", DefaultValue = false)]
        public bool AllowLateStart { get; set; }

        [Parameter("Allow a live (real money) account", DefaultValue = false)]
        public bool AllowLiveAccount { get; set; }

        private const string BotLabel = "Entry5";
        private AverageTrueRange _atr;
        private Entry5Logic _logic;

        protected override void OnStart()
        {
            _atr = Indicators.AverageTrueRange(AtrLength, MovingAverageType.WilderSmoothing);
            _logic = new Entry5Logic(this, new E5Settings { Quantity = Quantity, AtrLength = AtrLength, AtrMultiple = AtrMultiple,
                OpenMinute = OpenMinute, CloseMinute = CloseMinute, ExitLeadSeconds = ExitLeadSeconds,
                ClosePositionOnStop = ClosePositionOnStop, AllowLateStart = AllowLateStart, AllowLiveAccount = AllowLiveAccount });
            Positions.Opened += a => { if (IsOwn(a.Position.Label, a.Position.SymbolName)) _logic.OnPositionOpened(Map(a.Position)); };
            _logic.OnStart();
            Timer.Start(TimeSpan.FromSeconds(1));
        }

        protected override void OnBar() { _logic.OnBar(); }
        protected override void OnTimer() { _logic.OnTimer(); }
        protected override void OnStop() { if (_logic != null) _logic.OnStop(); }

        private bool IsOwn(string label, string symbol) { return label == BotLabel && symbol == SymbolName; }
        private static E5Position Map(Position p)
        {
            return new E5Position { Id = p.Id, IsBuy = p.TradeType == TradeType.Buy, Volume = p.VolumeInUnits, EntryPrice = p.EntryPrice, EntryTimeUtc = p.EntryTime, NetProfit = p.NetProfit };
        }
        private static E5Result Map(TradeResult r)
        {
            return new E5Result { Ok = r != null && r.IsSuccessful, Error = r == null ? "no result" : r.Error.ToString(), Position = r != null && r.IsSuccessful && r.Position != null ? Map(r.Position) : null };
        }

        DateTime IEntry5Host.UtcNow { get { return Server.TimeInUtc; } }
        DateTime IEntry5Host.BarOpenTimeUtc { get { return Bars.OpenTimes.Last(0); } }
        DateTime IEntry5Host.LastBarOpenTimeUtc { get { return Bars.OpenTimes.Last(1); } }
        double IEntry5Host.LastBarClose { get { return Bars.ClosePrices.Last(1); } }
        double IEntry5Host.LastBarAtr { get { return _atr.Result.Last(1); } }
        bool IEntry5Host.IsFiveMinuteChart { get { return TimeFrame == TimeFrame.Minute5; } }
        string IEntry5Host.TimeFrameName { get { return TimeFrame.ToString(); } }
        double IEntry5Host.Bid { get { return Symbol.Bid; } }
        double IEntry5Host.Ask { get { return Symbol.Ask; } }
        double IEntry5Host.Spread { get { return Symbol.Spread; } }
        string IEntry5Host.SymbolName { get { return SymbolName; } }
        int IEntry5Host.Digits { get { return Symbol.Digits; } }
        double IEntry5Host.VolumeMin { get { return Symbol.VolumeInUnitsMin; } }
        double IEntry5Host.VolumeStep { get { return Symbol.VolumeInUnitsStep; } }
        double IEntry5Host.QuantityToVolume(double lots) { return Symbol.QuantityToVolumeInUnits(lots); }
        bool IEntry5Host.IsLiveAccount { get { return Account.IsLive; } }
        bool IEntry5Host.IsNettingAccount { get { return Account.AccountType == AccountType.Netted; } }
        string IEntry5Host.AccountCurrency { get { return Account.Asset.Name; } }
        bool IEntry5Host.MarketIsOpen { get { return Symbol.MarketHours.IsOpened(); } }
        TimeSpan IEntry5Host.TimeTillMarketClose { get { return Symbol.MarketHours.TimeTillClose(); } }
        void IEntry5Host.Print(string line) { Print(line); }

        E5Result IEntry5Host.PlaceStopOrder(bool buy, double volume, double price, DateTime expiryUtc)
        {
            return Map(PlaceStopOrder(buy ? TradeType.Buy : TradeType.Sell, SymbolName, volume, price, BotLabel, (double?)null, (double?)null, (ProtectionType?)null, (DateTime?)expiryUtc));
        }

        E5Result IEntry5Host.MarketOrder(bool buy, double volume)
        {
            return Map(ExecuteMarketOrder(buy ? TradeType.Buy : TradeType.Sell, SymbolName, volume, BotLabel));
        }

        E5Result IEntry5Host.CancelPendingOrder(long orderId)
        {
            var o = PendingOrders.FirstOrDefault(x => x.Id == orderId && IsOwn(x.Label, x.SymbolName));
            return o == null ? new E5Result { Ok = true } : Map(CancelPendingOrder(o));   // already gone counts as cancelled
        }

        E5Result IEntry5Host.ClosePosition(long positionId)
        {
            var p = Positions.FirstOrDefault(x => x.Id == positionId && IsOwn(x.Label, x.SymbolName));
            if (p == null) return new E5Result { Ok = false, Error = "position not found" };
            var r = Map(ClosePosition(p));
            var h = r.Ok ? History.LastOrDefault(t => t.PositionId == p.Id) : null;
            r.Price = h != null ? h.ClosingPrice : p.CurrentPrice;
            r.NetProfit = h != null ? h.NetProfit : p.NetProfit;
            return r;
        }

        IList<E5Position> IEntry5Host.OwnPositions()
        {
            return Positions.Where(p => IsOwn(p.Label, p.SymbolName)).Select(Map).ToList();
        }

        IList<E5Order> IEntry5Host.OwnPendingOrders()
        {
            return PendingOrders.Where(o => IsOwn(o.Label, o.SymbolName)).Select(o => new E5Order { Id = o.Id, IsBuy = o.TradeType == TradeType.Buy,
                Volume = o.VolumeInUnits, Price = o.TargetPrice, ExpiryUtc = o.ExpirationTime }).ToList();
        }

        IList<E5ClosedTrade> IEntry5Host.OwnClosedTrades(DateTime newYorkDate)
        {
            return History.Where(t => IsOwn(t.Label, t.SymbolName) && E5Calendar.ToNewYork(t.EntryTime).Date == newYorkDate.Date)
                .Select(t => new E5ClosedTrade { PositionId = t.PositionId, IsBuy = t.TradeType == TradeType.Buy, EntryTimeUtc = t.EntryTime,
                    CloseTimeUtc = t.ClosingTime, EntryPrice = t.EntryPrice, ClosePrice = t.ClosingPrice, NetProfit = t.NetProfit }).ToList();
        }

        int IEntry5Host.ForeignPositionsOnSymbol()
        {
            return Positions.Count(p => p.SymbolName == SymbolName && p.Label != BotLabel);
        }
    }
}
