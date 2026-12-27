"""Test of run_idx_demo_compare.py on SYNTHETIC bars (the real Dukascopy bars are not needed).

  python -m unittest research/src/test_demo_compare.py        (from the repository root)

Three synthetic days of 1-minute bid/ask bars, ask = bid + 0.5. Every minute is open = close = P,
high = P + 1, low = P - 1, so every 5-minute bar has a true range of 2 and ATR(15) is 2 until price jumps:
  Mon 2026-03-02  P = 100; at 09:33 the bid runs from 100 to 103 (ask high 103.5 >= buy stop 100 + 2 = 102)
                  -> backtest buys at 09:33 at the level 102 + 0.1 slippage = 102.1; P = 103 afterwards
  Tue 2026-03-03  at 10:02 the bid opens at 90, far below the sell stop
                  -> backtest sells at 10:02 at the minute's bid open 90 - 0.1 = 89.9; P = 90 afterwards
  Wed 2026-03-04  nothing happens -> no backtest trade
The matching log: Monday the bot buys at 09:33:20 at 102.4; Tuesday it only plans; Wednesday it sells
(the backtest does not); Thursday is in the log but not in the bars.
"""
import contextlib
import io
import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_idx_demo_compare as dc  # noqa: E402


def synthetic_bars():
    idx = pd.date_range("2026-03-02 00:00", "2026-03-04 16:59", freq="1min", tz="America/New_York")
    jump, drop = pd.Timestamp("2026-03-02 09:33", tz=idx.tz), pd.Timestamp("2026-03-03 10:02", tz=idx.tz)
    p = np.where(idx < jump, 100.0, np.where(idx < drop, 103.0, 90.0))
    b = pd.DataFrame({"bo": p, "bh": p + 1, "bl": p - 1, "bc": p}, index=idx)
    b.loc[jump, ["bo", "bh", "bl", "bc"]] = [100.0, 103.0, 99.0, 103.0]
    for c in ("o", "h", "l", "c"):
        b["a" + c] = b["b" + c] + 0.5
    return b.tz_convert("UTC")


def plan(d, t="09:30:00"):
    return f"E5|PLAN|v1|date={d}|time={t}|close=100.0|atr=2.0|buy=102.0|sell=98.0|bid=99.9|ask=100.4|expiry=09:35:00"


def fill(d, t, side, px):
    return (f"E5|FILL|v1|date={d}|time={t}|symbol=NAS100|side={side}|kind=stop|level={px}|ref={px}|fill={px}|"
            "gap_pts=0.00|gap_bp=0.00|spread_pts=0.5|vol_units=0.1")


def exit_(d, side, px):
    return (f"E5|EXIT|v1|date={d}|time=15:59:01|symbol=NAS100|side={side}|reason=session|entry=0|ref={px}|exit={px}|"
            "gap_pts=0.00|gap_bp=0.00|spread_pts=0.5|net=0.00|ccy=USD")


def log(monday_fill):
    return "\n".join([
        "02/03/2026 14:00:00.000 | Info | E5|START|v1|symbol=NAS100|tf=Minute5|qty=0.1|vol_units=0.1|atr_len=15|atr_mult=1|"
        "open=570|close=960|account=demo|netting=false|recovered=none",
        plan("2026-03-02"), monday_fill, exit_("2026-03-02", "BUY", 103.0),
        plan("2026-03-03"), plan("2026-03-03", "09:35:00"),
        plan("2026-03-04"), fill("2026-03-04", "11:00:05", "SELL", 89.5), exit_("2026-03-04", "SELL", 90.5),
        "E5|SKIP|v1|date=2026-03-05|time=09:30:00|reason=holiday"])


