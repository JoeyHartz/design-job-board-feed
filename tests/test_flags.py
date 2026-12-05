"""Offline tests for the WP7 candidate flags (docs/briefs/discovery-upgrade.md, Step 4):
old postings, reopened roles and agency-repost fingerprints. No network.

Each flag is only a flag: no candidate may be dropped because of it.
"""

import contextlib
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
SAMPLES = Path(__file__).resolve().parent / "samples"
sys.path.insert(0, str(REPO / "scripts"))

import build_feed  # noqa: E402
import collect_candidates  # noqa: E402
import fetch_jobs  # noqa: E402
import fingerprint  # noqa: E402

TODAY = dt.date(2026, 12, 5)
NOW = dt.datetime(2026, 12, 5, 7, 55, tzinfo=build_feed.ZoneInfo("America/Chicago"))

DESCRIPTION = (
    "We are looking for an Industrial Design Intern to join our consumer products team in Chicago for the "
    "summer. You will sketch early concepts by hand, build CAD models in SolidWorks and Rhino, render them in "
    "KeyShot and present your work to the product team every week. Students finishing their junior or senior "
    "year of an accredited industrial design program are encouraged to apply with a portfolio link.")
OTHER = (
    "Our marketing team needs a Junior Graphic Designer to produce social media assets, email headers, "
    "trade show banners and printed sales sheets. You will work in Illustrator, InDesign and Photoshop, "
    "prepare files for the printer, keep our brand guide up to date and help the copywriters lay out the "
    "quarterly catalog. One year of agency or in-house experience is preferred but not required.")


def date(days_ago):
    return (TODAY - dt.timedelta(days=days_ago)).isoformat()


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="flags-test-"))
        shutil.copytree(REPO / "config", self.tmp / "config")
        (self.tmp / "reports").mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def posting(self, pid, url, status, folder="industrial-design", **kw):
        d = json.loads((SAMPLES / "posting.json").read_text(encoding="utf-8"))
        d.update(id=pid, url=url, status=status, **kw)
        if status in ("closed", "hidden"):
            folder = "_archive/" + folder
        p = self.tmp / "postings" / folder / f"{pid}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return p

    def watch(self, wid, company, method="greenhouse"):
        d = json.loads((SAMPLES / "watchlist.json").read_text(encoding="utf-8"))
        d.update(id=wid, company=company, method=method, sourceUrl=f"https://boards-api.greenhouse.io/v1/boards/{wid}/jobs")
        p = self.tmp / "watchlist" / "industrial-design" / f"{wid}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, indent=2), encoding="utf-8")

    def collect(self, lists):
        """lists: {entry id: [rows]}. Uses the real new_jobs() filter (titles and known jobs)."""
        def fetcher(method, url, known):
            wid = url.split("/boards/")[1].split("/")[0]
            rows = lists.get(wid, [])
            shown = [r for r in rows if fetch_jobs.matches(r[0], fetch_jobs.keywords(self.tmp))]
            kept = [r for r in shown if not (fetch_jobs.job_keys(r[3]) & known)]
            return kept, len(rows), len(shown) - len(kept)
        return collect_candidates.collect(self.tmp, TODAY, NOW, fetcher=fetcher, workers=1)

    def save(self, report):
        (self.tmp / "reports" / "candidates.json").write_text(json.dumps(report), encoding="utf-8")

    @staticmethod
    def jobs(report):
        return {j["url"]: j for e in report["entries"] for j in e["jobs"]}


# --------------------------------------------------------------------------------------
# The SimHash port
# --------------------------------------------------------------------------------------

