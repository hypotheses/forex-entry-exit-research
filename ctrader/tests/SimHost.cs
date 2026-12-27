// A simulated broker and chart for Entry5Logic. It replays 1-minute bid/ask bars, builds 5-minute bars and
// Wilder ATR the way pandas does in the Python backtest, keeps server-side orders and positions, and calls
// the logic in the order a live platform would.
//
// One simulated minute m:
//   1. second 0: orders whose expiry has passed are removed by the "server" (if ExpiryEnforced);
//      if the minute has a price row, bid/ask = its open; a new 5-minute bar may open -> OnBar; then OnTimer.
//   2. during the minute: resting stop orders are matched against the minute's range (buy when the ask high
//      reaches the level, sell when the bid low does; nearer to the open first, as in the backtest);
//      each fill -> OnPositionOpened at second 20.
//   3. second 50: bid/ask = the minute's close -> OnTimer.
// Frozen = the bot gets no events at all (the server keeps matching). Disconnected = the timer still runs
// but OnBar / OnPositionOpened are lost and every trading request fails.
using System;
using System.Collections.Generic;
using System.Linq;
using cAlgo.Robots;

namespace Entry5.Tests
{
    public struct M1
    {
        public DateTime T;                       // UTC, start of the minute
        public double BO, BH, BL, BC, AO, AH, AL, AC;
        public static M1 Mid(DateTime t, double o, double h, double l, double c, double spread = 0)
        {
            return new M1 { T = t, BO = o, BH = h, BL = l, BC = c, AO = o + spread, AH = h + spread, AL = l + spread, AC = c + spread };
        }
    }

    public sealed class SimOrder { public long Id; public bool Buy; public double Vol, Price; public DateTime? Expiry; public string Label; }
    public sealed class SimPosition { public long Id; public bool Buy; public double Vol, Entry; public DateTime EntryTime; public string Label; }
    public sealed class SimTrade { public long PositionId; public bool Buy; public double Vol, Entry, Exit; public DateTime EntryTime, ExitTime; public string Label; public double Net; }

    public sealed class SimHost : IEntry5Host
    {
        public const string OwnLabel = "Entry5";

        // ---- configuration
        public string Symbol = "NAS100";
        public int DigitsCfg = 1;
        public double VolMin = 0.1, VolStep = 0.1, LotSize = 1.0;
        public bool Netting, Live, FiveMinute = true;
        public int AtrLength = 15;
        public double Slippage;                       // price units, against the trader, on every fill
        public bool Frozen, Disconnected;
        public bool ExpiryEnforced = true;            // false: the server ignores order expiry
        public bool BothFillSameMinute;               // true: the bot's cancel arrives too late within the minute
        public bool HistoryWorks = true;              // false: closed trades are not reported
        public bool ReportOpenedEvents = true;        // false: OnPositionOpened never arrives
        public bool MarketOrderReturnsPosition = true;
        public int RejectBuyStops, RejectSellStops, RejectMarketOrders, FailCloses, FailCancels;   // how many next requests fail
        public double PartialFillFraction = 1.0;      // < 1: stop orders fill only this part
        public bool PartialRemainderStays;            // the rest stays as a resting order
        public DateTime? ClosedFromUtc, ClosedToUtc;  // the market is really closed in [from, to)
        public bool ScheduleReported = true;          // false: the broker's market-hours info is wrong (always open)

        // ---- extra realism, all off by default (the parity replays do not use any of it)
        public DateTime? FineTimerFromUtc, FineTimerToUtc;          // in [from, to): OnTimer every second instead of at :00 and :50
        public DateTime? CloseRejectedFromUtc, CloseRejectedToUtc;  // in [from, to): every close request is rejected (timeout)
        public bool DelayFillEvents;                  // a stop fill is not shown in the position list and its event arrives only after the next bar event
        public bool FilledOrderStaysListed;           // the filled order is still in the pending list while the fill event is handled
        public bool CancelOfFilledOrderFails;         // ... and cancelling that id fails
        public int ThrowOnSellStops;                  // how many next sell-stop placements throw instead of returning an error
        public bool DuplicateBarEvents;               // every bar event is delivered twice
        public string PrintThrowsOn;                  // Print throws for lines containing this text
        public DateTime? ZeroQuoteFromUtc, ZeroQuoteToUtc;          // in [from, to): bid and ask read 0
        public DateTime? ReportClosedFromUtc, ReportClosedToUtc;    // in [from, to): the market is reported closed although it trades
        public List<string> Journal;                  // if set: every request and every printed line, in order

