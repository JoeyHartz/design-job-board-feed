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

    def posting(self, in_feed=True, folder="industrial-design", **kw):
        d = json.loads((SAMPLES / "posting.json").read_text(encoding="utf-8"))
        d.update(kw)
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
        self.assertEqual(files, ["index.html", "trends/index.html", "trends/skills/index.html"])
        jobs = (out / "index.html").read_text(encoding="utf-8")
        skills = (out / "trends" / "skills" / "index.html").read_text(encoding="utf-8")
        for page in (jobs, skills):
            for marker in ("__SITE_", "__TRENDS_TABS__", "__JOBS_JSON__", "__REPORT_JSON__"):
                self.assertNotIn(marker, page)
            for outside in ("<link", "src=", "@import", "url(", "//cdn"):
                self.assertNotIn(outside, page)
            self.assertIn("Maintained by Joey Hartz.", page)
            self.assertIn("Not an official publication of any institution.", page)
            self.assertIn("https://github.com/JoeyHartz/design-job-board-feed/issues", page)
            for word in ("School", "University", "Illinois Urbana"):
                self.assertNotIn(word, page)
        self.assertIn('<a href="./" aria-current="page">Jobs</a><a href="trends/skills/">Trends</a>', jobs)
        self.assertIn('<a href="../../">Jobs</a><a href="../../trends/skills/" aria-current="page">Trends</a>', skills)
        self.assertIn('<nav class="tabs" aria-label="Trends"><a href="../../trends/skills/" aria-current="page">Skills</a></nav>', skills)
        self.assertIn('url=skills/', (out / "trends" / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(len(self.embedded(jobs, "jobs-data")["jobs"]), 1)
        self.assertEqual(len(self.embedded(skills, "report-data")["rows"]), 1)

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
