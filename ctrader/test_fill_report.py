"""Tests for fill_report.py on synthetic logs.   python -m unittest ctrader/test_fill_report.py"""
import contextlib
import io
import json
import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fill_report as fr  # noqa: E402

START = "E5|START|v1|symbol=%s|tf=Minute5|qty=0.1|vol_units=0.1|atr_len=15|atr_mult=1|open=570|close=960|account=demo|netting=false|recovered=none"


def plan(date, time="09:30:00", close=20000.0, sym="NAS100"):
    """Final format; sym=None gives the first draft's line without a symbol."""
    return "E5|PLAN|v1|date=%s|time=%s|%sclose=%s|atr=40.000|buy=%s|sell=%s|bid=%s|ask=%s|expiry=09:34:59" % (
        date, time, "symbol=%s|" % sym if sym else "", close, close + 40, close - 40, close - 0.5, close + 0.5)


def skip(date, reason="holiday", time="09:30:00", sym="NAS100"):
    return "E5|SKIP|v1|date=%s|time=%s|%sreason=%s" % (date, time, "symbol=%s|" % sym if sym else "", reason)


def warn(date, code, time="10:00:00", sym="NAS100", detail="x"):
    return "E5|WARN|v1|date=%s|time=%s|symbol=%s|code=%s|detail=%s" % (date, time, sym, code, detail)


def fill(date, time="09:31:00", sym="NAS100", side="BUY", kind="stop", ref=19999.0, px=20000.0, spread=2.0):
    return ("E5|FILL|v1|date=%s|time=%s|symbol=%s|side=%s|kind=%s|level=%s|ref=%s|fill=%s|gap_pts=9.99|gap_bp=9.99|"
            "spread_pts=%s|vol_units=0.1" % (date, time, sym, side, kind, ref, ref, px, spread))


def exit_(date, time="15:59:01", sym="NAS100", side="BUY", ref=20000.5, px=20000.0, spread=1.0, reason="session"):
    return ("E5|EXIT|v1|date=%s|time=%s|symbol=%s|side=%s|reason=%s|entry=20000.0|ref=%s|exit=%s|gap_pts=9.99|gap_bp=9.99|"
            "spread_pts=%s|net=1.00|ccy=USD" % (date, time, sym, side, reason, ref, px, spread))


def day(date, sym="NAS100", **kw):
    return [plan(date, sym=sym), fill(date, sym=sym, **kw), exit_(date, sym=sym)]


def put(path, text, **kw):
    with open(path, "w", **kw) as fh:
        fh.write(text)


def get(path):
    with open(path) as fh:
        return fh.read()


def rep(lines):
    return fr.report(fr.parse("\n".join(lines))["events"])


def check(r, cid):
    return next(c for c in r["checks"] if c["id"] == cid)


TWO = [START % "NAS100",
       plan("2027-01-04"), fill("2027-01-04", ref=19999.0, px=20000.0, spread=2.0),
       exit_("2027-01-04", ref=20000.5, px=20000.0, spread=1.0),
       plan("2027-01-05"), fill("2027-01-05", side="SELL", kind="market", ref=20002.0, px=20000.0, spread=4.0),
       exit_("2027-01-05", side="SELL", ref=19999.0, px=20000.0, spread=2.0)]