        // ---- state
        public readonly List<string> Log = new List<string>();
        public readonly List<SimOrder> Orders = new List<SimOrder>();
        public readonly List<SimPosition> Positions = new List<SimPosition>();
        public readonly List<SimTrade> History = new List<SimTrade>();
        public Entry5Logic Logic;
        public DateTime Now;
        public int StopOrdersPlaced, MarketOrdersSent, CloseRequests;

        private readonly M1[] _d;
        private int _i;
        private DateTime _minute;
        private long _nextId = 1;
        private double _bid = double.NaN, _ask = double.NaN;
        // bars
        private bool _hasBar, _hasLast;
        private DateTime _barOpen, _lastOpen;
        private double _bh, _bl, _bc, _lastClose, _prevClose = double.NaN, _atr = double.NaN, _lastAtr = double.NaN;
        private int _bars;
        private readonly List<SimPosition> _hidden = new List<SimPosition>();
        private readonly List<SimOrder> _ghosts = new List<SimOrder>();

        public SimHost(M1[] data)
        {
            _d = data;
            _minute = data.Length > 0 ? data[0].T : new DateTime(2026, 1, 1, 0, 0, 0, DateTimeKind.Utc);
            Now = _minute;
        }

        // ---- test control
        public Entry5Logic StartLogic(E5Settings s = null)
        {
            Logic = new Entry5Logic(this, s ?? new E5Settings());
            Logic.OnStart();
            return Logic;
        }

        /// <summary>The process dies: no OnStop, nothing cancelled by the bot.</summary>
        public void KillLogic() { Logic = null; }

        /// <summary>The user stops the bot: OnStop runs.</summary>
        public void StopLogic() { if (Logic != null) Logic.OnStop(); Logic = null; }

        public IEnumerable<string> Lines(string evt) { return Log.Where(l => l.StartsWith("E5|" + evt + "|")); }
        public int Count(string evt, string contains = null) { return Lines(evt).Count(l => contains == null || l.Contains(contains)); }
        public List<SimPosition> Own { get { return Positions.Where(p => p.Label == OwnLabel).ToList(); } }
        public List<SimOrder> OwnOrders { get { return Orders.Where(p => p.Label == OwnLabel).ToList(); } }
        public List<SimTrade> OwnHistory { get { return History.Where(p => p.Label == OwnLabel).ToList(); } }

        public SimPosition AddManualPosition(bool buy, double vol)
        {
            var p = new SimPosition { Id = _nextId++, Buy = buy, Vol = vol, Entry = buy ? _ask : _bid, EntryTime = Now, Label = "" };
            Positions.Add(p);
            return p;
        }

        public SimOrder AddOrder(bool buy, double vol, double price, DateTime? expiry, string label = OwnLabel)
        {
            var o = new SimOrder { Id = _nextId++, Buy = buy, Vol = vol, Price = price, Expiry = expiry, Label = label };
            Orders.Add(o);
            return o;
        }

        /// <summary>Run all whole minutes before <paramref name="utcEnd"/>.</summary>
        public void RunTo(DateTime utcEnd)
        {
            while (_minute < utcEnd)
            {
                Step(_minute);
                _minute = _minute.AddMinutes(1);
            }
            Now = _minute;
        }

        public void RunToEnd() { if (_d.Length > 0) RunTo(_d[_d.Length - 1].T.AddMinutes(1)); }

        private bool ReallyOpen(DateTime t)
        {
            return !(ClosedFromUtc.HasValue && t >= ClosedFromUtc.Value && (!ClosedToUtc.HasValue || t < ClosedToUtc.Value));
        }

