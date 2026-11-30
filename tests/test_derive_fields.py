"""Tests for scripts/derive_fields.py: hiring cycle and structured pay from free text."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SAMPLES = Path(__file__).resolve().parent / "samples"
sys.path.insert(0, str(REPO / "scripts"))

import derive_fields as df  # noqa: E402


class CycleTests(unittest.TestCase):
    def test_named_season_wins(self):
        for term, want in (("Summer 2027", "Summer 2027"), ("Summer 2027 (12 weeks, May–Aug)", "Summer 2027"),
                           ("12 weeks, Summer 2027", "Summer 2027"), ("Spring 2027 (Jan 11 – May 14, 2027)", "Spring 2027"),
                           ("Fall 2027 (Sep 13–Dec 17, 2027)", "Fall 2027"), ("Winter 2027", "Winter 2027")):
            self.assertEqual(df.parse_cycle(term, "Internship"), want, term)

    def test_first_month_decides_when_no_season_is_named(self):
        for term, want in (("Six months from March 2027", "Spring 2027"), ("May–Aug 2027", "Summer 2027"),
                           ("Jan–Jun 2027", "Spring 2027"), ("June 7–August 20, 2027", "Summer 2027"),
                           ("12 months from September 2027", "Fall 2027"), ("3–6 months, starts Nov 2026", "Winter 2026"),
                           ("About Jan – May 2027", "Spring 2027")):
            self.assertEqual(df.parse_cycle(term, "Internship"), want, term)

    def test_open_ended(self):
        self.assertEqual(df.parse_cycle("Full-time", "Entry-level"), "Full-time")
        self.assertEqual(df.parse_cycle("", "Entry-level"), "Full-time")
        self.assertEqual(df.parse_cycle("Full-time, 2027 start", "Entry-level"), "Full-time")
        self.assertEqual(df.parse_cycle("Year-round", "Internship"), "Rolling")
        self.assertEqual(df.parse_cycle("Flexible start and end dates", "Internship"), "Rolling")

    def test_unclear_terms_are_left_blank(self):
        for term in ("", "2027", "Six months", "Winter/Spring 2027", "Summer", "10 weeks (2027)",
                     "From February or March 2027 (full-time)", "Six-month temp, may become permanent",
                     "Six months, spring or autumn 2027", "Full-time (contract with path to permanent)"):
            self.assertEqual(df.parse_cycle(term, "Internship"), "", term)

    def test_valid_cycle(self):
        self.assertTrue(all(df.valid_cycle(c) for c in ("Summer 2027", "Full-time", "Rolling", "Winter 2026")))
        self.assertFalse(any(df.valid_cycle(c) for c in ("Summer", "summer 2027", "Autumn 2027", "", None, 2027)))


class PayTests(unittest.TestCase):
    def pay(self, text):
        d = df.parse_pay(text)
        return None if d is None else (d["low"], d["high"], d["period"], d["currency"])

    def test_clear_rates(self):
        for text, want in (
                ("$20/hr", (20, 20, "hour", "USD")), ("$28–$34/hour", (28, 34, "hour", "USD")),
                ("$19.50–30.75/hr", (19.5, 30.75, "hour", "USD")), ("$25.00–$30.00 per hour (US range)", (25, 30, "hour", "USD")),
                ("$60,000–65,000", (60000, 65000, "year", "USD")), ("$80,000-$100,000 USD per year", (80000, 100000, "year", "USD")),
                ("$55,000–$64,000 a year", (55000, 64000, "year", "USD")), ("$6,100/month", (6100, 6100, "month", "USD")),
                ("€750 a month", (750, 750, "month", "EUR")), ("£27,500/year", (27500, 27500, "year", "GBP")),
                ("CAD $40,950–56,550/year (pro-rated)", (40950, 56550, "year", "CAD")), ("CA$18/hr", (18, 18, "hour", "CAD")),
                ("USD 21–25/hour", (21, 25, "hour", "USD")), ("From $18/hr", (18, 18, "hour", "USD")),
                ("$6,000 stipend for the summer", (6000, 6000, "total", "USD")),
                ("$23/hr + $2,000 sign-on bonus", (23, 23, "hour", "USD")),
                ("$21–$29/hour plus housing and transportation stipend", (21, 29, "hour", "USD")),
                ("$28–32/hr (about $60–68K)", (28, 32, "hour", "USD"))):
            self.assertEqual(self.pay(text), want, text)

    def test_unclear_pay_is_left_alone(self):
        for text in ("", "Paid (rate not listed)", "Paid", "Competitive (rate not listed)", "$24–27 (per posting)",
                     "$24.00–51.00 (unit not stated)", "17,484 per year as listed (currency not stated)",
                     "Interns $24–$28/hour; full-time $65,000–$95,000 a year",
                     "$25.30/hr (undergraduate); $32.20/hr (graduate)",
                     "€2,470/month (voluntary) or €1,930/month (mandatory)"):
            self.assertIsNone(df.parse_pay(text), text)

    def test_valid_pay_detail(self):
        good = {"low": 20, "high": 25.5, "period": "hour", "currency": "USD"}
        self.assertTrue(df.valid_pay_detail(good))
        for bad in (dict(good, low=30), dict(good, period="day"), dict(good, currency="JPY"), dict(good, low=0),
                    dict(good, extra=1), {"low": 20}, "$20", None, dict(good, low=True)):
            self.assertFalse(df.valid_pay_detail(bad), bad)


class WriteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="derive-test-"))
        shutil.copytree(REPO / "config", self.tmp / "config")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def posting(self, pid, drop=("cycle", "payDetail"), text=None, **kw):
        raw = (SAMPLES / "posting.json").read_text(encoding="utf-8")
        d = json.loads(raw)
        d.update(id=pid, **kw)
        for k in drop:
            d.pop(k, None)
        p = self.tmp / "postings" / "industrial-design" / f"{pid}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text if text is not None else json.dumps(d, indent=2) + "\n", encoding="utf-8")
        return p, d

    def test_write_adds_only_missing_clear_fields_as_single_lines(self):
        clear, d = self.posting("clear")
        vague, _ = self.posting("vague", term="Six months", pay="Paid (rate not listed)")
        kept, _ = self.posting("kept", drop=(), cycle="Rolling", payDetail={"low": 1, "high": 2, "period": "hour", "currency": "USD"})
        hidden, _ = self.posting("hidden", status="hidden")
        before = {p: p.read_text(encoding="utf-8") for p in (clear, vague, kept, hidden)}
        self.assertEqual(df.write(self.tmp), {"cycle": 1, "payDetail": 1})
        after = json.loads(clear.read_text(encoding="utf-8"))
        self.assertEqual(after, dict(d, cycle="Summer 2027", payDetail={"low": 25, "high": 25, "period": "hour", "currency": "USD"}))
        added = set(clear.read_text(encoding="utf-8").splitlines()) - set(before[clear].splitlines())
        self.assertEqual(added, {'  "cycle": "Summer 2027",', '  "payDetail": {"low": 25, "high": 25, "period": "hour", "currency": "USD"},'})
        for p in (vague, kept, hidden):
            self.assertEqual(p.read_text(encoding="utf-8"), before[p])
        self.assertEqual(df.write(self.tmp), {"cycle": 0, "payDetail": 0})          # running again changes nothing

    def test_report_mode_writes_nothing(self):
        p, _ = self.posting("clear")
        before = p.read_text(encoding="utf-8")
        self.assertEqual(df.main(["--root", str(self.tmp)]), 0)
        self.assertEqual(p.read_text(encoding="utf-8"), before)

    def test_every_real_posting_has_valid_values(self):
        for p in (REPO / "postings").rglob("*.json"):
            d = json.loads(p.read_text(encoding="utf-8"))
            if "cycle" in d:
                self.assertTrue(df.valid_cycle(d["cycle"]), p.name)
            if "payDetail" in d:
                self.assertTrue(df.valid_pay_detail(d["payDetail"]), p.name)


if __name__ == "__main__":
    unittest.main()