class Parser(unittest.TestCase):
    def test_prefix_crlf_noise_and_extra_fields(self):
        text = ("just some text\r\n"
                "04/01/2027 14:12:41.480 | Info | " + START % "NAS100" + "\r\n"
                "04/01/2027 14:30:00.100 | Info | " + plan("2027-01-04") + "|future_field=1\r\n"
                "\r\n"
                "04/01/2027 14:31:00.200 | Info | Order filled | not ours\r\n"
                "   " + fill("2027-01-04") + "|extra=abc   \r\n"
                "04/01/2027 20:59:01.000 | Info | " + exit_("2027-01-04") + "\r\n")
        p = fr.parse(text)
        self.assertEqual([e["event"] for e in p["events"]], ["START", "PLAN", "FILL", "EXIT"])
        self.assertEqual(p["errors"], [])
        self.assertEqual(p["events"][2]["fields"]["extra"], "abc")
        self.assertEqual(p["events"][2]["fields"]["vol_units"], "0.1")
        r = fr.report(p["events"])
        self.assertEqual(r["overall"]["trades"], 1)
        self.assertTrue(r["all_pass"])

    def test_two_instances_mixed_in_one_paste(self):
        d = "2027-01-04"
        lines = [START % "NAS100", START % "US500", plan(d), plan(d, sym="US500", close=5000.0), skip("2027-01-01", sym="US500"),
                 fill(d, sym="US500", px=5000.0, ref=5000.0), fill(d), warn(d, "order_rejected", sym="US500"),
                 exit_(d), exit_(d, sym="US500", ref=5001.0, px=5001.0)]
        r = rep(lines)
        self.assertTrue(r["all_pass"])
        self.assertEqual([(t["symbol"], t["plan_close"]) for t in r["trades"]], [("NAS100", 20000.0), ("US500", 5000.0)])
        self.assertEqual(r["symbols"]["US500"]["skipped_by_reason"], {"holiday": 1})
        self.assertEqual(r["symbols"]["US500"]["warnings_by_code"], {"order_rejected": 1})
        self.assertEqual(r["symbols"]["NAS100"]["warnings_by_code"], {})

    def test_first_draft_lines_without_symbol_take_the_nearest_one(self):
        d = "2027-01-04"
        lines = ([START % "NAS100", plan(d, sym=None), fill(d), exit_(d), START % "US500", plan(d, sym=None),
                  fill(d, sym="US500"), exit_(d, sym="US500")])
        ev = fr.parse("\n".join(lines))["events"]
        self.assertEqual([e["symbol"] for e in ev if e["event"] == "PLAN"], ["NAS100", "US500"])
        # no START at all: the PLAN takes the symbol of the FILL that follows it
        ev = fr.parse("\n".join([plan(d, sym=None), fill(d, sym="US30")]))["events"]
        self.assertEqual(ev[0]["symbol"], "US30")
        self.assertEqual(fr.parse(plan(d, sym=None))["events"][0]["symbol"], "UNKNOWN")

    def test_duplicates_from_overlapping_copies(self):
        a, b = [START % "NAS100"] + day("2027-01-04"), day("2027-01-04") + day("2027-01-05")
        r = rep(a + b)
        self.assertEqual(r["overall"]["trades"], 2)
        self.assertTrue(check(r, "one_fill_per_day")["pass"])
        # the same SKIP text from two different symbols is two events, not a duplicate
        old = skip("2027-01-01", sym=None)
        r = rep([START % "NAS100", old, START % "US500", old, skip("2027-01-01", sym="US500")])
        self.assertEqual(r["overall"]["skipped_by_reason"], {"holiday": 2})
        self.assertEqual(r["symbols"]["US500"]["skipped_by_reason"], {"holiday": 1})

    def test_out_of_order_files_and_overlap(self):
        with tempfile.TemporaryDirectory() as d:
            p1, p2 = os.path.join(d, "late.log"), os.path.join(d, "early.log")
            put(p1, "\r\n".join([START % "NAS100"] + day("2027-01-05") + day("2027-01-06")), newline="")
            put(p2, "\n".join([START % "NAS100"] + day("2027-01-04") + day("2027-01-05")))
            events, errors = fr.parse_files([p1, p2])
            r = fr.report(events)
            self.assertEqual([t["date"] for t in r["trades"]], ["2027-01-04", "2027-01-05", "2027-01-06"])
            self.assertTrue(r["all_pass"])
            out, js = os.path.join(d, "t.csv"), os.path.join(d, "t.json")
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                code = fr.main([p1, p2, "--csv", out, "--json", js])
            self.assertEqual(code, 0)
            self.assertIn("REAL COST", buf.getvalue())
            self.assertEqual(len(get(out).strip().splitlines()), 4)
            self.assertEqual(json.loads(get(js))["overall"]["trades"], 3)

    def test_bad_lines_are_reported_not_fatal(self):
        p = fr.parse("\n".join(["E5|BOGUS|v1|x=1", "E5|FILL|v1|date=|time=|symbol=NAS100", "E5|", fill("2027-01-04").replace("|v1|", "|v2|"),
                                warn("2027-01-04", "order_rejected", detail="a | b")]))
        self.assertEqual([e["error"] for e in p["errors"]],
                         ["unknown event", "missing or bad date/time", "unknown event", "version is not v1 (line used anyway)"])
        self.assertEqual([e["event"] for e in p["events"]], ["FILL", "WARN"])
        self.assertEqual(p["events"][1]["fields"]["detail"], "a|b")
        self.assertEqual(fr.num(""), None)
        self.assertEqual(fr.num("1,5"), None)
        self.assertEqual(fr.num("27800.5"), 27800.5)

    def test_aliases(self):
        for s, want in (("NAS100", "NAS100"), ("USTEC", "NAS100"), ("US100.cash", "NAS100"), ("NDX", "NAS100"), ("US500", "SP500"),
                        ("SPX500", "SP500"), ("SP500", "SP500"), ("US30", "US30"), ("DJ30", "US30"), ("WS30", "US30"), ("GER40", None)):
            self.assertEqual(fr.instrument(s), want, s)


