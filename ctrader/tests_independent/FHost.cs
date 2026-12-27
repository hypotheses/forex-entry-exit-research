// Independent simulated broker: one-second clock, scripted quotes, server-side matching and expiry,
// hooks to reject / race any request. Not derived from the author's SimHost.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using cAlgo.Robots;

namespace Entry5.IndependentTests
{
    public sealed class O { public long Id; public bool Buy; public double Vol, Price; public DateTime? Expiry; public string Label, Symbol; }
    public sealed class P { public long Id; public bool Buy; public double Vol, Entry; public DateTime EntryTime; public string Label, Symbol; }
    public sealed class Tr { public long PositionId; public bool Buy; public double Vol, Entry, Exit, Net; public DateTime EntryTime, ExitTime; public string Label; }

    public sealed class FHost : IEntry5Host
    {
        public const string Own = "Entry5";
        static readonly TimeZoneInfo Tz = TimeZoneInfo.FindSystemTimeZoneById("America/New_York");
        public static DateTime U(string ny) { var d = DateTime.ParseExact(ny, new[] { "yyyy-MM-dd HH:mm:ss", "yyyy-MM-dd HH:mm:ss.f" }, CultureInfo.InvariantCulture, DateTimeStyles.None); return TimeZoneInfo.ConvertTimeToUtc(DateTime.SpecifyKind(d, DateTimeKind.Unspecified), Tz); }
        public static DateTime Ny(DateTime utc) { return TimeZoneInfo.ConvertTimeFromUtc(utc, Tz); }

        // config
        public string Sym = "NAS100", Tf = "Minute5"; public bool Five = true, Live, Netting; public int Dg = 1;
        public double VMin = 0.1, VStep = 0.1, Lot = 1.0;
        public double SlipIn, SlipOut;
        public bool ExpiryEnforced = true, Frozen, TimerOn = true, BarsEnabled = true, FillEvents = true, HidePositions;
        public Func<DateTime, bool> OpenAt = t => true;               // is the market really open at utc t
        public Func<DateTime, TimeSpan> Ttc = t => TimeSpan.FromDays(1);
        public bool ReportOpen = true;
        public Func<DateTime, (double close, double atr)> BarFn = t => (27800.0, 40.0);
        public Func<DateTime, DateTime> LastBarOpenFn;                // null: bar open - 5 min
        public Func<bool, string> PlaceHook; public Func<bool, string> MarketHook; public Func<O, string> CancelHook; public Func<P, string> CloseHook;
        public Action<string> PrintHook; public Func<DateTime, DateTime> ClockSkew = t => t;
        public bool BothFillRace;                                     // opposite stop fills before the bot's cancel lands

        // state
        public DateTime Now; public double BidV = 27800.0, AskV = 27801.2;
        public DateTime BarOpen, LastOpen; public double LastClose = double.NaN, LastAtr = double.NaN;
        public readonly List<O> Orders = new List<O>(); public readonly List<P> Positions = new List<P>(); public readonly List<Tr> History = new List<Tr>();
        public readonly List<string> Log = new List<string>(); public readonly List<string> Calls = new List<string>();
        public readonly List<Entry5Logic> Logics = new List<Entry5Logic>();
        public readonly SortedDictionary<DateTime, List<Action>> Script = new SortedDictionary<DateTime, List<Action>>();
        public readonly List<E5Position> PendingEvents = new List<E5Position>();
        long _id = 100; DateTime _next;
        public Entry5Logic L { get { return Logics.Count > 0 ? Logics[0] : null; } }

        public FHost(string nyStart) { Now = U(nyStart); _next = Now; }
        public Entry5Logic Start(E5Settings s = null) { var l = new Entry5Logic(this, s ?? new E5Settings()); Logics.Add(l); l.OnStart(); return l; }
        public void Kill() { Logics.Clear(); }
        public void Stop() { foreach (var l in Logics.ToArray()) l.OnStop(); Logics.Clear(); }
        public void At(string ny, Action a) { var t = U(ny); if (!Script.ContainsKey(t)) Script[t] = new List<Action>(); Script[t].Add(a); }
        public void Quote(string ny, double bid, double ask) { At(ny, () => { BidV = bid; AskV = ask; }); }