class FingerprintTests(unittest.TestCase):
    def test_sixty_four_bit_hex(self):
        fp = fingerprint.fingerprint(DESCRIPTION)
        self.assertRegex(fp, r"^[0-9a-f]{16}$")
        self.assertEqual(fp, fingerprint.fingerprint(DESCRIPTION))

    def test_pinned_value(self):
        # Regression pin for the port: a change here changes every stored fingerprint.
        self.assertEqual(fingerprint.fingerprint(DESCRIPTION), PINNED)

    def test_too_short_or_too_few_words_is_not_fingerprinted(self):
        self.assertEqual(fingerprint.fingerprint("Design intern. Figma and Keynote."), "")
        self.assertEqual(fingerprint.fingerprint("a" * 500), "")          # one long token: no shingles
        self.assertEqual(fingerprint.fingerprint(""), "")
        self.assertEqual(fingerprint.fingerprint(None), "")

    def test_markup_entities_and_links_are_ignored(self):
        html = ("<p>" + DESCRIPTION.replace(" by hand,", " by hand,&nbsp;</p><ul><li>")
                + " https://example.com/apply?id=1</li></ul>")
        self.assertEqual(fingerprint.fingerprint(html), fingerprint.fingerprint(DESCRIPTION))

    def test_normalize(self):
        self.assertEqual(fingerprint.normalize("<b>UX</b>&amp;UI — Design_Intern, 2027!"), "ux ui design intern 2027")
        self.assertEqual(fingerprint.normalize("a < b"), "a b")             # an unclosed "<" is just text

    def test_near_copies_match_and_different_jobs_do_not(self):
        a = fingerprint.fingerprint(DESCRIPTION)
        edited = fingerprint.fingerprint(DESCRIPTION.replace("in Chicago", "in Milwaukee"))
        self.assertGreaterEqual(fingerprint.similarity(a, edited), fingerprint.THRESHOLD)
        self.assertLess(fingerprint.similarity(a, fingerprint.fingerprint(OTHER)), fingerprint.THRESHOLD)
        self.assertEqual(fingerprint.similarity(a, a), 1.0)
        self.assertEqual(fingerprint.similarity(a, ""), 0.0)
        self.assertEqual(fingerprint.similarity(a, "not-a-hash"), 0.0)

    def test_similarity_counts_bits(self):
        self.assertEqual(fingerprint.similarity("0" * 16, "0" * 15 + "1"), 1 - 1 / 64)
        self.assertEqual(fingerprint.similarity("0" * 16, "f" * 16), 0.0)
        # 0.92 accepts at most 5 differing bits, as in career-ops.
        self.assertGreaterEqual(fingerprint.similarity("0" * 16, "0" * 14 + "1f"), 0.92)
        self.assertLess(fingerprint.similarity("0" * 16, "0" * 14 + "3f"), 0.92)

    def test_company_key(self):
        self.assertEqual(fingerprint.company_key("Acme, Inc."), "acmeinc")
        self.assertEqual(fingerprint.company_key("İstanbul Tekstil"), fingerprint.company_key("Istanbul Tekstil"))
        self.assertEqual(fingerprint.company_key("ＡＣＭＥ"), "acme")              # NFKC full-width
        self.assertNotEqual(fingerprint.company_key("Żubr"), fingerprint.company_key("Zubr"))
        self.assertNotEqual(fingerprint.company_key("アクメ株式会社"), fingerprint.company_key("Яндекс"))

    def test_cross_listings(self):
        fp = fingerprint.fingerprint(DESCRIPTION)
        offer = {"url": "https://agency.example/1", "company": "Agency", "fingerprint": fp}
        history = [
            {"url": "https://acme.example/1", "company": "Acme", "fingerprint": fp, "date": date(10)},
            {"url": "https://agency.example/2", "company": "Agency", "fingerprint": fp, "date": date(1)},   # same firm
            {"url": "https://agency.example/1", "company": "Other", "fingerprint": fp, "date": date(1)},    # same job
            {"url": "https://old.example/1", "company": "Old", "fingerprint": fp, "date": date(91)},        # too old
            {"url": "https://gfx.example/1", "company": "Gfx", "fingerprint": fingerprint.fingerprint(OTHER),
             "date": date(1)},
        ]
        found = fingerprint.cross_listings([offer], history, TODAY)
        self.assertEqual([(m[1]["url"], m[2]) for m in found], [("https://acme.example/1", 1.0)])
        self.assertEqual(fingerprint.cross_listings([dict(offer, fingerprint="")], history, TODAY), [])


