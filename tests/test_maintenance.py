"""Offline tests for the maintenance scripts: close_expired, check_links,
collect_candidates and weekly_digest. No network."""

import datetime as dt
import json
import shutil
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SAMPLES = Path(__file__).resolve().parent / "samples"
sys.path.insert(0, str(REPO / "scripts"))

import check_links  # noqa: E402
import close_expired  # noqa: E402
import collect_candidates  # noqa: E402

collect_candidates.SECOND_TRY_PAUSE = 0      # no real wait before the Workday second pass in tests
import weekly_digest  # noqa: E402

TODAY = dt.date(2026, 11, 6)
NOW = dt.datetime(2026, 11, 6, 5, 40)


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="maint-test-"))
        shutil.copytree(REPO / "config", self.tmp / "config")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def posting(self, folder="industrial-design", **kw):
        d = json.loads((SAMPLES / "posting.json").read_text(encoding="utf-8"))
        d.update(kw)
        p = self.tmp / "postings" / folder / f"{d['id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, indent=2), encoding="utf-8")
        return p

    def watch(self, **kw):
        d = json.loads((SAMPLES / "watchlist.json").read_text(encoding="utf-8"))
        d.update(kw)
        p = self.tmp / "watchlist" / "industrial-design" / f"{d['id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, indent=2), encoding="utf-8")


class CloseExpiredTests(Repo):
    def test_only_open_past_deadlines_close(self):
        past = self.posting(id="past", deadline="2026-11-05")
        due_today = self.posting(id="today", deadline="2026-11-06")
        no_dl = self.posting(id="nodl", deadline="")
        hidden = self.posting(id="hidden", deadline="2026-10-01", status="hidden")
        closed = close_expired.close_expired(self.tmp, TODAY)
        self.assertEqual([c[0] for c in closed], ["past"])
        d = json.loads(past.read_text(encoding="utf-8"))
        self.assertEqual((d["status"], d["closedAt"], d["lastUpdated"]), ("closed", "2026-11-06", "2026-11-06"))
        self.assertIn("deadline passed", d["closedReason"])
        self.assertEqual(d["statusHistory"][-1]["status"], "closed")
        for p in (due_today, no_dl):
            self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["status"], "open")
        self.assertEqual(json.loads(hidden.read_text(encoding="utf-8"))["status"], "hidden")

    def test_pending_past_deadline_closes(self):
        p = self.posting(id="pend", deadline="2026-11-01", status="pending")
        self.assertEqual([c[0] for c in close_expired.close_expired(self.tmp, TODAY)], ["pend"])
        self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["status"], "closed")

    def test_dry_run_writes_nothing(self):
        p = self.posting(id="past", deadline="2026-11-01")
        before = p.read_text(encoding="utf-8")
        self.assertEqual(len(close_expired.close_expired(self.tmp, TODAY, dry_run=True)), 1)
        self.assertEqual(p.read_text(encoding="utf-8"), before)


def fake(responses):
    """fetcher returning canned (status, final_url, body) by URL; Exceptions are raised."""
    def fetcher(url):
        r = responses[url]
        if isinstance(r, Exception):
            raise r
        return r
    return fetcher