class Safety(unittest.TestCase):
    def one(self, lines, cid, date):
        r = rep([START % "NAS100"] + day("2027-01-04") + lines)
        failed = [c["id"] for c in r["checks"] if not c["pass"]]
        self.assertEqual(failed, [cid])
        self.assertEqual([o["date"] for o in check(r, cid)["offenders"]], [date])
        self.assertFalse(r["all_pass"])

    def test_clean_log_passes_everything(self):
        r = rep([START % "NAS100"] + day("2027-01-04") + day("2027-01-05"))
        self.assertTrue(all(c["pass"] for c in r["checks"]))
        self.assertEqual(len(r["checks"]), 7)

    def test_two_fills_on_a_day(self):
        d = "2027-01-05"
        self.one([plan(d), fill(d, "09:31:00"), fill(d, "09:31:05", side="SELL"), exit_(d, "09:31:09", side="SELL"), exit_(d)],
                 "one_fill_per_day", d)

    def test_two_fills_on_a_day_other_symbol_is_fine(self):
        r = rep([START % "NAS100"] + day("2027-01-04") + [START % "US500"] + day("2027-01-04", sym="US500"))
        self.assertTrue(r["all_pass"])

    def test_fill_without_exit(self):
        self.one([plan("2027-01-05"), fill("2027-01-05")] + day("2027-01-06"), "fill_has_exit", "2027-01-05")

    def test_exit_after_1600(self):
        d = "2027-01-05"
        self.one([plan(d), fill(d), exit_(d, "16:01:00")], "exit_by_1600", d)
        r = rep([START % "NAS100", plan(d), fill(d), exit_(d, "16:00:59")])
        self.assertTrue(r["all_pass"])

    def test_exit_on_a_later_date(self):
        self.one([plan("2027-01-05"), fill("2027-01-05"), exit_("2027-01-06", "09:30:02", reason="stale")] + day("2027-01-06"),
                 "exit_by_1600", "2027-01-05")

    def test_fill_on_skip_day(self):
        d = "2027-01-05"
        self.one([skip(d, "half_day")] + day(d), "no_fill_on_skip_day", d)
        # already_traded after the day's trade (bot restarted) is not a fault
        r = rep([START % "NAS100"] + day(d)[:2] + [skip(d, "already_traded", "11:00:00"), exit_(d)])
        self.assertTrue(r["all_pass"])
        # ... but a FILL after it is
        r = rep([START % "NAS100", skip(d, "already_traded")] + day(d))
        self.assertFalse(check(r, "no_fill_on_skip_day")["pass"])

    def test_fill_after_1555(self):
        d = "2027-01-05"
        self.one([plan(d, "15:50:00"), fill(d, "15:55:00"), exit_(d)], "no_fill_after_1555", d)
        r = rep([START % "NAS100", plan(d, "15:50:00"), fill(d, "15:54:59"), exit_(d)])
        self.assertTrue(r["all_pass"])

    def test_plan_outside_window(self):
        d = "2027-01-05"
        self.one([plan(d, "09:25:00")] + day(d), "plan_in_window", d)
        self.one([plan(d, "15:55:00")], "plan_in_window", d)
        self.assertTrue(rep([START % "NAS100", plan(d, "09:30:00"), plan(d, "15:50:00")])["all_pass"])

    def test_critical_warnings(self):
        d = "2027-01-05"
        critical = ("close_failed", "both_filled", "late_fill", "position_left_open", "cancel_failed", "closed_externally", "exception")
        self.assertEqual(fr.CRITICAL_WARNS, critical)
        for code in critical:
            self.one([warn(d, code)], "no_critical_warn", d)
        other = ("order_rejected", "partial_fill", "orphan_order_cancelled", "wrong_timeframe", "late_start", "live_account",
                 "bad_parameters", "volume_below_min", "broker_early_close", "foreign_position", "stale_bar", "calendar_out_of_range",
                 "no_atr", "bad_quote", "market_closed", "late_bar")
        r = rep([START % "NAS100"] + [warn(d, c) for c in other] + [warn(d, "order_rejected", detail="attempt 2")])
        self.assertTrue(r["all_pass"])
        self.assertEqual(r["overall"]["warnings_by_code"], dict({c: 1 for c in other}, order_rejected=2))
        self.assertEqual(r["overall"]["critical_warnings_by_code"], {})
        self.assertEqual(r["notes"], [])
        r = rep([START % "NAS100", warn(d, "close_failed"), warn(d, "brand_new_code")])
        self.assertEqual(r["overall"]["critical_warnings_by_code"], {"close_failed": 1})
        self.assertEqual(r["overall"]["warnings_by_code"], {"brand_new_code": 1, "close_failed": 1})
        self.assertIn("brand_new_code", r["notes"][0])
        text = fr.format_report(r)
        self.assertIn("critical warnings: close_failed 1", text)
        self.assertIn("other warnings (counts only): brand_new_code 1", text)

    def test_exit_code(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.log")
            for lines, want in ((day("2027-01-04"), 0), ([fill("2027-01-04")], 1), (["nothing here"], 2)):
                put(p, "\n".join(lines))
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(fr.main([p]), want)


class Arithmetic(unittest.TestCase):
    """Two trades, both filled at 20000 so that 1 point = 0.5 bp:
         trade 1 BUY  stop:   ref 19999 fill 20000 -> entry gap 1 pt = 0.5 bp, spread 2 = 1.0 bp
                              exit ref 20000.5 exit 20000 -> exit gap 0.5 pt = 0.25 bp, spread 1 = 0.5 bp
         trade 2 SELL market: ref 20002 fill 20000 -> entry gap 2 pt = 1.0 bp, spread 4 = 2.0 bp
                              exit (buying back) ref 19999 exit 20000 -> exit gap 1 pt = 0.5 bp, spread 2 = 1.0 bp"""

    def setUp(self):
        self.r = rep(TWO)
        self.s = self.r["symbols"]["NAS100"]

    def test_days(self):
        self.assertEqual((self.s["days_seen"], self.s["days_traded"], self.s["days_skipped"], self.s["days_no_fill"]), (2, 2, 0, 0))
        r = rep(TWO + [plan("2027-01-06"), skip("2027-01-07")])
        s = r["symbols"]["NAS100"]
        self.assertEqual((s["days_seen"], s["days_traded"], s["days_skipped"], s["days_no_fill"]), (4, 2, 1, 1))
        self.assertEqual(s["skipped_by_reason"], {"holiday": 1})

    def test_gaps_are_recomputed_from_prices_not_the_rounded_fields(self):
        t1, t2 = self.r["trades"]
        self.assertAlmostEqual(t1["entry_gap_pts"], 1.0)
        self.assertAlmostEqual(t1["entry_gap_bp"], 0.5)
        self.assertAlmostEqual(t1["exit_gap_bp"], 0.25)
        self.assertAlmostEqual(t2["entry_gap_pts"], 2.0)
        self.assertAlmostEqual(t2["exit_gap_pts"], 1.0)
        self.assertAlmostEqual(t2["total_gap_bp"], 1.5)
        self.assertEqual((t1["plan_time"], t1["exit_time"], t2["kind"]), ("09:30:00", "15:59:01", "market"))

    def test_gap_statistics_by_kind(self):
        e = self.s["entry_gap"]
        self.assertEqual((e["all"]["n"], e["stop"]["n"], e["market"]["n"]), (2, 1, 1))
        self.assertAlmostEqual(e["all"]["pts"]["mean"], 1.5)
        self.assertAlmostEqual(e["all"]["bp"]["median"], 0.75)
        self.assertAlmostEqual(e["all"]["bp"]["p90"], 0.95)          # 0.5 + 0.9 * (1.0 - 0.5)
        self.assertAlmostEqual(e["all"]["bp"]["worst"], 1.0)
        self.assertAlmostEqual(e["stop"]["bp"]["mean"], 0.5)
        self.assertAlmostEqual(e["market"]["bp"]["mean"], 1.0)
        self.assertAlmostEqual(self.s["exit_gap"]["bp"]["mean"], 0.375)
        self.assertAlmostEqual(self.s["spread_entry"]["bp"]["mean"], 1.5)
        self.assertAlmostEqual(self.s["spread_entry"]["pts"]["median"], 3.0)
        self.assertAlmostEqual(self.s["spread_exit"]["bp"]["mean"], 0.75)

    def test_bottom_line(self):
        c = self.s["cost"]
        # 1.5/2 + 0.75/2 + 0.75 + 0.375 = 2.25 bp
        self.assertAlmostEqual(c["real_bp"], 2.25)
        # 1.27 bp spread + 2 x (0.1 point / 20000 = 0.05 bp) = 1.37 bp
        self.assertAlmostEqual(c["assumed_slip_bp_per_side"], 0.05)
        self.assertAlmostEqual(c["assumed_bp"], 1.37)
        self.assertAlmostEqual(c["diff_bp"], 0.88)
        # 0.88 bp x 250 trades = 220 bp = 2.2 % a year = $2,200 per $100,000
        self.assertAlmostEqual(c["diff_pct_per_year"], 2.2)
        self.assertAlmostEqual(c["diff_usd_per_100k_per_year"], 2200.0)
        self.assertAlmostEqual(self.r["overall"]["cost"]["real_bp"], 2.25)
        self.assertAlmostEqual(self.r["overall"]["cost"]["diff_bp"], 0.88)

    def test_sp500_unit_and_unknown_symbol(self):
        # SP500: unit 0.1, so 0.1 unit = 0.01 point; at 5000 that is 0.02 bp a side: 1.39 + 0.04 = 1.43
        lines = [START % "US500", plan("2027-01-04"), fill("2027-01-04", sym="US500", ref=5000.0, px=5000.0, spread=0.5),
                 exit_("2027-01-04", sym="US500", ref=5010.0, px=5010.0, spread=0.5)]
        c = rep(lines)["symbols"]["US500"]["cost"]
        self.assertAlmostEqual(c["assumed_bp"], 1.43)
        self.assertAlmostEqual(c["real_bp"], 0.25 / 5000 * 1e4 + 0.25 / 5010 * 1e4)
        # US30 at 40000: 0.71 + 2 x 0.025
        c = rep([x.replace("US500", "WS30").replace("5000.0", "40000.0") for x in lines])["symbols"]["WS30"]["cost"]
        self.assertAlmostEqual(c["assumed_bp"], 0.76)
        r = rep([x.replace("US500", "GER40") for x in lines])
        self.assertIsNone(r["symbols"]["GER40"]["cost"]["assumed_bp"])
        self.assertIsNone(r["overall"]["cost"]["diff_bp"])
        self.assertIsNotNone(r["overall"]["cost"]["real_bp"])

    def test_overall_assumption_is_trade_weighted(self):
        lines = TWO + [START % "US500", plan("2027-01-04"), fill("2027-01-04", sym="US500", ref=5000.0, px=5000.0, spread=0.5),
                       exit_("2027-01-04", sym="US500", ref=5010.0, px=5010.0, spread=0.5)]
        r = rep(lines)
        self.assertAlmostEqual(r["overall"]["cost"]["assumed_bp"], (2 * 1.37 + 1 * 1.43) / 3)
        self.assertEqual(r["overall"]["trades"], 3)
        self.assertEqual(r["overall"]["days_traded"], 3)             # symbol-days

    def test_confidence_interval_too_few(self):
        ci = self.s["ci95"]
        # total gaps 0.75 and 1.5 bp: mean 1.125, sd = 0.75 / sqrt(2)
        self.assertEqual((ci["n"], ci["too_few"], ci["low_bp"], ci["high_bp"]), (2, True, None, None))
        self.assertAlmostEqual(ci["mean_bp"], 1.125)
        self.assertAlmostEqual(ci["sd_bp"], 0.75 / math.sqrt(2))
        # (1.96 x 0.5303 / 0.25)^2 = 17.3 -> 18, but never fewer than 20
        self.assertEqual((ci["trades_needed"], ci["more_trades_needed"], ci["more_days_needed"]), (20, 18, 18))
        self.assertIn("too few trades", fr.format_report(self.r))

    def test_confidence_interval_25_trades(self):
        # 25 trades at 20000: entry gap 0 on 13 days and 4 points (2 bp) on 12 days, exit gap 0
        lines = [START % "NAS100"]
        for i in range(25):
            d = "2027-02-%02d" % (i + 1)
            lines += [plan(d), fill(d, ref=20000.0 - (4.0 if i % 2 else 0.0), px=20000.0), exit_(d, ref=20000.0, px=20000.0)]
        ci = rep(lines)["symbols"]["NAS100"]["ci95"]
        m = 24 / 25
        s = math.sqrt((13 * m * m + 12 * (2 - m) ** 2) / 24)          # 1.0198
        self.assertAlmostEqual(ci["mean_bp"], 0.96)
        self.assertAlmostEqual(ci["sd_bp"], s)
        self.assertFalse(ci["too_few"])
        self.assertAlmostEqual(ci["low_bp"], 0.96 - 1.96 * s / 5)
        self.assertAlmostEqual(ci["high_bp"], 0.96 + 1.96 * s / 5)
        self.assertEqual(ci["trades_needed"], 64)                    # (1.96 x 1.0198 / 0.25)^2 = 63.9
        self.assertEqual(ci["more_days_needed"], 39)

    def test_quantile(self):
        self.assertAlmostEqual(fr.quantile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11], 0.9), 10.0)
        self.assertAlmostEqual(fr.quantile([3.0, 1.0], 0.5), 2.0)
        self.assertIsNone(fr.quantile([], 0.9))