# Computed by scripts/fingerprint.py when the port was written (Dec 5, 2026).
PINNED = "000af053546da95e"


# --------------------------------------------------------------------------------------
# Reopened roles
# --------------------------------------------------------------------------------------

class ReopenedTests(Repo):
    def test_only_closed_postings_past_the_wait_are_reopenable(self):
        self.posting("closed-long-ago", "https://acme.example/jobs/1", "closed", closedAt=date(31))
        self.posting("closed-recently", "https://acme.example/jobs/2", "closed", closedAt=date(30))
        self.posting("hidden-long-ago", "https://acme.example/jobs/3", "hidden", closedAt=date(200))
        self.posting("closed-no-date", "https://acme.example/jobs/4", "closed", closedAt="")
        self.posting("still-open", "https://acme.example/jobs/5", "open")
        self.posting("still-pending", "https://acme.example/jobs/6", "pending")
        got = fetch_jobs.reopenable(self.tmp, TODAY)
        self.assertEqual(sorted(got), ["closed-long-ago"])
        self.assertEqual(got["closed-long-ago"], fetch_jobs.job_keys("https://acme.example/jobs/1"))
        self.assertEqual(sorted(fetch_jobs.reopenable(self.tmp, TODAY, after_days=0)),
                         ["closed-long-ago", "closed-recently"])

    def test_known_keys_without_skip_is_unchanged(self):
        self.posting("closed-long-ago", "https://acme.example/jobs/1", "closed", closedAt=date(31))
        self.posting("still-open", "https://acme.example/jobs/5", "open")
        all_keys = fetch_jobs.known_keys(self.tmp)
        self.assertTrue(fetch_jobs.job_keys("https://acme.example/jobs/1") <= all_keys)
        skipped = fetch_jobs.known_keys(self.tmp, skip={"closed-long-ago"})
        self.assertFalse(fetch_jobs.job_keys("https://acme.example/jobs/1") & skipped)
        self.assertTrue(fetch_jobs.job_keys("https://acme.example/jobs/5") <= skipped)

    def test_collection_shows_reopened_roles_and_keeps_others_hidden(self):
        self.watch("acme", "Acme")
        self.posting("acme-id-intern", "https://acme.example/jobs/1", "closed", closedAt=date(45))
        self.posting("acme-gd-intern", "https://acme.example/jobs/2", "closed", closedAt=date(10))
        self.posting("acme-ux-intern", "https://acme.example/jobs/3", "hidden", closedAt=date(200))
        # The same requisition number on another site counts too.
        self.posting("acme-cmf", "https://acme.wd5.myworkdayjobs.com/x/job/CMF-Designer_JR-123456", "closed",
                     closedAt=date(60))
        rows = [fetch_jobs.row("Industrial Design Intern", "", "", "https://acme.example/jobs/1"),
                fetch_jobs.row("Graphic Design Intern", "", "", "https://acme.example/jobs/2"),
                fetch_jobs.row("UX Design Intern", "", "", "https://acme.example/jobs/3"),
                fetch_jobs.row("CMF Designer", "", "", "https://careers.acme.example/jobs/jr-123456"),
                fetch_jobs.row("Brand Designer", "", "", "https://acme.example/jobs/9")]
        jobs = self.jobs(self.collect({"acme": rows}))
        self.assertEqual(jobs["https://acme.example/jobs/1"]["reopened"], "acme-id-intern")
        self.assertEqual(jobs["https://careers.acme.example/jobs/jr-123456"]["reopened"], "acme-cmf")
        self.assertNotIn("https://acme.example/jobs/2", jobs, "closed 10 days ago: still hidden")
        self.assertNotIn("https://acme.example/jobs/3", jobs, "hidden postings never come back")
        self.assertNotIn("reopened", jobs["https://acme.example/jobs/9"])
        md = collect_candidates.to_markdown(self.collect({"acme": rows}))
        self.assertIn("reopened: acme-id-intern", md)

    def test_command_line_marks_reopened_and_old(self):
        self.posting("acme-id-intern", "https://acme.example/jobs/1", "closed", closedAt="2020-01-01")
        rows = [fetch_jobs.row("Industrial Design Intern", "", "2020-06-01", "https://acme.example/jobs/1"),
                fetch_jobs.row("Graphic Designer", "", "", "https://acme.example/jobs/2")]
        out = io.StringIO()
        with mock.patch.object(fetch_jobs, "ROOT", self.tmp), \
                mock.patch.dict(fetch_jobs.METHODS, {"fake": lambda url: iter(rows)}), \
                contextlib.redirect_stdout(out):
            self.assertEqual(fetch_jobs.main(["--method", "fake", "--url", "https://acme.example"]), 0)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0].split("\t")[4], "old reopened:acme-id-intern")
        self.assertEqual(len(lines[1].split("\t")), 4, "no fifth column without a flag")