        private void Step(DateTime m)
        {
            Now = m;
            if (ExpiryEnforced) Orders.RemoveAll(o => o.Expiry.HasValue && o.Expiry.Value <= m);
            while (_i < _d.Length && _d[_i].T < m) _i++;
            bool has = _i < _d.Length && _d[_i].T == m && ReallyOpen(m);
            M1 r = has ? _d[_i] : default(M1);
            bool newBar = false;
            if (has)
            {
                _bid = r.BO; _ask = r.AO;
                var bucket = new DateTime(m.Ticks - m.Ticks % TimeSpan.FromMinutes(5).Ticks, DateTimeKind.Utc);
                if (!_hasBar || bucket != _barOpen)
                {
                    if (_hasBar) CompleteBar();
                    _hasBar = true; _barOpen = bucket;
                    _bh = double.NegativeInfinity; _bl = double.PositiveInfinity; _bc = r.BO;
                    newBar = true;
                }
            }
            if (newBar && Logic != null && !Frozen && !Disconnected)
            {
                Note("event:bar");
                Logic.OnBar();
                if (DuplicateBarEvents) { Note("event:bar"); Logic.OnBar(); }
            }
            if (newBar && _hidden.Count > 0)            // delayed fill events arrive after the bar event
            {
                var late = _hidden.ToList();
                _hidden.Clear();
                if (Logic != null && !Frozen && !Disconnected && ReportOpenedEvents)
                    foreach (var p in late) { Note("event:opened:begin"); Logic.OnPositionOpened(ToE5(p)); Note("event:opened:end"); }
            }
            if (Logic != null && !Frozen) Logic.OnTimer();

            if (has)
            {
                Match(r, m);
                _bid = r.BC; _ask = r.AC;
                _bh = Math.Max(_bh, r.BH); _bl = Math.Min(_bl, r.BL); _bc = r.BC;
            }
            _ghosts.Clear();
            if (FineTimerFromUtc.HasValue && m >= FineTimerFromUtc.Value && (!FineTimerToUtc.HasValue || m < FineTimerToUtc.Value))
            {
                for (int sec = 1; sec < 60; sec++)
                {
                    Now = m.AddSeconds(sec);
                    if (Logic != null && !Frozen) Logic.OnTimer();
                }
                if (ExpiryEnforced) Orders.RemoveAll(o => o.Expiry.HasValue && o.Expiry.Value <= m.AddMinutes(1));
                return;
            }
            Now = m.AddSeconds(50);
            if (Logic != null && !Frozen) Logic.OnTimer();
            if (ExpiryEnforced) Orders.RemoveAll(o => o.Expiry.HasValue && o.Expiry.Value <= m.AddMinutes(1));   // e.g. expiry at :59
        }

        // pandas: tr = max(h-l, |h-pc|, |l-pc|) skipping NaN; ewm(alpha=1/n, adjust=False, min_periods=n).mean()
        private void CompleteBar()
        {
            double tr = _bh - _bl;
            if (!double.IsNaN(_prevClose)) tr = Math.Max(tr, Math.Max(Math.Abs(_bh - _prevClose), Math.Abs(_bl - _prevClose)));
            _atr = _bars == 0 ? tr : _atr + (tr - _atr) / AtrLength;
            _bars++;
            _prevClose = _bc;
            _hasLast = true; _lastOpen = _barOpen; _lastClose = _bc; _lastAtr = _bars >= AtrLength ? _atr : double.NaN;
        }

