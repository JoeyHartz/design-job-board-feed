"""Offline tests for scripts/trends_reports.py: the Trends report files other sites read."""

import datetime as dt
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SAMPLES = Path(__file__).resolve().parent / "samples"
sys.path.insert(0, str(REPO / "scripts"))

import build_site  # noqa: E402
import trends_reports  # noqa: E402

TODAY = dt.date(2026, 11, 30)
PAGES = {"reports/skills-dashboard.json": ("trends/skills/index.html", "report-data"),
         "reports/timing.json": ("trends/timing/index.html", "timing-data"),
         "reports/pay.json": ("trends/pay/index.html", "pay-data")}


class TrendsReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trends-test-"))
        shutil.copytree(REPO / "config", self.tmp / "config")
        feed = []
        for n, (level, pay, industry) in enumerate([("Internship", {"low": 20, "high": 30, "period": "hour", "currency": "USD"}, "transportation"),
                                                    ("Entry-level", {"low": 60000, "high": 70000, "period": "year", "currency": "USD"}, "software-digital"),
                                                    ("Internship", None, "transportation")]):
            d = json.loads((SAMPLES / "posting.json").read_text(encoding="utf-8"))
            d.update(id=f"job-{n}", url=f"https://example.com/jobs/{n}", level=level, industry=industry,
                     title=f'Designer {n} </script> & "quoted"')
            if pay:
                d["payDetail"] = pay
            else:
                d.pop("payDetail", None)
            p = self.tmp / "postings" / "industrial-design" / f"{d['id']}.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(d, indent=2), encoding="utf-8")
            feed.append({"id": d["id"], "program": "Industrial Design", "title": d["title"], "company": d["company"],
                         "link": d["url"]})
        (self.tmp / "postings.json").write_text(json.dumps(feed), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def embedded(self, page, script_id):
        return json.loads(re.search(rf'<script id="{script_id}" type="application/json">(.*?)</script>', page, re.S).group(1))

    def test_files_hold_exactly_what_the_site_embeds(self):
        self.assertEqual(trends_reports.main(["--root", str(self.tmp), "--today", TODAY.isoformat()]), 0)
        out = self.tmp / "_site"
        build_site.build(self.tmp, out, TODAY)
        for rel, (page, script_id) in PAGES.items():
            with self.subTest(rel):
                written = json.loads((self.tmp / rel).read_text(encoding="utf-8"))
                self.assertEqual(written, self.embedded((out / page).read_text(encoding="utf-8"), script_id))
                self.assertEqual(len(written["rows"]), 3)
                self.assertEqual(written["date"], "2026-11-30")

    def test_files_name_no_posting(self):
        trends_reports.write(self.tmp, TODAY)
        for rel in PAGES:
            text = (self.tmp / rel).read_text(encoding="utf-8")
            for word in ("job-0", "Designer", "example.com"):
                self.assertNotIn(word, text, rel)

    def test_same_input_gives_the_same_files(self):
        first = {rel: json.dumps(d, sort_keys=True) for rel, d in trends_reports.reports(self.tmp, TODAY).items()}
        second = {rel: json.dumps(d, sort_keys=True) for rel, d in trends_reports.reports(self.tmp, TODAY).items()}
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