# --------------------------------------------------------------------------------------
# Old postings
# --------------------------------------------------------------------------------------

class OldPostingTests(Repo):
    def test_old_only_past_the_threshold_and_only_from_a_real_date(self):
        self.watch("acme", "Acme")
        rows = [fetch_jobs.row("Design Intern A", "", date(91), "https://acme.example/a"),
                fetch_jobs.row("Design Intern B", "", date(90), "https://acme.example/b"),
                fetch_jobs.row("Design Intern C", "", "Posted 30+ Days Ago", "https://acme.example/c"),
                fetch_jobs.row("Design Intern D", "", "", "https://acme.example/d"),
                fetch_jobs.row("Design Intern E", "", date(400) + "T10:00:00Z", "https://acme.example/e")]
        jobs = self.jobs(self.collect({"acme": rows}))
        self.assertEqual(sorted(u for u, j in jobs.items() if j.get("old")),
                         ["https://acme.example/a", "https://acme.example/e"])
        self.assertTrue(all("old" not in j for u, j in jobs.items() if u[-1] in "bcd"))

    def test_threshold_comes_from_config(self):
        cfg = json.loads((self.tmp / "config" / "board.json").read_text(encoding="utf-8"))
        cfg["thresholds"]["oldPostingDays"] = 10
        (self.tmp / "config" / "board.json").write_text(json.dumps(cfg), encoding="utf-8")
        self.watch("acme", "Acme")
        jobs = self.jobs(self.collect({"acme": [fetch_jobs.row("Design Intern", "", date(11), "https://acme.example/a")]}))
        self.assertTrue(jobs["https://acme.example/a"]["old"])


# --------------------------------------------------------------------------------------
# Agency reposts
# --------------------------------------------------------------------------------------