        public List<P> OwnP { get { return Positions.Where(p => p.Label == Own && p.Symbol == Sym).ToList(); } }
        public List<O> OwnO { get { return Orders.Where(p => p.Label == Own && p.Symbol == Sym).ToList(); } }
        public int Entries(string nyDate) { return Positions.Where(p => p.Label == Own && p.Symbol == Sym).Select(p => p.EntryTime).Concat(History.Where(t => t.Label == Own).Select(t => t.EntryTime)).Count(t => Ny(t).ToString("yyyy-MM-dd") == nyDate); }
        public IEnumerable<string> Lines(string evt, string contains = null) { return Log.Where(l => l.StartsWith("E5|" + evt + "|") && (contains == null || l.Contains(contains))); }
        public int N(string evt, string contains = null) { return Lines(evt, contains).Count(); }
        public int CallsN(string prefix) { return Calls.Count(c => c.Split(' ')[1].StartsWith(prefix)); }
        public int CallsAfter(string ny, string prefix) { var t = U(ny); return Calls.Count(c => DateTime.Parse(c.Split(' ')[0], CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind) >= t && c.Split(' ')[1].StartsWith(prefix)); }
        void Call(string what) { Calls.Add(Now.ToString("o") + " " + what); }

        /// <summary>Process every whole second from the cursor up to (not including) the New York time given.</summary>
        public void Run(string nyTo)
        {
            var to = U(nyTo);
            while (_next < to) { Second(_next); _next = _next.AddSeconds(1); }
            Now = to;
        }

        public void Second(DateTime t)
        {
            Now = t;
            Expire();
            List<Action> acts;
            if (Script.TryGetValue(t, out acts)) foreach (var a in acts) a();
            Match();
            Deliver();
            if (t.Second == 0 && t.Minute % 5 == 0 && BarsEnabled && OpenAt(t)) BarEvent(t);
            if (TimerOn) TimerEvent();
        }

        public void Expire() { if (ExpiryEnforced) Orders.RemoveAll(o => o.Expiry.HasValue && o.Expiry.Value <= Now); }

        public void BarEvent(DateTime barOpen)
        {
            BarOpen = barOpen; LastOpen = LastBarOpenFn != null ? LastBarOpenFn(barOpen) : barOpen.AddMinutes(-5);
            var b = BarFn(LastOpen); LastClose = b.close; LastAtr = b.atr;
            if (!Frozen) foreach (var l in Logics.ToArray()) l.OnBar();
            Deliver();
        }
        public void TimerEvent() { if (!Frozen) foreach (var l in Logics.ToArray()) l.OnTimer(); Deliver(); }

        /// <summary>Server-side matching against the current quote.</summary>
        public void Match()
        {
            if (!OpenAt(Now)) return;
            foreach (var o in Orders.ToArray())
            {
                if (!Orders.Contains(o) || o.Symbol != Sym) continue;
                bool hit = o.Buy ? AskV >= o.Price : BidV <= o.Price;
                if (!hit) continue;
                Orders.Remove(o);
                double px = o.Buy ? Math.Max(o.Price, AskV) + SlipIn : Math.Min(o.Price, BidV) - SlipIn;
                var p = Open(o.Buy, o.Vol, px, o.Label, o.Symbol);
                if (o.Label == Own && o.Symbol == Sym) QueueEvent(p, o.Buy, o.Vol, px);
                if (!BothFillRace) Deliver();
            }
        }

        void QueueEvent(P p, bool buy, double vol, double px)
        {
            PendingEvents.Add(new E5Position { Id = p != null ? p.Id : _id++, IsBuy = buy, Volume = vol, EntryPrice = px, EntryTimeUtc = Now });
        }

        public void Deliver()
        {
            if (Frozen || !FillEvents) { if (!FillEvents) PendingEvents.Clear(); return; }
            while (PendingEvents.Count > 0)
            {
                var e = PendingEvents[0]; PendingEvents.RemoveAt(0);
                foreach (var l in Logics.ToArray()) l.OnPositionOpened(e);
            }
        }