        private void Match(M1 r, DateTime m)
        {
            Func<SimOrder, bool> hit = o => o.Buy ? r.AH >= o.Price : r.BL <= o.Price;
            Func<SimOrder, double> dist = o => o.Buy ? Math.Abs(o.Price - r.AO) : Math.Abs(r.BO - o.Price);
            // Nearer to the minute's open first. Levels sit on the price grid (buy rounded up, sell rounded down), so
            // distances within two grid steps of each other count as equal, and equal goes to the buy as in the backtest (<=).
            double tie = 2.5 * Math.Pow(10, -DigitsCfg);
            var first = Orders.Where(hit).OrderBy(o => dist(o) - (o.Buy ? tie : 0)).ThenBy(o => o.Buy ? 0 : 1).ToList();
            if (first.Count == 0) return;
            double spread = r.AO - r.BO;
            foreach (var o in first)
            {
                if (!Orders.Contains(o)) continue;                 // cancelled by the bot after an earlier fill
                Orders.Remove(o);
                double px = o.Buy ? Math.Max(o.Price, r.AO) + Slippage : Math.Min(o.Price, r.BO) - Slippage;
                double vol = o.Vol;
                if (PartialFillFraction < 1.0)
                {
                    vol = Math.Round(Math.Max(VolStep, Math.Floor(o.Vol * PartialFillFraction / VolStep + 1e-9) * VolStep), 8);
                    if (PartialRemainderStays && o.Vol - vol > 1e-9)
                        Orders.Add(new SimOrder { Id = _nextId++, Buy = o.Buy, Vol = Math.Round(o.Vol - vol, 8), Price = o.Price, Expiry = o.Expiry, Label = o.Label });
                }
                Now = m.AddSeconds(20);
                if (o.Buy) { _ask = px; _bid = px - spread; } else { _bid = px; _ask = px + spread; }
                var opened = Open(o.Buy, vol, px, o.Label);
                if (FilledOrderStaysListed) _ghosts.Add(o);
                if (DelayFillEvents && opened != null && o.Label == OwnLabel) { _hidden.Add(opened); continue; }
                if (!BothFillSameMinute && opened != null && o.Label == OwnLabel && Logic != null && !Frozen && !Disconnected && ReportOpenedEvents) Note("event:opened:begin");
                if (!BothFillSameMinute && opened != null && o.Label == OwnLabel && Logic != null && !Frozen && !Disconnected && ReportOpenedEvents)
                {
                    Logic.OnPositionOpened(ToE5(opened));
                    Note("event:opened:end");
                }
            }
            if (BothFillSameMinute && Logic != null && !Frozen && !Disconnected && ReportOpenedEvents)
                foreach (var p in Own.Where(p => p.EntryTime == m.AddSeconds(20)).ToList())
                    Logic.OnPositionOpened(ToE5(p));
        }

        // Hedging: every fill is its own position. Netting: one position per symbol.
        private SimPosition Open(bool buy, double vol, double px, string label)
        {
            if (Netting)
            {
                var ex = Positions.FirstOrDefault();
                if (ex != null)
                {
                    if (ex.Buy == buy) { ex.Entry = (ex.Entry * ex.Vol + px * vol) / (ex.Vol + vol); ex.Vol = Math.Round(ex.Vol + vol, 8); return null; }
                    double closeVol = Math.Min(ex.Vol, vol);
                    Book(ex, closeVol, px);
                    ex.Vol = Math.Round(ex.Vol - closeVol, 8);
                    if (ex.Vol <= 1e-9) Positions.Remove(ex);
                    vol = Math.Round(vol - closeVol, 8);
                    if (vol <= 1e-9) return null;
                }
            }
            var p = new SimPosition { Id = _nextId++, Buy = buy, Vol = vol, Entry = px, EntryTime = Now, Label = label };
            Positions.Add(p);
            return p;
        }

        private SimTrade Book(SimPosition p, double vol, double px)
        {
            var t = new SimTrade { PositionId = p.Id, Buy = p.Buy, Vol = vol, Entry = p.Entry, Exit = px, EntryTime = p.EntryTime, ExitTime = Now, Label = p.Label,
                Net = (p.Buy ? px - p.Entry : p.Entry - px) * vol };
            History.Add(t);
            return t;
        }

        private static E5Position ToE5(SimPosition p)
        {
            return new E5Position { Id = p.Id, IsBuy = p.Buy, Volume = p.Vol, EntryPrice = p.Entry, EntryTimeUtc = p.EntryTime };
        }