class RepostTests(Repo):
    def test_same_description_at_two_employers_is_flagged_on_both(self):
        self.watch("acme", "Acme")
        self.watch("agency", "Talent Agency")
        report = self.collect({
            "acme": [fetch_jobs.row("Industrial Design Intern", "", "", "https://acme.example/1", DESCRIPTION),
                     fetch_jobs.row("Graphic Designer", "", "", "https://acme.example/2", OTHER)],
            "agency": [fetch_jobs.row("Design Intern (Contract)", "", "", "https://agency.example/9",
                                      DESCRIPTION.replace("in Chicago", "near Chicago"))]})
        jobs = self.jobs(report)
        self.assertEqual(jobs["https://agency.example/9"]["possibleRepost"]["url"], "https://acme.example/1")
        self.assertEqual(jobs["https://agency.example/9"]["possibleRepost"]["company"], "Acme")
        self.assertEqual(jobs["https://acme.example/1"]["possibleRepost"]["url"], "https://agency.example/9")
        self.assertNotIn("possibleRepost", jobs["https://acme.example/2"])
        self.assertIn("possible repost of Talent Agency", collect_candidates.to_markdown(report))

    def test_same_employer_is_not_an_agency_repost(self):
        self.watch("acme", "Acme")
        report = self.collect({"acme": [
            fetch_jobs.row("Industrial Design Intern", "", "", "https://acme.example/1", DESCRIPTION),
            fetch_jobs.row("Industrial Design Intern (Fall)", "", "", "https://acme.example/2", DESCRIPTION)]})
        self.assertFalse(any("possibleRepost" in j for j in self.jobs(report).values()))

    def test_history_keeps_hashes_for_the_window_only(self):
        self.watch("acme", "Acme")
        self.watch("agency", "Talent Agency")
        fp = fingerprint.fingerprint(DESCRIPTION)
        # Acme's job was added to the board weeks ago, so it is no longer a candidate:
        # only its hash in the history can match the agency's copy today.
        self.save({"date": date(1), "entries": [], "fingerprints": [
            {"fingerprint": fp, "entry": "acme", "company": "Acme", "url": "https://acme.example/1", "date": date(40)},
            {"fingerprint": fp, "entry": "x", "company": "Expired Co", "url": "https://x.example/1", "date": date(91)}]})
        report = self.collect({"agency": [
            fetch_jobs.row("Design Intern", "", "", "https://agency.example/9", DESCRIPTION)]})
        rp = self.jobs(report)["https://agency.example/9"]["possibleRepost"]
        self.assertEqual((rp["url"], rp["similarity"]), ("https://acme.example/1", 1.0))
        self.assertEqual(sorted(h["url"] for h in report["fingerprints"]),
                         ["https://acme.example/1", "https://agency.example/9"])
        self.assertEqual(sorted(report["fingerprints"][0]), ["company", "date", "entry", "fingerprint", "url"])

    def test_one_call_per_job_systems_carry_their_fingerprint(self):
        self.watch("sr", "SR Co", method="smartrecruiters")
        calls = []

        def detail(source, url):
            calls.append(url)
            return DESCRIPTION

        def run():
            return collect_candidates.collect(
                self.tmp, TODAY, NOW, workers=1, known=set(), detail={"smartrecruiters": detail},
                fetcher=lambda m, u, k: ([fetch_jobs.row("Design Intern", "", "", "https://sr.example/1")], 1, 0))
        report = run()
        self.assertEqual(len(calls), 1)
        self.save(report)
        report = run()
        self.assertEqual(len(calls), 1, "the job is read once; its fingerprint is carried")
        self.assertEqual(self.jobs(report)["https://sr.example/1"]["fingerprint"], fingerprint.fingerprint(DESCRIPTION))


# --------------------------------------------------------------------------------------
# Flags, never filters
# --------------------------------------------------------------------------------------

class FlagsNeverFilterTests(Repo):
    def test_flagging_everything_drops_nothing(self):
        self.watch("acme", "Acme")
        self.watch("agency", "Talent Agency")
        self.posting("acme-old", "https://acme.example/1", "closed", closedAt=date(200))
        lists = {"acme": [fetch_jobs.row("Industrial Design Intern", "", date(500), "https://acme.example/1", DESCRIPTION),
                          fetch_jobs.row("Graphic Designer", "", date(2), "https://acme.example/2", OTHER)],
                 "agency": [fetch_jobs.row("Design Intern", "", "", "https://agency.example/9", DESCRIPTION)]}
        flagged = self.collect(lists)

        cfg_path = self.tmp / "config" / "board.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["thresholds"].update(oldPostingDays=100000, repostSimilarity=1.01)
        cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
        with mock.patch.object(fetch_jobs, "reopenable", lambda *a, **k: {}):
            plain = self.collect(dict(lists, acme=lists["acme"][1:]))      # unflagged: the closed job stays hidden

        jobs = self.jobs(flagged)
        self.assertTrue(jobs["https://acme.example/1"]["old"])
        self.assertEqual(jobs["https://acme.example/1"]["reopened"], "acme-old")
        self.assertIn("possibleRepost", jobs["https://agency.example/9"])
        self.assertFalse(any(k in j for j in self.jobs(plain).values() for k in ("old", "reopened", "possibleRepost")))
        # Every unflagged candidate is still a candidate when flagged; flags only add.
        self.assertLessEqual(set(self.jobs(plain)), set(jobs))
        for url, j in self.jobs(plain).items():
            for k, v in j.items():
                self.assertEqual(jobs[url][k], v, (url, k))