class Faults(unittest.TestCase):
    """Fault trades fail their check and stay out of the cost; TWO alone costs 2.25 bp (see Arithmetic)."""

    def same_cost_as_two(self, r, trades=2):
        self.assertAlmostEqual(r["overall"]["cost"]["real_bp"], 2.25)
        self.assertAlmostEqual(r["overall"]["cost"]["diff_bp"], 0.88)
        self.assertEqual(r["overall"]["trades"], trades)

    def test_both_filled(self):
        d = "2027-01-06"
        # the SELL is the second position: its EXIT (reason both_filled, side SELL) pairs with it by side,
        # the session EXIT (side BUY) with the first fill
        r = rep(TWO + [plan(d), fill(d, "09:31:10"), fill(d, "09:31:11", side="SELL", ref=19950.0, px=19900.0, spread=30.0),
                       warn(d, "both_filled", "09:31:11"),
                       exit_(d, "09:31:12", side="SELL", ref=19900.0, px=19990.0, spread=30.0, reason="both_filled"), exit_(d)])
        self.assertEqual([c["id"] for c in r["checks"] if not c["pass"]], ["one_fill_per_day", "no_critical_warn"])
        good, bad = [t for t in r["trades"] if t["date"] == d]
        self.assertEqual((good["side"], good["fault"], good["exit_reason"], good["exit_time"], good["exit_measured"]),
                         ("BUY", None, "session", "15:59:01", True))
        self.assertEqual((bad["side"], bad["fault"], bad["exit_reason"], bad["exit_time"], bad["exit_measured"]),
                         ("SELL", "both_filled", "both_filled", "09:31:12", False))
        self.assertIsNone(bad["total_gap_bp"])
        self.assertEqual([t["fault"] for t in r["fault_trades"]], ["both_filled"])
        o = r["overall"]
        self.assertEqual((o["trades"], o["fault_trades"], o["exits_measured"], o["days_traded"]), (3, 1, 3, 3))
        # third good trade: entry 1 pt = 0.5 bp, spread 1.0 bp, exit 0.25 bp, spread 0.5 bp (same as trade 1)
        self.assertAlmostEqual(o["cost"]["real_bp"], (1.0 + 2.0 + 1.0) / 3 / 2 + (0.5 + 1.0 + 0.5) / 3 / 2 + (0.5 + 1.0 + 0.5) / 3 + (0.25 + 0.5 + 0.25) / 3)
        self.assertAlmostEqual(o["entry_gap"]["all"]["bp"]["worst"], 1.0)        # not the fault's 25 bp
        self.assertIn("1 fault trade left out", fr.format_report(r))

    def test_second_fill_without_a_reason_is_an_extra_fill(self):
        d = "2027-01-06"
        r = rep(TWO + [plan(d), fill(d, ref=19999.0), exit_(d), fill(d, "11:00:00", ref=19000.0), exit_(d, "15:59:02")])
        self.assertEqual([t["fault"] for t in r["trades"]], [None, None, None, "extra_fill"])
        self.assertFalse(check(r, "one_fill_per_day")["pass"])
        self.assertEqual(r["overall"]["fault_trades"], 1)

    def test_late_fill(self):
        d = "2027-01-06"
        r = rep(TWO + [plan(d, "15:50:00"), fill(d, "15:55:01", ref=19000.0, px=20000.0), warn(d, "late_fill", "15:55:01"),
                       exit_(d, "15:55:02", ref=20500.0, px=20000.0, reason="late_fill")])
        self.assertEqual([c["id"] for c in r["checks"] if not c["pass"]], ["no_fill_after_1555", "no_critical_warn"])
        self.assertEqual([(t["date"], t["fault"]) for t in r["fault_trades"]], [(d, "late_fill")])
        self.same_cost_as_two(r)
        self.assertEqual(r["overall"]["ci95"]["n"], 2)
        self.assertEqual((r["overall"]["days_seen"], r["overall"]["days_traded"]), (3, 3))
        # a FILL at 15:55 or later is a fault even if the bot did not label its exit
        r = rep(TWO + [plan(d, "15:50:00"), fill(d, "15:56:00", ref=19000.0), exit_(d)])
        self.assertEqual([t["fault"] for t in r["fault_trades"]], ["late_fill"])
        self.same_cost_as_two(r)

    def test_stale_and_stop_requested_exits_keep_the_entry_only(self):
        for reason, xdate, failed in (("stop_requested", "2027-01-06", []), ("stale", "2027-01-07", ["exit_by_1600"])):
            r = rep(TWO + [plan("2027-01-06"), fill("2027-01-06", ref=19996.0, px=20000.0, spread=8.0),
                           exit_(xdate, "11:00:00", ref=20100.0, px=20000.0, spread=50.0, reason=reason)])
            self.assertEqual([c["id"] for c in r["checks"] if not c["pass"]], failed, reason)
            o, t = r["overall"], r["trades"][2]
            self.assertEqual((o["trades"], o["fault_trades"], o["exits_measured"], o["exits_excluded"]), (3, 0, 2, 1))
            self.assertEqual((t["fault"], t["exit_measured"], t["total_gap_bp"], t["exit_reason"]), (None, False, None, reason))
            self.assertAlmostEqual(t["exit_gap_pts"], 100.0)                     # still on the trade row
            self.assertEqual((o["entry_gap"]["all"]["n"], o["exit_gap"]["n"], o["spread_exit"]["n"], o["ci95"]["n"]), (3, 2, 2, 2))
            self.assertAlmostEqual(o["entry_gap"]["all"]["bp"]["mean"], (0.5 + 1.0 + 2.0) / 3)
            self.assertAlmostEqual(o["exit_gap"]["bp"]["mean"], 0.375)           # as in TWO
            # (1 + 2 + 4)/3/2 + 0.75/2 + 3.5/3 + 0.375
            self.assertAlmostEqual(o["cost"]["real_bp"], 7 / 6 + 0.375 + 3.5 / 3 + 0.375)
            self.assertIn("1 exit with reason stale / stop_requested left out", fr.format_report(r))

    def test_exit_whose_entry_is_not_in_the_log(self):
        d = "2027-01-06"
        rec = (START % "NAS100").replace("recovered=none", "recovered=position")
        r = rep(TWO + [rec, exit_(d, "15:59:50", ref=20100.0, px=20000.0)])
        self.assertTrue(r["all_pass"])
        self.assertEqual(r["orphan_exits"], [{"symbol": "NAS100", "date": d, "time": "15:59:50", "reason": "session",
                                              "recovered_position": True}])
        self.assertEqual(r["notes"], ["EXIT NAS100 2027-01-06 15:59:50: entry not in this log "
                                      "(START says recovered=position: the FILL belongs to an earlier run)"])
        o = r["overall"]
        self.assertEqual((o["days_seen"], o["days_traded"], o["days_exit_only"], o["days_no_fill"]), (3, 2, 1, 0))
        self.same_cost_as_two(r)
        self.assertIn("entry not in this log", fr.format_report(r))
        # without the START line it is still only a note
        r = rep(TWO + [exit_(d, "15:59:50")])
        self.assertTrue(r["all_pass"])
        self.assertFalse(r["orphan_exits"][0]["recovered_position"])
        # ... but a stale one, or one after 16:00:59, is a fault whatever the entry was
        for x in (exit_(d, "09:30:05", reason="stale"), exit_(d, "16:05:00")):
            r = rep(TWO + [rec, x])
            self.assertEqual([c["id"] for c in r["checks"] if not c["pass"]], ["exit_by_1600"])
            self.assertIn("entry not in this log", check(r, "exit_by_1600")["offenders"][0]["detail"])

    UNPLANNED = ("E5|FILL|v1|date=%s|time=%s|symbol=NAS100|side=BUY|kind=|level=|ref=|fill=20500.0|gap_pts=|gap_bp=|"
                 "spread_pts=90.0|vol_units=0.1")

    def test_unattributed_fill_is_checked_but_not_measured(self):
        d = "2027-01-06"
        r = rep(TWO + [plan(d), self.UNPLANNED % (d, "10:20:30"), exit_(d, ref=20600.0, px=20500.0, spread=80.0)])
        self.assertTrue(r["all_pass"])
        t = r["trades"][2]
        self.assertEqual((t["kind"], t["level"], t["ref"], t["entry_gap_pts"], t["entry_gap_bp"], t["total_gap_bp"]), (None,) * 6)
        self.assertEqual((t["fault"], t["entry_attributed"], t["exit_measured"], t["fill"], t["exit_time"]),
                         (None, False, False, 20500.0, "15:59:01"))
        self.assertTrue(all(x["entry_attributed"] for x in r["trades"][:2]))
        for sec in (r["overall"], r["symbols"]["NAS100"]):
            self.assertEqual((sec["trades"], sec["entries_unattributed"], sec["fault_trades"], sec["days_traded"]), (2, 1, 0, 3))
            self.assertEqual((sec["entry_gap"]["all"]["n"], sec["exit_gap"]["n"], sec["spread_entry"]["n"], sec["ci95"]["n"]), (2, 2, 2, 2))
            self.assertAlmostEqual(sec["cost"]["avg_fill_price"], 20000.0)
        self.same_cost_as_two(r)
        self.assertEqual(r["fault_trades"], [])
        self.assertIn("1 trade with an entry the bot could not match to a plan", fr.format_report(r))
        self.assertNotIn("could not match", fr.format_report(rep(TWO)))

    def test_unattributed_fill_still_fails_the_safety_checks(self):
        d = "2027-01-06"
        r = rep(TWO + [self.UNPLANNED % (d, "10:20:30")])                       # no EXIT
        self.assertEqual([c["id"] for c in r["checks"] if not c["pass"]], ["fill_has_exit"])
        r = rep(TWO + [fill(d), self.UNPLANNED % (d, "10:20:30"), exit_(d), exit_(d, "15:59:02")])   # second fill of the day
        self.assertEqual([c["id"] for c in r["checks"] if not c["pass"]], ["one_fill_per_day"])
        self.assertEqual((r["overall"]["trades"], r["overall"]["fault_trades"], r["overall"]["entries_unattributed"]), (3, 1, 0))
        r = rep(TWO + [skip(d, "half_day"), self.UNPLANNED % (d, "15:57:00"), exit_(d, "16:03:00")])
        self.assertEqual([c["id"] for c in r["checks"] if not c["pass"]], ["exit_by_1600", "no_fill_on_skip_day", "no_fill_after_1555"])
        self.same_cost_as_two(r)
        # only unattributed trades: nothing to measure, nothing crashes
        r = rep([self.UNPLANNED % (d, "10:20:30"), exit_(d)])
        self.assertEqual((r["overall"]["trades"], r["overall"]["entries_unattributed"], r["overall"]["cost"]["real_bp"]), (0, 1, None))
        self.assertIn("REAL COST", fr.format_report(r))

    def test_old_skip_reasons_are_still_accepted(self):
        r = rep([START % "NAS100", skip("2027-01-04", "no_atr"), skip("2027-01-05", "market_closed"), skip("2027-01-06", "volume_below_min")])
        self.assertTrue(r["all_pass"])
        self.assertEqual(r["overall"]["skipped_by_reason"], {"market_closed": 1, "no_atr": 1, "volume_below_min": 1})

    def test_fill_with_empty_kind_and_csv_columns(self):
        r = rep([START % "NAS100", plan("2027-01-04"), fill("2027-01-04", kind=""), exit_("2027-01-04")])
        e = r["overall"]["entry_gap"]
        self.assertEqual((e["all"]["n"], e["stop"]["n"], e["market"]["n"], r["trades"][0]["kind"]), (1, 0, 0, None))
        self.assertEqual(sorted(r["trades"][0]), sorted(fr.TRADE_COLS))


if __name__ == "__main__":
    unittest.main()