        // ---- IEntry5Host
        public DateTime UtcNow { get { return Now; } }
        public DateTime BarOpenTimeUtc { get { return _barOpen; } }
        public DateTime LastBarOpenTimeUtc { get { return _hasLast ? _lastOpen : DateTime.MinValue; } }
        public double LastBarClose { get { return _hasLast ? _lastClose : double.NaN; } }
        public double LastBarAtr { get { return _lastAtr; } }
        public bool IsFiveMinuteChart { get { return FiveMinute; } }
        public string TimeFrameName { get { return FiveMinute ? "Minute5" : "Minute15"; } }
        private bool In(DateTime? from, DateTime? to) { return from.HasValue && Now >= from.Value && (!to.HasValue || Now < to.Value); }
        private void Note(string what) { if (Journal != null) Journal.Add(what); }
        public double Bid { get { return In(ZeroQuoteFromUtc, ZeroQuoteToUtc) ? 0 : _bid; } }
        public double Ask { get { return In(ZeroQuoteFromUtc, ZeroQuoteToUtc) ? 0 : _ask; } }
        public double Spread { get { return _ask - _bid; } }
        public string SymbolName { get { return Symbol; } }
        public int Digits { get { return DigitsCfg; } }
        public double VolumeMin { get { return VolMin; } }
        public double VolumeStep { get { return VolStep; } }
        public double QuantityToVolume(double lots) { return lots * LotSize; }
        public bool IsLiveAccount { get { return Live; } }
        public bool IsNettingAccount { get { return Netting; } }
        public string AccountCurrency { get { return "USD"; } }
        public bool MarketIsOpen { get { return !In(ReportClosedFromUtc, ReportClosedToUtc) && (!ScheduleReported || ReallyOpen(Now)); } }
        public TimeSpan TimeTillMarketClose
        {
            get
            {
                if (In(ReportClosedFromUtc, ReportClosedToUtc)) return TimeSpan.Zero;
                if (!ScheduleReported) return TimeSpan.FromDays(1);
                if (!ReallyOpen(Now)) return TimeSpan.Zero;
                return ClosedFromUtc.HasValue && Now < ClosedFromUtc.Value ? ClosedFromUtc.Value - Now : TimeSpan.FromDays(1);
            }
        }
        public void Print(string line)
        {
            if (PrintThrowsOn != null && line.Contains(PrintThrowsOn)) { Note("print-failed:" + line); throw new InvalidOperationException("log window gone"); }
            Log.Add(line);
            Note("print:" + line);
        }

        private static E5Result Fail(string why) { return new E5Result { Ok = false, Error = why }; }

        public E5Result PlaceStopOrder(bool buy, double volume, double price, DateTime expiryUtc)
        {
            Note("place:" + (buy ? "buy" : "sell"));
            if (!buy && ThrowOnSellStops > 0) { ThrowOnSellStops--; throw new InvalidOperationException("platform error while placing"); }
            if (Disconnected) return Fail("Disconnected");
            if (!ReallyOpen(Now)) return Fail("MarketClosed");
            if (volume < VolMin - 1e-12) return Fail("BadVolume");
            if (buy && RejectBuyStops > 0) { RejectBuyStops--; return Fail("TechnicalError"); }
            if (!buy && RejectSellStops > 0) { RejectSellStops--; return Fail("TechnicalError"); }
            if (expiryUtc <= Now) return Fail("InvalidRequest");
            StopOrdersPlaced++;
            AddOrder(buy, volume, price, expiryUtc);
            return new E5Result { Ok = true };
        }

        public E5Result MarketOrder(bool buy, double volume)
        {
            Note("market:" + (buy ? "buy" : "sell"));
            MarketOrdersSent++;
            if (Disconnected) return Fail("Disconnected");
            if (!ReallyOpen(Now)) return Fail("MarketClosed");
            if (volume < VolMin - 1e-12) return Fail("BadVolume");
            if (RejectMarketOrders > 0) { RejectMarketOrders--; return Fail("NoMoney"); }
            var p = Open(buy, volume, buy ? _ask + Slippage : _bid - Slippage, OwnLabel);
            var res = new E5Result { Ok = true, Position = p != null && MarketOrderReturnsPosition ? ToE5(p) : null };
            if (p != null && Logic != null && !Frozen && ReportOpenedEvents) Logic.OnPositionOpened(ToE5(p));
            return res;
        }

        public E5Result CancelPendingOrder(long orderId)
        {
            Note("cancel:" + orderId);
            if (CancelOfFilledOrderFails && _ghosts.Any(g => g.Id == orderId)) return Fail("EntityNotFound");
            if (Disconnected) return Fail("Disconnected");
            if (FailCancels > 0) { FailCancels--; return Fail("TechnicalError"); }
            Orders.RemoveAll(o => o.Id == orderId && o.Label == OwnLabel);
            return new E5Result { Ok = true };
        }