class LinkCheckTests(unittest.TestCase):
    def test_classify(self):
        u = "https://example.com/jobs/12345-design-intern"
        cases = {
            "gone-404": ({u: (404, u, "Job not found")}, "gone"),
            "gone-redirect": ({u: (200, "https://example.com/careers", "")}, "gone"),
            "ok": ({u: (200, u, "<h1>Design Intern</h1> Apply")}, "ok"),
            "blocked": ({u: (403, u, "Attention Required! | Cloudflare")}, "unreachable"),
            "blocked-404": ({u: (404, u, "Sorry, you have been blocked")}, "unreachable"),
            "server-error": ({u: (503, u, "")}, "unreachable"),
            "network": ({u: urllib.error.URLError("timed out")}, "unreachable"),
        }
        for name, (responses, want) in cases.items():
            self.assertEqual(check_links.classify(u, fake(responses))[0], want, name)

    def test_greenhouse_error_redirect(self):
        u = "https://job-boards.greenhouse.io/acme/jobs/4669079008"
        r = {u: (200, "https://job-boards.greenhouse.io/acme?error=true", "")}
        self.assertEqual(check_links.classify(u, fake(r))[0], "gone")

    def test_workday_uses_data_endpoint(self):
        u = "https://acme.wd5.myworkdayjobs.com/Careers/job/Warren-MI/Design-Intern_JR-1234567"
        api = "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Careers/job/Warren-MI/Design-Intern_JR-1234567"
        self.assertEqual(check_links.classify(u, fake({api: (404, api, "")}))[0], "gone")
        self.assertEqual(check_links.classify(u, fake({api: (200, api, "{}")}))[0], "ok")

    def test_same_page_is_not_general(self):
        self.assertFalse(check_links.looks_general("https://a.com/jobs/123", "https://a.com/jobs/123/"))
        self.assertTrue(check_links.looks_general("https://a.com/jobs/123", "https://a.com/jobs"))


class CollectTests(Repo):
    def test_first_listed_carries_over_and_failures_recorded(self):
        self.watch(id="good", company="Good Co", method="greenhouse",
                   sourceUrl="https://boards-api.greenhouse.io/v1/boards/good/jobs")
        self.watch(id="bad", company="Bad Co", method="workday", sourceUrl="https://bad.wd1.myworkdayjobs.com/x")
        self.watch(id="srch", company="Search Co", method="search")
        (self.tmp / "reports").mkdir()
        (self.tmp / "reports" / "candidates.json").write_text(json.dumps({
            "date": "2026-11-05", "entries": [{"id": "good", "jobs": [
                {"url": "https://x/old", "firstListed": "2026-11-03"}]}]}), encoding="utf-8")

        def fetcher(method, url, known):
            if method == "workday":
                raise urllib.error.URLError("boom")
            return ([("Designer", "Chicago", "", "https://x/old"), ("Design Intern", "Remote", "", "https://x/new")], 10, 1)

        rep = collect_candidates.collect(self.tmp, TODAY, NOW, fetcher=fetcher, workers=1, known=set())
        by_id = {e["id"]: e for e in rep["entries"]}
        self.assertEqual(set(by_id), {"good", "bad"})            # search entries aren't job lists
        self.assertEqual(by_id["bad"]["status"], "failed")
        self.assertIn("boom", by_id["bad"]["error"])
        first = {j["url"]: j["firstListed"] for j in by_id["good"]["jobs"]}
        self.assertEqual(first, {"https://x/old": "2026-11-03", "https://x/new": "2026-11-06"})
        text = collect_candidates.to_markdown(rep)
        self.assertIn("**1 first listed today**", text)

    def test_failed_list_keeps_first_listed_dates(self):
        self.watch(id="wd", company="WD Co", method="workday", sourceUrl="https://wd.wd1.myworkdayjobs.com/x")
        (self.tmp / "reports").mkdir()
        report = self.tmp / "reports" / "candidates.json"
        report.write_text(json.dumps({"date": "2026-11-05", "entries": [{"id": "wd", "jobs": [
            {"url": "https://x/old", "firstListed": "2026-11-01"}]}]}), encoding="utf-8")

        def failing(method, url, known):
            raise urllib.error.URLError("boom")

        def working(method, url, known):
            return ([("Designer", "", "", "https://x/old"), ("Design Intern", "", "", "https://x/new")], 2, 0)

        rep = collect_candidates.collect(self.tmp, TODAY, NOW, fetcher=failing, workers=1, known=set())
        self.assertEqual(rep["entries"][0]["carriedFirstListed"], {"https://x/old": "2026-11-01"})
        report.write_text(json.dumps(rep), encoding="utf-8")       # a second day of failure keeps it too
        rep = collect_candidates.collect(self.tmp, TODAY, NOW, fetcher=failing, workers=1, known=set())
        report.write_text(json.dumps(rep), encoding="utf-8")
        rep = collect_candidates.collect(self.tmp, TODAY, NOW, fetcher=working, workers=1, known=set())
        first = {j["url"]: j["firstListed"] for j in rep["entries"][0]["jobs"]}
        self.assertEqual(first, {"https://x/old": "2026-11-01", "https://x/new": "2026-11-06"})
        self.assertNotIn("carriedFirstListed", rep["entries"][0])