        public P Open(bool buy, double vol, double px, string label, string symbol = null)
        {
            symbol = symbol ?? Sym;
            if (Netting)
            {
                var ex = Positions.FirstOrDefault(x => x.Symbol == symbol);
                if (ex != null)
                {
                    if (ex.Buy == buy) { ex.Entry = (ex.Entry * ex.Vol + px * vol) / (ex.Vol + vol); ex.Vol = Math.Round(ex.Vol + vol, 8); return ex; }
                    double cv = Math.Min(ex.Vol, vol);
                    History.Add(new Tr { PositionId = ex.Id, Buy = ex.Buy, Vol = cv, Entry = ex.Entry, Exit = px, EntryTime = ex.EntryTime, ExitTime = Now, Label = ex.Label, Net = (ex.Buy ? px - ex.Entry : ex.Entry - px) * cv });
                    ex.Vol = Math.Round(ex.Vol - cv, 8); if (ex.Vol <= 1e-9) Positions.Remove(ex);
                    vol = Math.Round(vol - cv, 8); if (vol <= 1e-9) return null;
                }
            }
            var p = new P { Id = _id++, Buy = buy, Vol = vol, Entry = px, EntryTime = Now, Label = label, Symbol = symbol };
            Positions.Add(p); return p;
        }
        public O AddOrder(bool buy, double vol, double price, DateTime? expiry, string label = Own, string symbol = null)
        { var o = new O { Id = _id++, Buy = buy, Vol = vol, Price = price, Expiry = expiry, Label = label, Symbol = symbol ?? Sym }; Orders.Add(o); return o; }
        public void ManualClose(P p) { Positions.Remove(p); History.Add(new Tr { PositionId = p.Id, Buy = p.Buy, Vol = p.Vol, Entry = p.Entry, Exit = p.Buy ? BidV : AskV, EntryTime = p.EntryTime, ExitTime = Now, Label = p.Label, Net = 0 }); }

        // ---- IEntry5Host
        public DateTime UtcNow { get { return ClockSkew(Now); } }
        public DateTime BarOpenTimeUtc { get { return BarOpen; } }
        public DateTime LastBarOpenTimeUtc { get { return LastOpen; } }
        public double LastBarClose { get { return LastClose; } }
        public double LastBarAtr { get { return LastAtr; } }
        public bool IsFiveMinuteChart { get { return Five; } }
        public string TimeFrameName { get { return Tf; } }
        public double Bid { get { return BidV; } }
        public double Ask { get { return AskV; } }
        public double Spread { get { return AskV - BidV; } }
        public string SymbolName { get { return Sym; } }
        public int Digits { get { return Dg; } }
        public double VolumeMin { get { return VMin; } }
        public double VolumeStep { get { return VStep; } }
        public double QuantityToVolume(double lots) { return lots * Lot; }
        public bool IsLiveAccount { get { return Live; } }
        public bool IsNettingAccount { get { return Netting; } }
        public string AccountCurrency { get { return "USD"; } }
        public bool MarketIsOpen { get { return !ReportOpen || OpenAt(Now); } }
        public TimeSpan TimeTillMarketClose { get { return Ttc(Now); } }
        public void Print(string line) { if (PrintHook != null) PrintHook(line); Log.Add(line); }
        static E5Result Fail(string e) { return new E5Result { Ok = false, Error = e }; }