# --------------------------------------------------------------------------------------
# G7 and the build, for reopened roles
# --------------------------------------------------------------------------------------

G7_CHECK = "Every candidate first listed since the last run is added or skipped with a reason"
REOPEN_CHECK = "Reopened postings are saved as pending (approval required)"


class ReopenedBuildTests(Repo):
    URL = "https://acme.example/jobs/1"

    def setUp(self):
        super().setUp()
        (self.tmp / "logs/2026/12").mkdir(parents=True)
        (self.tmp / "logs/2026/12/2026-12-03_0755-CT_collection.md").write_text("# last run\n", encoding="utf-8")
        self.path = self.posting("acme-id-intern", self.URL, "closed", closedAt=date(45),
                                 closedReason="no longer listed")
        self.save({"date": TODAY.isoformat(), "entries": [{"id": "acme", "jobs": [
            {"title": "Industrial Design Intern", "url": self.URL, "firstListed": date(0),
             "reopened": "acme-id-intern"}]}]})

    def git(self, *args):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
        subprocess.run(["git", *args], cwd=self.tmp, check=True, capture_output=True, env=env)

    def check(self, pending):
        (self.tmp / "run").mkdir(exist_ok=True)
        (self.tmp / "run" / "pending.json").write_text(json.dumps(pending), encoding="utf-8")
        b = build_feed.Build(self.tmp, "collection", today=TODAY, now=NOW)
        b.run()
        return {name: (ok, detail) for name, ok, detail in b.checks}

    def reopen(self, status):
        d = json.loads(self.path.read_text(encoding="utf-8"))
        d.update(status=status, closedAt="", closedReason="", lastUpdated=date(0))
        d["statusHistory"].append({"date": date(0), "status": status, "reason": "reopened: listed again"})
        self.path.write_text(json.dumps(d, indent=2), encoding="utf-8")

    def test_closed_posting_does_not_count_as_added(self):
        ok, detail = self.check({"skipped": []})[G7_CHECK]
        self.assertFalse(ok)
        self.assertIn("reopened acme-id-intern still closed", detail)

    def test_reopened_as_pending_counts(self):
        self.reopen("pending")
        ok, detail = self.check({"skipped": []})[G7_CHECK]
        self.assertTrue(ok, detail)
        moved = list((self.tmp / "postings").rglob("acme-id-intern.json"))
        self.assertEqual([p.parent.name for p in moved], ["industrial-design"], "back out of _archive")
        self.assertEqual(json.loads(moved[0].read_text(encoding="utf-8"))["status"], "pending")

    def test_skipped_with_a_reason_counts(self):
        ok, detail = self.check({"skipped": [{"url": self.URL, "reason": "now asks for 3 years' experience"}]})[G7_CHECK]
        self.assertTrue(ok, detail)

    def test_reopening_straight_to_open_fails(self):
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.reopen("open")
        rows = self.check({"skipped": []})
        self.assertFalse(rows[REOPEN_CHECK][0])
        self.assertIn("acme-id-intern", rows[REOPEN_CHECK][1])

    def test_reopening_as_pending_passes(self):
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.reopen("pending")
        rows = self.check({"skipped": []})
        self.assertTrue(rows[REOPEN_CHECK][0], rows[REOPEN_CHECK][1])


if __name__ == "__main__":
    unittest.main()