        public E5Result ClosePosition(long positionId)
        {
            CloseRequests++;
            if (Disconnected) return Fail("Disconnected");
            var p = Positions.FirstOrDefault(x => x.Id == positionId && x.Label == OwnLabel);
            if (p == null) return Fail("position not found");
            if (!ReallyOpen(Now)) return Fail("MarketClosed");
            if (In(CloseRejectedFromUtc, CloseRejectedToUtc)) return Fail("Timeout");
            if (FailCloses > 0) { FailCloses--; return Fail("TechnicalError"); }
            double px = p.Buy ? _bid - Slippage : _ask + Slippage;
            var t = Book(p, p.Vol, px);
            Positions.Remove(p);
            return new E5Result { Ok = true, Price = px, NetProfit = t.Net };
        }

        public IList<E5Position> OwnPositions()
        {
            var l = new List<E5Position>();
            for (int i = 0; i < Positions.Count; i++) if (Positions[i].Label == OwnLabel && !_hidden.Contains(Positions[i])) l.Add(ToE5(Positions[i]));
            return l;
        }

        public IList<E5Order> OwnPendingOrders()
        {
            var l = new List<E5Order>();
            for (int i = 0; i < _ghosts.Count; i++)      // filled, but still listed
                l.Add(new E5Order { Id = _ghosts[i].Id, IsBuy = _ghosts[i].Buy, Volume = _ghosts[i].Vol, Price = _ghosts[i].Price, ExpiryUtc = _ghosts[i].Expiry });
            for (int i = 0; i < Orders.Count; i++)
                if (Orders[i].Label == OwnLabel)
                    l.Add(new E5Order { Id = Orders[i].Id, IsBuy = Orders[i].Buy, Volume = Orders[i].Vol, Price = Orders[i].Price, ExpiryUtc = Orders[i].Expiry });
            return l;
        }

        public IList<E5ClosedTrade> OwnClosedTrades(DateTime newYorkDate)
        {
            var l = new List<E5ClosedTrade>();
            if (!HistoryWorks) return l;
            for (int i = History.Count - 1; i >= 0; i--)      // newest first; stop once well before the date asked for
            {
                var t = History[i];
                var d = E5Calendar.ToNewYork(t.EntryTime).Date;
                if (d < newYorkDate.Date.AddDays(-7)) break;
                if (t.Label == OwnLabel && d == newYorkDate.Date)
                    l.Add(new E5ClosedTrade { PositionId = t.PositionId, IsBuy = t.Buy, EntryTimeUtc = t.EntryTime, CloseTimeUtc = t.ExitTime, EntryPrice = t.Entry, ClosePrice = t.Exit, NetProfit = t.Net });
            }
            return l;
        }

        public int ForeignPositionsOnSymbol() { return Positions.Count(p => p.Label != OwnLabel); }
    }

    /// <summary>Builds small synthetic price series for the scenario tests.</summary>
    public sealed class Scenario
    {
        public readonly SortedDictionary<DateTime, M1> Rows = new SortedDictionary<DateTime, M1>();
        public double Spread;

        public static DateTime Utc(DateTime nyDate, int minuteOfDay, int second = 0)
        {
            return E5Calendar.ToUtc(nyDate.Date.AddMinutes(minuteOfDay).AddSeconds(second));
        }

        /// <summary>A quiet stretch: every minute opens and closes at <paramref name="price"/> and ranges +/- wiggle,
        /// so ATR is 2 x wiggle and no stop level (price +/- ATR) is touched.</summary>
        public Scenario Flat(DateTime nyDate, double price = 20000, double wiggle = 2, int fromMinute = 420, int toMinute = 1020)
        {
            for (int m = fromMinute; m < toMinute; m++)
            {
                var t = Utc(nyDate, m);
                Rows[t] = M1.Mid(t, price, price + wiggle, price - wiggle, price, Spread);
            }
            return this;
        }

        public Scenario Set(DateTime nyDate, int minute, double o, double h, double l, double c)
        {
            var t = Utc(nyDate, minute);
            Rows[t] = M1.Mid(t, o, h, l, c, Spread);
            return this;
        }

        public Scenario Remove(DateTime nyDate, int fromMinute, int toMinute)
        {
            for (int m = fromMinute; m < toMinute; m++) Rows.Remove(Utc(nyDate, m));
            return this;
        }

        public SimHost Host() { return new SimHost(Rows.Values.ToArray()); }
    }
}
