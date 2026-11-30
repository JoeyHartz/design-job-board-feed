"""Offline tests for scripts/build_site.py: the Jobs page and the site structure."""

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
from build_feed import Board  # noqa: E402

TODAY = dt.date(2026, 11, 30)


class SiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="site-test-"))
        shutil.copytree(REPO / "config", self.tmp / "config")
        self.feed = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def posting(self, in_feed=True, folder="industrial-design", drop=(), **kw):
        d = json.loads((SAMPLES / "posting.json").read_text(encoding="utf-8"))
        d.update(kw)
        for key in drop:
            d.pop(key, None)
        p = self.tmp / "postings" / folder / f"{d['id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, indent=2), encoding="utf-8")
        if in_feed:
            self.feed.append({"id": d["id"], "program": "Industrial Design", "title": d["title"], "company": d["company"],
                              "type": d["level"], "term": d["term"], "location": d["location"], "region": d["region"],
                              "pay": d["pay"], "apply_by": d["deadline"], "found": d["firstSeen"], "note": d["note"],
                              "link": d["url"]})
        (self.tmp / "postings.json").write_text(json.dumps(self.feed), encoding="utf-8")
        return d

    def data(self):
        return build_site.jobs_data(self.tmp, Board(self.tmp), TODAY)

    def embedded(self, page, script_id):
        return json.loads(re.search(rf'<script id="{script_id}" type="application/json">(.*?)</script>', page, re.S).group(1))

    def test_jobs_are_exactly_the_open_feed_postings(self):
        self.posting(id="in-feed")
        self.posting(id="not-in-feed", in_feed=False, url="https://e.com/2")            # open but not published
        self.posting(id="pending", status="pending", url="https://e.com/3")             # in a stale feed file by mistake
        self.posting(id="closed", status="closed", url="https://e.com/4", folder="_archive/industrial-design")
        self.feed.append({"id": "ghost", "title": "No file"})
        (self.tmp / "postings.json").write_text(json.dumps(self.feed), encoding="utf-8")
        self.assertEqual([j["url"] for j in self.data()["jobs"]], ["https://example.com/jobs/12345"])

    def test_job_carries_industry_skills_and_write_up_but_no_internal_fields(self):
        self.posting(id="a", deadline="2026-12-15")
        d = self.data()
        job = d["jobs"][0]
        self.assertEqual(job["industry"], "consumer-products")
        self.assertEqual(sorted(d["skills"][i]["id"] for i in job["skills"]),
                         ["cad-general", "concept-development", "hand-sketching", "prototyping", "rhino", "solidworks"])
        self.assertIn("Rhino or SolidWorks", job["requirements"])
        self.assertEqual((job["deadline"], job["programs"], job["type"]), ("2026-12-15", ["ID"], "Internship"))
        self.assertEqual(sorted(job), ["company", "cycle", "deadline", "duties", "eligibility", "employer", "found",
                                       "industry", "location", "note", "pay", "program", "programs", "region",
                                       "requirements", "skills", "summary", "term", "title", "type",
                                       "url"])                               # no id, source, status history or dates checked
        self.assertEqual((job["cycle"], job["employer"], d["cycles"]), ("Summer 2027", "", ["Summer 2027"]))
        self.assertEqual(job["eligibility"], {"classStanding": "junior", "workAuthorization": "not-stated", "enrollment": "current-student"})
        self.assertEqual((d["name"], d["newDays"], d["closingSoonDays"]), ("Design Job Board", 7, 14))
        self.assertEqual((d["pageSize"], build_site.employers_data(self.tmp, Board(self.tmp), TODAY)["pageSize"]), (25, 25))
        self.assertEqual(d["types"], ["Internship", "Co-op", "Entry-level"])

    def test_cycles_sort_by_calendar_and_bad_values_are_dropped(self):
        self.posting(id="a", cycle="Full-time", url="https://e.com/1")
        self.posting(id="b", cycle="Summer 2027", url="https://e.com/2", employer="Parent Co")
        self.posting(id="c", cycle="Spring 2027", url="https://e.com/3", eligibility={"classStanding": "wizard", "enrollment": "either"})
        self.posting(id="d", cycle="Fall 2026", url="https://e.com/4", eligibility="anyone")
        self.posting(id="e", cycle="sometime", url="https://e.com/5")
        self.posting(id="f", cycle="Rolling", url="https://e.com/6")
        d = self.data()
        self.assertEqual(d["cycles"], ["Fall 2026", "Spring 2027", "Summer 2027", "Full-time", "Rolling"])
        jobs = {j["url"][-1]: j for j in d["jobs"]}
        self.assertEqual((jobs["5"]["cycle"], jobs["2"]["employer"]), ("", "Parent Co"))
        self.assertEqual((jobs["3"]["eligibility"], jobs["4"]["eligibility"]), ({"enrollment": "either"}, None))
        self.assertEqual(d["eligibility"]["workAuthorization"][1], ["no-sponsorship", "No sponsorship"])

    def test_only_skills_in_use_are_listed_and_unknown_industry_is_blank(self):
        self.posting(id="a", industry="not-on-the-list", skills=["figma"], facts={})
        d = self.data()
        self.assertEqual([s["id"] for s in d["skills"]], ["figma"])
        self.assertEqual(d["jobs"][0]["industry"], "")

    def test_pages_are_built_self_contained_with_a_shared_menu(self):
        self.posting(id="a")
        out = self.tmp / "_site"
        self.assertEqual(build_site.main(["--root", str(self.tmp), "--out", str(out), "--today", "2026-11-30"]), 0)
        files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
        self.assertEqual(files, ["employers/index.html", "index.html", "trends/index.html", "trends/pay/index.html",
                                 "trends/skills/index.html", "trends/timing/index.html"])
        pay = (out / "trends" / "pay" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<a href="../../trends/pay/" aria-current="page">Pay</a></nav>', pay)
        self.assertEqual(self.embedded(pay, "pay-data")["rows"], [[1, 0, 0, 0, 25, 25, 1]])
        jobs = (out / "index.html").read_text(encoding="utf-8")
        skills = (out / "trends" / "skills" / "index.html").read_text(encoding="utf-8")
        timing = (out / "trends" / "timing" / "index.html").read_text(encoding="utf-8")
        employers = (out / "employers" / "index.html").read_text(encoding="utf-8")
        for page in (jobs, skills, timing, employers, pay):
            for marker in ("__SITE_", "__TRENDS_TABS__", "__JOBS_JSON__", "__REPORT_JSON__", "__TIMING_JSON__",
                           "__EMPLOYERS_JSON__", "__PAY_JSON__"):
                self.assertNotIn(marker, page)
            for outside in ("<link", "src=", "@import", "url(", "//cdn"):
                self.assertNotIn(outside, page)
            self.assertIn("Maintained by Joey Hartz.", page)
            self.assertIn("Not an official publication of any institution.", page)
            self.assertIn("https://github.com/JoeyHartz/design-job-board-feed/issues", page)
            for word in ("School", "University", "Illinois Urbana"):
                self.assertNotIn(word, page)
        self.assertIn('<a href="./" aria-current="page">Jobs</a><a href="employers/">Employers</a><a href="trends/skills/">Trends</a>', jobs)
        self.assertIn('<a href="../../">Jobs</a><a href="../../employers/">Employers</a>'
                      '<a href="../../trends/skills/" aria-current="page">Trends</a>', skills)
        self.assertIn('<a href="../">Jobs</a><a href="../employers/" aria-current="page">Employers</a>', employers)
        self.assertIn('<nav class="tabs" aria-label="Trends"><a href="../../trends/skills/" aria-current="page">Skills</a>'
                      '<a href="../../trends/timing/">Timing</a><a href="../../trends/pay/">Pay</a></nav>', skills)
        self.assertIn('<a href="../../trends/timing/" aria-current="page">Timing</a>', timing)
        self.assertEqual(len(self.embedded(timing, "timing-data")["rows"]), 1)
        self.assertEqual(len(self.embedded(employers, "employers-data")["employers"]), 1)
        self.assertIn('url=skills/', (out / "trends" / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(len(self.embedded(jobs, "jobs-data")["jobs"]), 1)
        self.assertEqual(len(self.embedded(skills, "report-data")["rows"]), 1)

    def timing(self):
        return build_site.timing_data(self.tmp, Board(self.tmp), TODAY)

    def test_timing_rows_use_the_right_dates_and_leave_out_the_import_and_housekeeping(self):
        # Row: [program bits, industry, type, cycle, month, dated by employer, open, days up, employer]
        self.posting(id="a-posted", postedAt="2026-09-30", firstSeen="2026-11-02", url="https://e.com/1")
        self.posting(id="b-found", firstSeen="2026-11-02", url="https://e.com/2", drop=("postedAt",))
        self.posting(id="c-import", firstSeen="2026-10-22", url="https://e.com/3", drop=("postedAt", "cycle"))
        self.posting(id="d-import-posted", firstSeen="2026-10-23", postedAt="2026-10-01", url="https://e.com/4")
        self.posting(id="e-closed", firstSeen="2026-11-02", status="closed", closedAt="2026-11-20", drop=("postedAt",),
                     closedReason="no longer listed (re-checked 2026-11-20)", url="https://e.com/5", folder="_archive/industrial-design")
        self.posting(id="f-linkedin", firstSeen="2026-11-02", status="closed", closedAt="2026-11-07", drop=("postedAt",),
                     closedReason="removed: LinkedIn link can't be checked", url="https://e.com/6", folder="_archive/industrial-design")
        self.posting(id="g-import-closed", firstSeen="2026-10-22", status="closed", closedAt="2026-11-20", drop=("postedAt",),
                     closedReason="no longer listed", url="https://e.com/7", folder="_archive/industrial-design")
        self.posting(id="h-pending", status="pending", url="https://e.com/8")
        d = self.timing()
        self.assertEqual(d["months"], ["2026-09", "2026-10", "2026-11"])
        rows = d["rows"]
        self.assertEqual(len(rows), 7)                                           # the pending one isn't counted
        self.assertEqual([(r[4], r[5]) for r in rows], [(0, 1), (2, 0), (-1, 0), (1, 1), (2, 0), (2, 0), (-1, 0)])
        self.assertEqual([r[7] for r in rows], [-1, -1, -1, -1, 18, -1, -1])     # only the real closure is measured
        self.assertEqual([r[6] for r in rows], [1, 1, 1, 1, 0, 0, 0])
        self.assertEqual((rows[0][0], d["types"][rows[0][2]], d["cycles"][rows[0][3]], rows[2][3]), (1, "Internship", "Summer 2027", -1))
        self.assertEqual((d["minForMedian"], d["minForEmployerRow"], d["employers"]), (5, 3, ["Sample Co"]))
        for row in rows:
            self.assertTrue(all(isinstance(v, int) for v in row))                # numbers only: no ids, titles or names

    def test_employers_group_divisions_and_summarise_them(self):
        self.posting(id="a", company="Acme Toys", employer="Acme", title="Toy Design Intern", firstSeen="2026-11-10",
                     url="https://e.com/1", drop=("postedAt",))
        self.posting(id="b", company="Acme", title="Graphic Designer", programs=["GD"], level="Entry-level", cycle="Full-time",
                     industry="retail-consumer-brands", firstSeen="2026-10-22", url="https://e.com/2", drop=("postedAt",))
        self.posting(id="c", company="Acme", title="Old Intern", status="closed", closedAt="2026-11-12", firstSeen="2026-11-02",
                     closedReason="deadline passed (2026-11-11)", url="https://e.com/3", drop=("postedAt",), folder="_archive/industrial-design")
        self.posting(id="d", company="Solo Studio", url="https://e.com/4")
        self.posting(id="e", company="Hidden Co", status="hidden", url="https://e.com/5")
        d = build_site.employers_data(self.tmp, Board(self.tmp), TODAY)
        self.assertEqual([e["name"] for e in d["employers"]], ["Acme", "Solo Studio"])
        acme = d["employers"][0]
        self.assertEqual((acme["companies"], acme["total"], acme["open"]), (["Acme", "Acme Toys"], 3, 2))
        self.assertEqual((acme["programs"], acme["industries"]), (["ID", "GD"], ["consumer-products", "retail-consumer-brands"]))
        self.assertEqual((acme["cycles"], acme["months"]), (["Summer 2027", "Full-time"], ["2026-11"]))   # the import-day job adds no month
        self.assertEqual((acme["daysUp"], acme["closedMeasured"], acme["lastSeen"]), (10, 1, "2026-11-10"))
        self.assertEqual([(j["title"], j["open"]) for j in acme["jobs"]],
                         [("Graphic Designer", True), ("Toy Design Intern", True), ("Old Intern", False)])
        self.assertEqual(sorted(acme["jobs"][0]), ["company", "cycle", "found", "open", "title", "type"])   # no links or ids
        self.assertEqual(d["employers"][1]["daysUp"], None)

    def test_pay_is_compared_within_its_own_kind_only(self):
        def pay(level, low, high, period, currency="USD"):
            return build_site.comparable_pay({"level": level, "payDetail": {"low": low, "high": high, "period": period, "currency": currency}})
        self.assertEqual(pay("Internship", 20, 25, "hour"), (0, 20, 25))
        self.assertEqual(pay("Co-op", 5200, 5200, "month"), (0, 30, 30))              # a monthly stipend, per hour
        self.assertEqual(pay("Internship", 1000, 1000, "week"), (0, 25, 25))
        self.assertEqual(pay("Internship", 104000, 166400, "year"), (0, 50, 80))      # annualised intern pay
        self.assertEqual(pay("Entry-level", 60000, 65000, "year"), (1, 60000, 65000))
        self.assertEqual(pay("Entry-level", 30, 30, "hour"), (1, 62400, 62400))       # an hourly wage, per year
        self.assertEqual(pay("Entry-level", 5000, 5000, "month"), (1, 60000, 60000))
        self.assertIsNone(pay("Internship", 6000, 6000, "total"))                     # a one-off stipend
        self.assertIsNone(pay("Internship", 2000, 2000, "month", "EUR"))              # not US dollars
        self.assertIsNone(pay("Entry-level", 27500, 27500, "year", "GBP"))
        self.assertIsNone(build_site.comparable_pay({"level": "Internship", "pay": "Paid (rate not listed)"}))
        self.assertIsNone(build_site.comparable_pay({"level": "Internship", "payDetail": {"low": 30, "high": 20, "period": "hour", "currency": "USD"}}))

    def test_pay_rows_are_numbers_only_and_count_who_states_pay(self):
        # Row: [program bits, industry, type, basis, low, high, says something about pay]
        self.posting(id="a", url="https://e.com/1")                                                    # $25/hr internship
        self.posting(id="b", url="https://e.com/2", pay="Paid (rate not listed)", drop=("payDetail",))
        self.posting(id="c", url="https://e.com/3", pay="", drop=("payDetail",))
        self.posting(id="d", url="https://e.com/4", level="Entry-level", programs=["GD", "UX"], pay="$60,000–70,000",
                     payDetail={"low": 60000, "high": 70000, "period": "year", "currency": "USD"})
        self.posting(id="e", url="https://e.com/5", pay="€800/month", payDetail={"low": 800, "high": 800, "period": "month", "currency": "EUR"})
        self.posting(id="f", url="https://e.com/6", status="pending")
        d = build_site.pay_data(self.tmp, Board(self.tmp), TODAY)
        self.assertEqual(d["rows"], [[1, 0, 0, 0, 25, 25, 1], [1, 0, 0, -1, 0, 0, 1], [1, 0, 0, -1, 0, 0, 0],
                                     [6, 0, 2, 1, 60000, 70000, 1], [1, 0, 0, -1, 0, 0, 1]])
        self.assertEqual((d["minForMedian"], d["hourlyTypes"]), (5, ["Internship", "Co-op"]))
        self.assertNotIn("employers", d)                                              # pay is never shown by employer

    def test_median(self):
        self.assertEqual([build_site.median(v) for v in ([], [4], [1, 2], [3, 1, 2], [1, 2, 4, 9])], [None, 4, 1.5, 2, 3])

    def test_same_input_gives_the_same_pages(self):
        self.posting(id="a")
        first = build_site.build(self.tmp, self.tmp / "one", TODAY)
        second = build_site.build(self.tmp, self.tmp / "two", TODAY)
        self.assertEqual(first, second)

    def test_text_cannot_break_out_of_the_data_block(self):
        self.posting(id="a", title='</script><img onerror=alert(1)> & "quotes"', note="<b>bold</b>")
        page = build_site.jobs_page(self.tmp, Board(self.tmp), TODAY)
        self.assertEqual(page.count("</script>"), 2)
        self.assertNotIn("<img", page)
        self.assertEqual(self.embedded(page, "jobs-data")["jobs"][0]["title"], '</script><img onerror=alert(1)> & "quotes"')

    def test_no_feed_or_no_taxonomy_still_builds(self):
        self.assertEqual(self.data()["jobs"], [])
        self.posting(id="a")
        (self.tmp / "config" / "skills.json").unlink()
        d = self.data()
        self.assertEqual((len(d["jobs"]), d["skills"], d["jobs"][0]["skills"]), (1, [], []))

    def test_config_and_feed_page_no_longer_name_an_institution(self):
        cfg = (REPO / "config" / "board.json").read_text(encoding="utf-8")
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        for word in ("School of", "University", "Illinois Urbana"):
            self.assertNotIn(word, cfg)
            self.assertNotIn(word, readme)
        self.assertEqual(Board(REPO).cfg["name"], "Design Job Board")


if __name__ == "__main__":
    unittest.main()
