// Entry #5 (ATR-based breakout) for US index CFDs, for DEMO testing of fills.
//
// Rule, as backtested on 5-minute bars:
//   * At the close of every 5-minute bar, from the bar that closes at 09:30 New York onward, place a
//     buy stop one ATR(15, Wilder) above the close and a sell stop one ATR below it.
//   * The orders live for the next bar only, then are replaced with new levels.
//   * The first order to fill is the day's only trade. No stop loss and no target.
//   * The position is closed at 16:00 New York.
//
// Attach to a 5-minute chart of NAS100 or US500. The log prints the planned level, the actual fill and
// the difference, which is what the demo run is meant to measure.
//
// Not compiled or run by the author of this file: build it in cTrader Automate and test on a demo account first.
using System;
using System.Linq;
using cAlgo.API;
using cAlgo.API.Indicators;

namespace cAlgo.Robots
{
    [Robot(TimeZone = TimeZones.UTC, AccessRights = AccessRights.None)]
    public class Entry5OpenBreakout : Robot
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

        private const string Label = "Entry5";
        private AverageTrueRange _atr;
        private TimeZoneInfo _ny;
        private DateTime _tradedDay = DateTime.MinValue;   // New York date of the last entry
        private double _buyLevel, _sellLevel;
        private int _barMinutes;

        protected override void OnStart()
        {
            _atr = Indicators.AverageTrueRange(AtrLength, MovingAverageType.WilderSmoothing);
            try { _ny = TimeZoneInfo.FindSystemTimeZoneById("America/New_York"); }
            catch { _ny = TimeZoneInfo.FindSystemTimeZoneById("Eastern Standard Time"); }
            _barMinutes = (int)Math.Round((Bars.OpenTimes.Last(0) - Bars.OpenTimes.Last(1)).TotalMinutes);
            if (_barMinutes != 5)
                Print("Warning: the rule was tested on 5-minute bars; this chart has {0}-minute bars.", _barMinutes);
            Positions.Opened += OnPositionOpened;
            Timer.Start(TimeSpan.FromSeconds(1));
        }

        private DateTime NyNow() { return TimeZoneInfo.ConvertTimeFromUtc(Server.TimeInUtc, _ny); }

        private Position MyPosition()
        {
            return Positions.FirstOrDefault(p => p.Label == Label && p.SymbolName == SymbolName);
        }

        private void CancelOrders()
        {
            foreach (var o in PendingOrders.Where(o => o.Label == Label && o.SymbolName == SymbolName).ToArray())
                CancelPendingOrder(o);
        }

        // A new bar has just opened; the previous bar (index 1) is complete.
        protected override void OnBar()
        {
            CancelOrders();
            var ny = NyNow();
            int minute = ny.Hour * 60 + ny.Minute;
            bool weekday = ny.DayOfWeek != DayOfWeek.Saturday && ny.DayOfWeek != DayOfWeek.Sunday;
            // The new bar must lie wholly inside the session.
            bool inSession = weekday && minute >= OpenMinute && minute + _barMinutes <= CloseMinute;
            if (!inSession || MyPosition() != null || _tradedDay == ny.Date)
                return;

            double atr = _atr.Result.Last(1);
            double close = Bars.ClosePrices.Last(1);
            if (double.IsNaN(atr) || atr <= 0)
                return;
            _buyLevel = Math.Round(close + AtrMultiple * atr, Symbol.Digits);
            _sellLevel = Math.Round(close - AtrMultiple * atr, Symbol.Digits);
            double volume = Symbol.NormalizeVolumeInUnits(Symbol.QuantityToVolumeInUnits(Quantity));

            // If the market has already gapped through a level, the backtest fills at the open.
            if (Symbol.Ask >= _buyLevel) { ExecuteMarketOrder(TradeType.Buy, SymbolName, volume, Label); return; }
            if (Symbol.Bid <= _sellLevel) { ExecuteMarketOrder(TradeType.Sell, SymbolName, volume, Label); return; }
            PlaceStopOrder(TradeType.Buy, SymbolName, volume, _buyLevel, Label);
            PlaceStopOrder(TradeType.Sell, SymbolName, volume, _sellLevel, Label);
        }

        private void OnPositionOpened(PositionOpenedEventArgs args)
        {
            var p = args.Position;
            if (p.Label != Label || p.SymbolName != SymbolName)
                return;
            CancelOrders();                                    // one trade a day: remove the other side
            _tradedDay = NyNow().Date;
            double level = p.TradeType == TradeType.Buy ? _buyLevel : _sellLevel;
            double worse = p.TradeType == TradeType.Buy ? p.EntryPrice - level : level - p.EntryPrice;
            Print("FILL {0} {1} level {2} filled {3} slippage {4:F2} points ({5:F2} bp) spread {6:F2} at {7:HH:mm:ss} NY",
                SymbolName, p.TradeType, level, p.EntryPrice, worse, worse / p.EntryPrice * 1e4, Symbol.Spread, NyNow());
        }

        // Close at the session end, and never hold past it.
        protected override void OnTimer()
        {
            var p = MyPosition();
            if (p == null)
                return;
            var ny = NyNow();
            if (ny.Hour * 60 + ny.Minute >= CloseMinute || ny.Date != _tradedDay)
            {
                var r = ClosePosition(p);
                if (r.IsSuccessful)
                    Print("EXIT {0} {1} entry {2} exit {3} net {4:F2} {5}", SymbolName, p.TradeType, p.EntryPrice,
                        r.Position.CurrentPrice, r.Position.NetProfit, Account.Asset.Name);
            }
        }

        protected override void OnStop()
        {
            CancelOrders();
        }
    }
}