class WorkdaySecondPassTests(Repo):
    """Workday lists that fail in the main pass are read once more at the end, one at a time."""

    def test_failed_workday_lists_get_one_more_try(self):
        self.watch(id="wd", company="WD Co", method="workday", sourceUrl="https://wd.wd1.myworkdayjobs.com/x")
        self.watch(id="wd2", company="WD2 Co", method="workday", sourceUrl="https://wd2.wd1.myworkdayjobs.com/x")
        self.watch(id="gh", company="GH Co", method="greenhouse",
                   sourceUrl="https://boards-api.greenhouse.io/v1/boards/gh/jobs")
        tries = {}

        def fetcher(method, url, known):
            tries[url] = tries.get(url, 0) + 1
            if "wd2." in url or method == "greenhouse" or tries[url] == 1:
                raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
            return ([("Design Intern", "", "", "https://x/new")], 1, 0)

        rep = collect_candidates.collect(self.tmp, TODAY, NOW, fetcher=fetcher, workers=1, known=set(), retry_pause=0)
        by_id = {e["id"]: e for e in rep["entries"]}
        self.assertEqual((by_id["wd"]["status"], by_id["wd"]["secondTry"]), ("ok", True))
        self.assertEqual([j["url"] for j in by_id["wd"]["jobs"]], ["https://x/new"])
        self.assertEqual((by_id["wd2"]["status"], by_id["wd2"]["secondTry"]), ("failed", True))
        self.assertNotIn("secondTry", by_id["gh"])                     # only Workday gets the second pass
        self.assertEqual(tries["https://boards-api.greenhouse.io/v1/boards/gh/jobs"], 1)

    def test_collection_sets_the_workday_time_limit_and_clears_it_after(self):
        import fetch_jobs
        self.watch(id="wd", company="WD Co", method="workday", sourceUrl="https://wd.wd1.myworkdayjobs.com/x")
        during = []

        def fetcher(method, url, known):
            during.append(fetch_jobs._workday_deadline)
            return ([], 0, 0)

        start = fetch_jobs.time.monotonic()
        collect_candidates.collect(self.tmp, TODAY, NOW, fetcher=fetcher, workers=1, known=set(), retry_pause=0)
        self.assertGreaterEqual(during[0], start + fetch_jobs.WORKDAY_BUDGET)
        self.assertIsNone(fetch_jobs._workday_deadline)

    def test_second_pass_starts_with_the_give_up_count_cleared(self):
        import fetch_jobs
        self.watch(id="wd", company="WD Co", method="workday", sourceUrl="https://wd.wd1.myworkdayjobs.com/x")
        blocked_at_second_pass = []

        def fetcher(method, url, known):
            if blocked_at_second_pass == []:              # main pass: Workday has given up this run
                for _ in range(fetch_jobs.WORKDAY_GIVE_UP):
                    fetch_jobs._workday_note(refused=True)
                blocked_at_second_pass.append(None)
                raise fetch_jobs.WorkdayBlocked("skipped")
            blocked_at_second_pass[0] = fetch_jobs.workday_blocked()
            return ([("Design Intern", "", "", "https://x/new")], 1, 0)

        try:
            rep = collect_candidates.collect(self.tmp, TODAY, NOW, fetcher=fetcher, workers=1, known=set(),
                                             retry_pause=0)
        finally:
            fetch_jobs.workday_reset()
        self.assertIs(blocked_at_second_pass[0], False)
        self.assertEqual(rep["entries"][0]["status"], "ok")