class DemoCompare(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.real = dc.data.load_bars

        def fake(pair, include_holdout=False, minutes=5):
            self.calls.append((pair, include_holdout, minutes))
            return synthetic_bars(), None

        dc.data.load_bars = fake

    def tearDown(self):
        dc.data.load_bars = self.real

    def run_log(self, text, mapping=None):
        r = dc.compare(dc.fr.parse(text)["events"], mapping)
        return r.set_index("date"), dc.summarise(r), dc.format_report(r)

    def test_same_side_same_minute(self):
        r, s, text = self.run_log(log(fill("2026-03-02", "09:33:20", "BUY", 102.4)))
        self.assertEqual(self.calls, [("usatechidxusd", True, 1)])        # NAS100 -> usatechidxusd, holdout included
        self.assertEqual(list(r.status), ["both", "backtest only", "bot only", "no bars"])
        mon, tue, wed = r.loc["2026-03-02"], r.loc["2026-03-03"], r.loc["2026-03-04"]
        self.assertEqual((mon.bt_side, mon.bt_minute, mon.bot_side, mon.bot_minute, mon.bot_time), (1, 573, 1, 573, "09:33:20"))
        self.assertAlmostEqual(mon.bt_price, 102.1)                        # buy stop 100 + ATR 2, + 0.1 slippage
        self.assertTrue(mon.same_side and mon.same_minute)
        self.assertAlmostEqual(mon.diff_bp, (102.4 - 102.1) / 102.1 * 1e4)  # +29.38 bp, bot paid more
        self.assertEqual((tue.bt_side, tue.bt_minute), (-1, 602))
        self.assertAlmostEqual(tue.bt_price, 89.9)                         # gapped through: bid open 90 - 0.1
        self.assertTrue(pd.isna(tue.bot_side) and pd.isna(wed.bt_side))
        self.assertEqual((wed.bot_side, wed.bot_minute, wed.bot_price), (-1, 660, 89.5))
        self.assertEqual((s["days"], s["both_traded"], s["same_side_share"], s["same_side_and_minute_share"]), (4, 1, 1.0, 1.0))
        self.assertAlmostEqual(s["mean_diff_bp"], 29.382957884427)
        self.assertEqual(s["backtest_only"], ["2026-03-03 NAS100"])
        self.assertEqual(s["bot_only"], ["2026-03-04 NAS100"])
        self.assertEqual(s["no_bars"], ["2026-03-05 NAS100"])
        self.assertIn("2026-03-02 NAS100   both           | BUY  09:33     102.10 | BUY  09:33:20     102.40 | side+min    +29.38", text)
        self.assertIn("same side 100%; same side and same entry minute 100%", text)
        self.assertIn("Backtest traded, bot did not: 2026-03-03 NAS100", text)
        self.assertIn("Bot traded, backtest did not: 2026-03-04 NAS100", text)

    def test_same_side_later_minute_and_other_side(self):
        r, s, _ = self.run_log(log(fill("2026-03-02", "09:36:00", "BUY", 103.6)))
        self.assertEqual((s["same_side_share"], s["same_side_and_minute_share"]), (1.0, 0.0))
        self.assertAlmostEqual(s["mean_diff_bp"], (103.6 - 102.1) / 102.1 * 1e4)
        r, s, text = self.run_log(log(fill("2026-03-02", "09:33:20", "SELL", 99.0)))
        self.assertEqual((s["same_side_share"], s["same_side_and_minute_share"], s["mean_diff_bp"]), (0.0, 0.0, None))
        self.assertIn("OTHER SIDE", text)

    def test_mapping_and_cli(self):
        text = log(fill("2026-03-02", "09:33:20", "BUY", 102.4)).replace("NAS100", "TECHX")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            r = dc.compare(dc.fr.parse(text)["events"])
        self.assertEqual(len(r), 0)
        self.assertIn("--map TECHX=<pair>", out.getvalue())
        r, s, _ = self.run_log(text, {"TECHX": "usatechidxusd"})
        self.assertEqual(s["both_traded"], 1)
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "bot.log")
            with open(p, "w") as fh:
                fh.write(text)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                dc.main([p, "--map", "TECHX=usatechidxusd", "--csv", os.path.join(d, "o.csv")])
            self.assertIn("side+min", out.getvalue())
            self.assertEqual(len(pd.read_csv(os.path.join(d, "o.csv"))), 4)


if __name__ == "__main__":
    unittest.main()