        public E5Result PlaceStopOrder(bool buy, double volume, double price, DateTime expiryUtc)
        {
            Call("place_" + (buy ? "buy" : "sell") + " " + volume.ToString(CultureInfo.InvariantCulture) + " " + price.ToString(CultureInfo.InvariantCulture) + " " + expiryUtc.ToString("o"));
            if (PlaceHook != null) { var e = PlaceHook(buy); if (e != null) { if (e == "THROW") throw new InvalidOperationException("host threw"); return Fail(e); } }
            if (!OpenAt(Now)) return Fail("MarketClosed");
            if (volume < VMin - 1e-12 || Math.Abs(volume / VStep - Math.Round(volume / VStep)) > 1e-6) return Fail("BadVolume");
            if (expiryUtc <= Now) return Fail("InvalidRequest: expiry in the past");
            if (Math.Abs(price * Math.Pow(10, Dg) - Math.Round(price * Math.Pow(10, Dg))) > 1e-6) return Fail("InvalidRequest: price off tick");
            AddOrder(buy, volume, price, expiryUtc);
            return new E5Result { Ok = true };
        }
        public E5Result MarketOrder(bool buy, double volume)
        {
            Call("market_" + (buy ? "buy" : "sell") + " " + volume.ToString(CultureInfo.InvariantCulture));
            string e = MarketHook != null ? MarketHook(buy) : null;
            if (e != null && e != "TIMEOUT_BUT_FILLED") return Fail(e);
            if (!OpenAt(Now)) return Fail("MarketClosed");
            if (volume < VMin - 1e-12) return Fail("BadVolume");
            double px = buy ? AskV + SlipIn : BidV - SlipIn;
            var p = Open(buy, volume, px, Own);
            if (e == "TIMEOUT_BUT_FILLED") { if (FillEvents) QueueEvent(p, buy, volume, px); return Fail("Timeout"); }
            var ev = new E5Position { Id = p.Id, IsBuy = buy, Volume = volume, EntryPrice = px, EntryTimeUtc = Now };
            return new E5Result { Ok = true, Position = ev };
        }
        public E5Result CancelPendingOrder(long orderId)
        {
            var o = Orders.FirstOrDefault(x => x.Id == orderId);
            Call("cancel " + orderId + (o == null ? " (gone)" : " " + (o.Buy ? "buy" : "sell") + " label=" + o.Label));
            if (o != null && CancelHook != null) { var e = CancelHook(o); if (e != null) return Fail(e); }
            if (o == null) return new E5Result { Ok = true };     // as the cTrader adapter does
            if (o.Label != Own) throw new InvalidOperationException("bot cancelled a foreign order");
            Orders.Remove(o);
            return new E5Result { Ok = true };
        }
        public E5Result ClosePosition(long positionId)
        {
            var p = Positions.FirstOrDefault(x => x.Id == positionId);
            Call("close " + positionId);
            if (p == null) return Fail("position not found");
            if (p.Label != Own) throw new InvalidOperationException("bot closed a foreign position");
            if (CloseHook != null) { var e = CloseHook(p); if (e != null) { if (e == "THROW") throw new InvalidOperationException("close threw"); return Fail(e); } }
            if (!OpenAt(Now)) return Fail("MarketClosed");
            double px = p.Buy ? BidV - SlipOut : AskV + SlipOut;
            double net = (p.Buy ? px - p.Entry : p.Entry - px) * p.Vol;
            Positions.Remove(p);
            History.Add(new Tr { PositionId = p.Id, Buy = p.Buy, Vol = p.Vol, Entry = p.Entry, Exit = px, EntryTime = p.EntryTime, ExitTime = Now, Label = p.Label, Net = net });
            return new E5Result { Ok = true, Price = px, NetProfit = net };
        }
        public IList<E5Position> OwnPositions()
        {
            if (HidePositions) return new List<E5Position>();
            return OwnP.Select(p => new E5Position { Id = p.Id, IsBuy = p.Buy, Volume = p.Vol, EntryPrice = p.Entry, EntryTimeUtc = p.EntryTime }).ToList();
        }
        public IList<E5Order> OwnPendingOrders() { return OwnO.Select(o => new E5Order { Id = o.Id, IsBuy = o.Buy, Volume = o.Vol, Price = o.Price, ExpiryUtc = o.Expiry }).ToList(); }
        public Func<bool> HistoryThrows;
        public IList<E5ClosedTrade> OwnClosedTrades(DateTime d)
        {
            if (HistoryThrows != null && HistoryThrows()) throw new InvalidOperationException("history threw");
            return History.Where(t => t.Label == Own && Ny(t.EntryTime).Date == d.Date).Select(t => new E5ClosedTrade { PositionId = t.PositionId, IsBuy = t.Buy, EntryTimeUtc = t.EntryTime, CloseTimeUtc = t.ExitTime, EntryPrice = t.Entry, ClosePrice = t.Exit, NetProfit = t.Net }).ToList();
        }
        public int ForeignPositionsOnSymbol() { return Positions.Count(p => p.Symbol == Sym && p.Label != Own); }
    }
}