class SuggestedSkillsTests(Repo):
    """Skill ids from job descriptions, and proof that no description text is ever written out."""

    HTML = (SAMPLES / "job_description.html").read_text(encoding="utf-8")
    EXPECTED = ["rhino", "solidworks", "keyshot", "illustrator", "photoshop", "figma", "sketch-app",
                "hand-sketching", "rendering", "cad-general", "concept-development", "presentation-skills", "dfm"]

    def rows(self, *urls):
        import fetch_jobs
        return [fetch_jobs.row("Design Intern", "Chicago", "", u, fetch_jobs.plain_text(self.HTML)) for u in urls]

    def phrases(self):
        """Every run of four words in the sample description, plus its made-up words."""
        import fetch_jobs
        words = fetch_jobs.plain_text(self.HTML).split()
        return {" ".join(words[i:i + 4]) for i in range(len(words) - 3)} | {
            "Zephyrine", "Quillfeather", "wobblethorpe", "marmalade", "quibbleton", "snorkelwhack"}

    def test_ids_only_in_the_report(self):
        self.watch(id="gh", company="GH Co", method="greenhouse", sourceUrl="https://boards-api.greenhouse.io/v1/boards/gh/jobs")
        self.watch(id="wd", company="WD Co", method="workday", sourceUrl="https://wd.wd1.myworkdayjobs.com/x")
        rep = collect_candidates.collect(self.tmp, TODAY, NOW, workers=1, known=set(),
                                         fetcher=lambda m, u, k: (self.rows(f"https://x/{m}"), 1, 0))
        jobs = {e["id"]: e["jobs"][0] for e in rep["entries"]}
        self.assertEqual(jobs["gh"]["suggestedSkills"], self.EXPECTED)
        self.assertEqual(sorted(jobs["gh"]), ["fingerprint", "firstListed", "location", "posted", "suggestedSkills",
                                              "title", "url"])
        self.assertRegex(jobs["gh"]["fingerprint"], r"^[0-9a-f]{16}$")      # a 64-bit hash, never the text
        self.assertNotIn("suggestedSkills", jobs["wd"])          # workday: no descriptions read
        self.assertEqual(len(rep["skillsTaxonomy"]), 12)
        self.assertIn("rhino, solidworks, keyshot", collect_candidates.to_markdown(rep))

    def test_no_description_text_reaches_any_file_or_log(self):
        import contextlib
        import io
        from unittest import mock
        import fetch_jobs
        self.watch(id="gh", company="GH Co", method="greenhouse", sourceUrl="https://boards-api.greenhouse.io/v1/boards/gh/jobs")
        self.watch(id="sr", company="SR Co", method="smartrecruiters",
                   sourceUrl="https://api.smartrecruiters.com/v1/companies/SR/postings")
        out, err = io.StringIO(), io.StringIO()
        plain = fetch_jobs.plain_text(self.HTML)
        with mock.patch.object(fetch_jobs, "new_jobs", lambda m, u, k=None: (self.rows(f"https://x/{m}/1"), 1, 0)), \
                mock.patch.object(fetch_jobs, "known_keys", lambda root=None, skip=(): set()), \
                mock.patch.dict(fetch_jobs.DETAIL, {"smartrecruiters": lambda s, u: plain}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(collect_candidates.main(["--root", str(self.tmp)]), 0)
        report = json.loads((self.tmp / "reports" / "candidates.json").read_text(encoding="utf-8"))
        self.assertEqual([e["jobs"][0]["suggestedSkills"] for e in report["entries"]], [self.EXPECTED, self.EXPECTED])
        written = [p for p in self.tmp.rglob("*") if p.is_file() and "config" not in p.relative_to(self.tmp).parts
                   and "watchlist" not in p.relative_to(self.tmp).parts]
        self.assertEqual(sorted(p.name for p in written), ["candidates.json", "candidates.md"])
        texts = [p.read_text(encoding="utf-8") for p in written] + [out.getvalue(), err.getvalue()]
        for phrase in self.phrases():
            for text in texts:
                self.assertNotIn(phrase, text)

    def test_one_call_per_job_systems_fetch_each_job_once(self):
        self.watch(id="sr", company="SR Co", method="smartrecruiters",
                   sourceUrl="https://api.smartrecruiters.com/v1/companies/SR/postings")
        urls = [f"https://jobs.smartrecruiters.com/SR/{i}" for i in range(20)]
        fetcher = lambda m, u, k: ([("Design Intern", "", "", x) for x in urls], 20, 0)  # noqa: E731
        calls = []

        def detail(source, url):
            calls.append(url)
            if url.endswith("/3"):
                raise urllib.error.URLError("boom")
            return "Figma and Keynote"

        run = lambda: collect_candidates.collect(self.tmp, TODAY, NOW, fetcher=fetcher, workers=1, known=set(),  # noqa: E731
                                                 detail={"smartrecruiters": detail})
        rep = run()
        self.assertEqual(len(calls), collect_candidates.DETAIL_CALLS_PER_ENTRY)      # capped per run
        jobs = rep["entries"][0]["jobs"]
        self.assertEqual(rep["entries"][0]["status"], "ok")                          # a failed detail call isn't a failed list
        self.assertEqual(jobs[0]["suggestedSkills"], ["figma", "keynote"])
        self.assertNotIn("suggestedSkills", jobs[3])
        self.assertEqual(sum("suggestedSkills" in j for j in jobs), 14)
        (self.tmp / "reports").mkdir()
        (self.tmp / "reports" / "candidates.json").write_text(json.dumps(rep), encoding="utf-8")
        calls.clear()
        rep = run()                                                                  # next day: only the rest
        self.assertEqual(sorted(calls), sorted(urls[15:] + [urls[3]]))
        self.assertEqual(sum("suggestedSkills" in j for j in rep["entries"][0]["jobs"]), 19)
        (self.tmp / "reports" / "candidates.json").write_text(json.dumps(rep), encoding="utf-8")
        tax = self.tmp / "config" / "skills.json"                                    # taxonomy edited: start over
        tax.write_text(tax.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        calls.clear()
        run()
        self.assertEqual(len(calls), collect_candidates.DETAIL_CALLS_PER_ENTRY)

    def test_missing_taxonomy_still_collects(self):
        (self.tmp / "config" / "skills.json").unlink()
        self.watch(id="gh", company="GH Co", method="greenhouse", sourceUrl="https://boards-api.greenhouse.io/v1/boards/gh/jobs")
        rep = collect_candidates.collect(self.tmp, TODAY, NOW, workers=1, known=set(),
                                         fetcher=lambda m, u, k: (self.rows("https://x/1"), 1, 0))
        self.assertEqual(rep["entries"][0]["status"], "ok")
        self.assertNotIn("suggestedSkills", rep["entries"][0]["jobs"][0])


class DigestTests(Repo):
    def test_counts_and_sections(self):
        self.posting(id="new1", firstSeen="2026-11-04", title="A", url="https://e.com/1")
        self.posting(id="old1", firstSeen="2026-10-01", title="B", url="https://e.com/2")
        self.posting(id="gone1", status="closed", closedAt="2026-11-05", firstSeen="2026-10-01", closedReason="deadline passed (2026-11-04)",
                     folder="_archive/industrial-design", title="C", url="https://e.com/3")
        (self.tmp / "postings.json").write_text(json.dumps([
            {"id": "new1", "program": "Industrial Design", "company": "Sample Co", "title": "A",
             "apply_by": "2026-11-12", "link": "https://e.com/1"},
            {"id": "old1", "program": "Industrial Design", "company": "Sample Co", "title": "B",
             "apply_by": "", "link": "https://e.com/2"}]), encoding="utf-8")
        text = weekly_digest.digest(self.tmp, TODAY)
        self.assertIn("| Added this week | 1 |", text)
        self.assertIn("| Closed this week | 1 |", text)
        self.assertIn("1 deadline passed", text)
        self.assertIn("2026-11-12", text)
        self.assertIn("Link check: no report yet", text)

    def test_pending_waiting_long_is_flagged(self):
        self.posting(id="wait", status="pending", firstSeen="2026-10-25", title="W", url="https://e.com/9")
        (self.tmp / "postings.json").write_text("[]", encoding="utf-8")
        text = weekly_digest.digest(self.tmp, TODAY)
        self.assertIn("| Waiting for your approval | 1 |", text)
        self.assertIn("for more than 7 days", text)

    def test_skills_line_lists_proposed_skills(self):
        import skills_report
        (self.tmp / "postings.json").write_text("[]", encoding="utf-8")
        self.assertIn("Skills report: no report yet", weekly_digest.digest(self.tmp, TODAY))
        self.posting(id="a", newSkills=["Quillfish"], url="https://e.com/1", title="A")
        self.posting(id="b", newSkills=["Quillfish", "Houdini"], url="https://e.com/2", title="B")
        skills_report.main(["--root", str(self.tmp), "--today", TODAY.isoformat()])
        text = weekly_digest.digest(self.tmp, TODAY, "https://github.com/o/r")
        self.assertIn("Skills report (2026-11-06): 2 of 2 postings have skill tags.", text)
        self.assertIn("**2 proposed skills to review:** Quillfish (2), Houdini (1).", text)
        self.assertIn("[Skills to review issue](https://github.com/o/r/issues?q=is%3Aissue+is%3Aopen+label%3Askills-to-review)", text)


if __name__ == "__main__":
    unittest.main()


class GoneSinceTests(Repo):
    def run_check(self, results, when):
        import datetime
        fetch = fake(results)
        return check_links.check_all(self.tmp, datetime.datetime(2026, 12, when, 5, 40), fetcher=fetch, workers=1)

    def save(self, report):
        (self.tmp / "reports").mkdir(exist_ok=True)
        (self.tmp / "reports" / "links.json").write_text(json.dumps(report), encoding="utf-8")

    def test_first_day_gone_is_kept_until_the_link_loads_again(self):
        self.posting(id="a", url="https://e.com/jobs/1")
        self.posting(id="b", url="https://e.com/jobs/2")
        gone, ok = (404, "https://e.com/jobs/1", ""), (200, "https://e.com/jobs/2", "job")
        day1 = self.run_check({"https://e.com/jobs/1": gone, "https://e.com/jobs/2": ok}, 1)
        rows = {r["id"]: r for r in day1["postings"]}
        self.assertEqual((rows["a"]["result"], rows["a"]["goneSince"]), ("gone", "2026-12-01"))
        self.assertNotIn("goneSince", rows["b"])
        self.save(day1)
        day3 = self.run_check({"https://e.com/jobs/1": gone, "https://e.com/jobs/2": (404, "https://e.com/jobs/2", "")}, 3)
        rows = {r["id"]: r for r in day3["postings"]}
        self.assertEqual((rows["a"]["goneSince"], rows["b"]["goneSince"]), ("2026-12-01", "2026-12-03"))
        self.assertIn("| 2026-12-01 |", check_links.to_markdown(day3))
        self.save(day3)
        day4 = self.run_check({"https://e.com/jobs/1": (200, "https://e.com/jobs/1", "job"), "https://e.com/jobs/2": gone}, 4)
        self.assertNotIn("goneSince", {r["id"]: r for r in day4["postings"]}["a"])       # it loads again
        self.save(day4)
        day5 = self.run_check({"https://e.com/jobs/1": gone, "https://e.com/jobs/2": gone}, 5)
        self.assertEqual({r["id"]: r["goneSince"] for r in day5["postings"]}, {"a": "2026-12-05", "b": "2026-12-03"})

    def test_old_report_without_the_field_uses_its_date(self):
        self.posting(id="a", url="https://e.com/jobs/1")
        self.save({"date": "2026-11-28", "postings": [{"id": "a", "result": "gone"}]})
        report = self.run_check({"https://e.com/jobs/1": (404, "https://e.com/jobs/1", "")}, 1)
        self.assertEqual(report["postings"][0]["goneSince"], "2026-11-28")
