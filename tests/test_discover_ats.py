"""Tests for scripts/discover_ats.py: link parsing, the identity check and name collisions.

Offline: fetch_jobs.run(), get_json() and get_page() are replaced with fakes that
answer for the boards each test sets up.
"""

import contextlib
import datetime as dt
import gzip
import io
import json
import shutil
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
# Live approval state in config/ (rejected and deferred proposals) changes as Joey ticks the
# watchlist issue; tests start from none, so a real rejection never changes a result.
LIVE_STATE = shutil.ignore_patterns("watchlist-rejected.json", "watchlist-deferred.json")
sys.path.insert(0, str(REPO / "scripts"))

import discover_ats as da  # noqa: E402
import fetch_jobs  # noqa: E402

NOW = dt.datetime(2026, 12, 5, 13, 0)
GH = "https://boards-api.greenhouse.io/v1/boards/{}/jobs"


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


class Boards:
    """Fake job systems. jobs: {sourceUrl: [(title, url)]}; names: {identity URL: name};
    pages: {page URL: html}."""

    def __init__(self, jobs=None, names=None, pages=None):
        self.jobs, self.names, self.pages, self.read = jobs or {}, names or {}, pages or {}, []

    def run(self, method, url, show_all=False):
        self.read.append((method, url))
        if url not in self.jobs:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        rows = [fetch_jobs.row(t, "", "", u, text="DESCRIPTION SENTINEL") for t, u in self.jobs[url]]
        return rows, len(rows)

    def get_json(self, url, data=None):
        for key, name in self.names.items():
            if url.startswith(key):
                return {"name": name} if "greenhouse" in url else {"content": [{"company": {"name": name}}]}
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    def get_page(self, url):
        if url in self.pages:
            return self.pages[url], url
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    @contextlib.contextmanager
    def serve(self):
        with mock.patch.object(fetch_jobs, "run", self.run), \
                mock.patch.object(fetch_jobs, "get_json", self.get_json), \
                mock.patch.object(fetch_jobs, "get_page", self.get_page):
            yield self


class Repo(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="discover-"))
        shutil.copytree(REPO / "config", self.root / "config", ignore=LIVE_STATE)
        (self.root / "postings").mkdir()
        (self.root / "watchlist").mkdir()
        self.registry([])

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def registry(self, rows):
        folder = self.root / "data" / "registry"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "boards.ndjson.gz").write_bytes(gzip.compress("".join(json.dumps(r) + "\n" for r in rows).encode()))
        write_json(folder / "SOURCE.json", {"commit": "abc1234", "rows": len(rows)})

    def entry(self, eid, company, careers="", method="search", status="active"):
        write_json(self.root / "watchlist" / "graphic-design" / f"{eid}.json",
                   {"schemaVersion": 1, "id": eid, "company": company, "programs": ["GD"], "status": status,
                    "method": method, "sourceUrl": "", "careersUrl": careers, "statusHistory": []})

    def posting(self, pid, company, url):
        write_json(self.root / "postings" / "graphic-design" / f"{pid}.json",
                   {"id": pid, "company": company, "url": url, "status": "open", "title": "Designer"})

    def discover(self, boards, probe=True, only=None):
        with boards.serve():
            return da.discover(self.root, NOW, only=only, probe=probe, workers=1)

    def by_id(self, report):
        out = {p["id"]: ("proposal", p) for p in report["proposals"]}
        out.update({f["id"]: ("followUp", f) for f in report["followUp"]})
        return out


class LinkParsing(unittest.TestCase):
    def test_links_become_fetch_jobs_source_urls(self):
        cases = {
            "https://job-boards.greenhouse.io/acme/jobs/123": ("greenhouse", GH.format("acme")),
            "https://boards.greenhouse.io/embed/job_board?for=acme": ("greenhouse", GH.format("acme")),
            "https://job-boards.eu.greenhouse.io/acme": ("greenhouse",
                                                         "https://boards-api.eu.greenhouse.io/v1/boards/acme/jobs"),
            "https://jobs.lever.co/acme/abc-123": ("lever", "https://api.lever.co/v0/postings/acme?mode=json"),
            "https://jobs.ashbyhq.com/Acme/123": ("ashby", "https://api.ashbyhq.com/posting-api/job-board/Acme"),
            "https://jobs.smartrecruiters.com/Acme/3002": ("smartrecruiters",
                                                           "https://api.smartrecruiters.com/v1/companies/Acme/postings"),
            "https://acme.wd5.myworkdayjobs.com/en-US/Careers/job/Chicago/X_JR-1": (
                "workday", "https://acme.wd5.myworkdayjobs.com/Careers"),
            "https://acme.breezy.hr/p/123": ("breezy", "https://acme.breezy.hr"),
            "https://acme.applytojob.com/apply/x": ("jazzhr", "https://acme.applytojob.com/apply"),
            "https://acme.bamboohr.com/careers/12": ("bamboohr", "https://acme.bamboohr.com/careers/list"),
        }
        for url, want in cases.items():
            with self.subTest(url=url):
                self.assertEqual(da.link_board(url), want)

    def test_non_board_links_are_ignored(self):
        for url in ("https://www.linkedin.com/jobs/view/1/", "https://careers.acme.com/jobs/1",
                    "https://www.breezy.hr/", "https://apply.workable.com/j/ABC", ""):
            with self.subTest(url=url):
                self.assertIsNone(da.link_board(url))

    def test_registry_rows_map_to_sources(self):
        self.assertEqual(da.registry_source({"ats": "phenom", "careers_url": "https://careers.afl.example"}),
                         ("phenom", "https://careers.afl.example"))
        self.assertIsNone(da.registry_source({"ats": "join", "careers_url": "https://join.com/companies/acme"}))
        self.assertIsNone(da.registry_source({"ats": "workday",
                                              "careers_url": "https://wd5.myworkdaysite.com/recruiting/acme/x"}))

    def test_domains(self):
        self.assertEqual(da.domain_of("https://careers.duolingo.com/jobs/1"), "duolingo.com")
        self.assertEqual(da.domain_of("https://jobs.example.co.uk/x"), "example.co.uk")
        self.assertEqual(da.domain_of("https://job-boards.greenhouse.io/acme"), "")
        self.assertEqual(da.domain_of("https://www.wayup.com/x", shared={"wayup.com"}), "")


class Names(unittest.TestCase):
    def test_names_agree_only_on_the_same_company(self):
        key = da.name_key
        self.assertTrue(da.names_agree("Palantir Technologies", key("Palantir")))
        self.assertTrue(da.names_agree("Duolingo", key("Duolingo, Inc.")))
        self.assertFalse(da.names_agree("Kaleidoscope Innovation", key("Kaleidoscope")))
        self.assertFalse(da.names_agree("AFL Telecommunications", key("AFL")))
        self.assertFalse(da.names_agree("Australian Football League", key("AFL")))

    def test_title_names(self):
        self.assertEqual(da.title_names("Careers at AFL | Home"), ["AFL"])
        self.assertEqual(da.title_names("Monogram Jobs"), ["Monogram"])
        self.assertEqual(da.title_names("Openings at Duolingo"), ["Duolingo"])

    def test_probe_slugs_never_cut_a_name_to_one_word(self):
        self.assertEqual(da.slugs("Jack Morton Worldwide"), ["jack-morton-worldwide", "jackmortonworldwide"])
        self.assertNotIn("jack", da.slugs("Jack Morton Worldwide"))
        self.assertEqual(da.slugs("Acme Group (Chicago)"), ["acme-group", "acmegroup", "acme"])


class Identity(Repo):
    def test_duolingo_style_collision_proposes_the_verified_board(self):
        # The registry has the name on Breezy and on Greenhouse; only Greenhouse's jobs are on the company's site.
        self.registry([{"ats": "breezy", "board": "duo", "careers_url": "https://duo.breezy.hr", "name": "Duo"},
                       {"ats": "greenhouse", "region": "us", "board": "duo",
                        "careers_url": "https://job-boards.greenhouse.io/duo", "name": "Duo"}])
        self.entry("duo", "Duo", careers="https://careers.duo.example/")
        boards = Boards(jobs={"https://duo.breezy.hr": [("Account Manager", "https://duo.breezy.hr/p/1")],
                              GH.format("duo"): [("Graphic Designer", "https://careers.duo.example/jobs/9?gh_jid=9")]},
                        names={"https://boards-api.greenhouse.io/v1/boards/duo": "Duo"},
                        pages={"https://duo.breezy.hr": "<title>Openings at Duo</title>"})
        kind, p = self.by_id(self.discover(boards))["duo"]
        self.assertEqual(kind, "proposal")
        self.assertEqual((p["method"], p["sourceUrl"], p["verdict"]), ("greenhouse", GH.format("duo"), "verified"))
        self.assertTrue(any(e.startswith("domain:") for e in p["evidence"]))
        self.assertEqual([(o["method"], o["verdict"]) for o in p["alsoSeen"]], [("breezy", "name-only")])

    def test_afl_style_name_only_is_proposed_but_marked(self):
        self.registry([{"ats": "phenom", "board": "careers.afl.example", "careers_url": "https://careers.afl.example",
                        "name": "AFL"}])
        self.entry("afl", "AFL")
        self.posting("afl-1", "AFL", "https://www.linkedin.com/jobs/view/1/")
        boards = Boards(jobs={"https://careers.afl.example": [("Graphic Designer", "https://careers.afl.example/j/1")]},
                        pages={"https://careers.afl.example": "<title>Careers at AFL</title>"})
        kind, p = self.by_id(self.discover(boards))["afl"]
        self.assertEqual((kind, p["verdict"]), ("proposal", "name-only"))

    def test_afl_style_domain_disagreement_is_a_collision(self):
        # The entry's own posting is on afl-sports.example; the board is another AFL's site.
        self.registry([{"ats": "phenom", "board": "careers.afl.example", "careers_url": "https://careers.afl.example",
                        "name": "AFL"}])
        self.entry("afl", "AFL")
        self.posting("afl-1", "AFL", "https://jobs.afl-sports.example/design-intern")
        boards = Boards(jobs={"https://careers.afl.example": [("Graphic Designer", "https://careers.afl.example/j/1")]},
                        pages={"https://careers.afl.example": "<title>Careers at AFL</title>"})
        kind, f = self.by_id(self.discover(boards))["afl"]
        self.assertEqual(kind, "followUp")
        self.assertIn("name collision", f["reason"])
        self.assertEqual(f["candidates"][0]["verdict"], "conflict")

    def test_board_that_names_another_company_is_a_conflict(self):
        self.registry([{"ats": "greenhouse", "region": "us", "board": "capsule",
                        "careers_url": "https://job-boards.greenhouse.io/capsule", "name": "Capsule"}])
        self.entry("capsule", "Capsule")
        boards = Boards(jobs={GH.format("capsule"): [("Designer", "https://job-boards.greenhouse.io/capsule/jobs/1")]},
                        names={"https://boards-api.greenhouse.io/v1/boards/capsule": "Capsule Pharmacy Labs Inc"})
        kind, f = self.by_id(self.discover(boards, probe=False))["capsule"]
        self.assertEqual((kind, f["candidates"][0]["verdict"]), ("followUp", "conflict"))

    def test_registry_name_alone_is_not_proof(self):
        self.registry([{"ats": "jazzhr", "board": "acme", "careers_url": "https://acme.applytojob.com/apply",
                        "name": "Acme"}])
        self.entry("acme", "Acme")
        boards = Boards(jobs={"https://acme.applytojob.com/apply": [("Designer", "https://acme.applytojob.com/apply/1")]})
        kind, f = self.by_id(self.discover(boards, probe=False))["acme"]
        self.assertEqual((kind, f["candidates"][0]["verdict"]), ("followUp", "unconfirmed"))

    def test_posting_link_is_proof_and_outweighs_a_different_board_name(self):
        self.entry("nlg", "National Life Group")
        self.posting("nlg-1", "National Life Group", "https://job-boards.greenhouse.io/nlginterns/jobs/44")
        boards = Boards(jobs={GH.format("nlginterns"): [("Graphic Design Intern",
                                                          "https://job-boards.greenhouse.io/nlginterns/jobs/44")]},
                        names={"https://boards-api.greenhouse.io/v1/boards/nlginterns": "NLG Interns"})
        kind, p = self.by_id(self.discover(boards))["nlg"]
        self.assertEqual((kind, p["verdict"], p["via"]), ("proposal", "verified", "link"))

    def test_two_verified_boards_are_ambiguous(self):
        self.entry("acme", "Acme", careers="https://job-boards.greenhouse.io/acme")
        self.posting("acme-1", "Acme", "https://jobs.lever.co/acme/1")
        boards = Boards(jobs={GH.format("acme"): [("Designer", "https://job-boards.greenhouse.io/acme/jobs/1")],
                              "https://api.lever.co/v0/postings/acme?mode=json": [("Designer",
                                                                                   "https://jobs.lever.co/acme/1")]})
        kind, f = self.by_id(self.discover(boards))["acme"]
        self.assertEqual(kind, "followUp")
        self.assertIn("ambiguous", f["reason"])

    def test_entries_on_one_board_are_marked(self):
        for eid in ("brand-a", "brand-b"):
            self.entry(eid, eid.title(), careers="https://job-boards.greenhouse.io/parent")
        boards = Boards(jobs={GH.format("parent"): [("Designer", "https://job-boards.greenhouse.io/parent/jobs/1")]})
        found = self.by_id(self.discover(boards, probe=False))
        self.assertEqual(found["brand-a"][1]["sameBoardAs"], ["brand-b"])
        self.assertEqual(found["brand-b"][1]["sameBoardAs"], ["brand-a"])

    def test_empty_board_is_not_proposed(self):
        self.entry("acme", "Acme", careers="https://job-boards.greenhouse.io/acme")
        boards = Boards(jobs={GH.format("acme"): []})
        kind, f = self.by_id(self.discover(boards, probe=False))["acme"]
        self.assertEqual((kind, f["candidates"][0]["verdict"]), ("followUp", "empty"))

    def test_rejected_board_is_never_proposed_again(self):
        self.entry("acme", "Acme", careers="https://job-boards.greenhouse.io/acme")
        write_json(self.root / "config" / "watchlist-rejected.json",
                   [{"id": "acme", "board": da.board_key("greenhouse", GH.format("acme"))}])
        boards = Boards(jobs={GH.format("acme"): [("Designer", "https://job-boards.greenhouse.io/acme/jobs/1")]})
        kind, f = self.by_id(self.discover(boards, probe=False))["acme"]
        self.assertEqual(kind, "followUp")
        self.assertNotIn(("greenhouse", GH.format("acme")), boards.read)

    def test_probe_runs_only_when_nothing_else_is_usable(self):
        self.entry("acme", "Acme Studio", careers="https://job-boards.greenhouse.io/acmestudio")
        boards = Boards(jobs={GH.format("acmestudio"): [("Designer", "https://job-boards.greenhouse.io/x/jobs/1")]})
        self.discover(boards)
        self.assertEqual(boards.read, [("greenhouse", GH.format("acmestudio"))])

    def test_probe_finds_a_board_by_slug_and_checks_its_name(self):
        self.entry("acme", "Acme Studio")
        boards = Boards(jobs={GH.format("acme-studio"): [("Designer", "https://job-boards.greenhouse.io/x/jobs/1")]},
                        names={"https://boards-api.greenhouse.io/v1/boards/acme-studio": "Acme Studio"})
        kind, p = self.by_id(self.discover(boards))["acme"]
        self.assertEqual((kind, p["via"], p["verdict"]), ("proposal", "probe", "name-only"))
        self.assertTrue(all(m in da.PROBE_METHODS for m, _ in boards.read))

    def test_only_active_search_and_page_entries(self):
        self.entry("a", "A Co", careers="https://job-boards.greenhouse.io/a")
        self.entry("b", "B Co", careers="https://job-boards.greenhouse.io/b", method="greenhouse")
        self.entry("c", "C Co", careers="https://job-boards.greenhouse.io/c", status="inactive")
        report = self.discover(Boards(), probe=False)
        self.assertEqual(sorted(self.by_id(report)), ["a"])


class EmployerCareersPage(Repo):
    """Step 6: Built In's terms forbid automated reading, so boards are found through the
    employer's own careers page instead, and a Built In link is never read or trusted."""

    WD = "https://acme.wd5.myworkdayjobs.com/Acme_Careers"

    def test_careers_page_link_to_a_board_is_proof(self):
        self.entry("acme", "Acme", careers="https://www.acme.example/careers", method="page")
        page = ('<a href="https://acme.wd5.myworkdayjobs.com/en-US/Acme_Careers?jobFamilyGroup=1">Jobs</a>'
                '<a href="https://acme.wd5.myworkdayjobs.com/Acme_Careers/introduceYourself">Sign up</a>')
        boards = Boards(jobs={self.WD: [("Industrial Design Intern", "https://acme.wd5.myworkdayjobs.com/x/1")]},
                        pages={"https://www.acme.example/careers": page})
        kind, p = self.by_id(self.discover(boards))["acme"]
        self.assertEqual((kind, p["method"], p["sourceUrl"], p["verdict"], p["via"]),
                         ("proposal", "workday", self.WD, "verified", "careers page"))
        self.assertIn("link: the employer's careers page https://www.acme.example/careers links to it", p["evidence"])

    def test_careers_page_is_read_only_when_nothing_else_is_usable(self):
        self.entry("acme", "Acme", careers="https://www.acme.example/careers")
        self.posting("acme-1", "Acme", "https://job-boards.greenhouse.io/acme/jobs/1")
        boards = Boards(jobs={GH.format("acme"): [("Designer", "https://job-boards.greenhouse.io/acme/jobs/1")]})
        pages = []
        orig = boards.get_page
        boards.get_page = lambda url: (pages.append(url), orig(url))[1]
        self.discover(boards)
        self.assertEqual(pages, [])

    def test_careers_page_that_cant_be_read_falls_through_to_the_probe(self):
        self.entry("acme", "Acme Studio", careers="https://www.acme.example/careers")
        boards = Boards(jobs={GH.format("acme-studio"): [("Designer", "https://job-boards.greenhouse.io/x/jobs/1")]},
                        names={"https://boards-api.greenhouse.io/v1/boards/acme-studio": "Acme Studio"})
        kind, p = self.by_id(self.discover(boards))["acme"]
        self.assertEqual((kind, p["via"]), ("proposal", "probe"))

    def test_built_in_is_never_read_or_taken_for_the_employer(self):
        for url in ("https://www.builtinchicago.org/company/acme/jobs", "https://builtin.com/job/designer/1",
                    "https://www.builtinseattle.com/job/x/2", "https://builtinlondon.uk/job/x/3"):
            with self.subTest(url=url):
                self.assertTrue(da.is_job_board(url))
                self.assertEqual(da.domain_of(url), "")
        self.entry("acme", "Acme", careers="https://www.builtinchicago.org/company/acme/jobs", method="page")
        self.posting("acme-1", "Acme", "https://www.builtinseattle.com/job/designer/9")
        boards = Boards()
        read = []
        boards.get_page = lambda url: (read.append(url), Boards.get_page(boards, url))[1]
        kind, f = self.by_id(self.discover(boards))["acme"]
        self.assertEqual(kind, "followUp")
        self.assertFalse([u for u in read if "builtin" in u], read)
        self.assertIn("Built In", f["reason"])
        self.assertIn("employer's own careers link", f["reason"])

    def test_page_entry_reads_its_own_source_url_when_it_is_the_employer_site(self):
        self.entry("acme", "Acme", careers="https://www.builtinchicago.org/company/acme/jobs", method="page")
        path = self.root / "watchlist" / "graphic-design" / "acme.json"
        d = json.loads(path.read_text(encoding="utf-8"))
        d["sourceUrl"] = "https://acme.example/jobs"
        write_json(path, d)
        boards = Boards(jobs={GH.format("acme"): [("Designer", "https://job-boards.greenhouse.io/acme/jobs/1")]},
                        pages={"https://acme.example/jobs": '<iframe src="https://boards.greenhouse.io/embed/job_board?for=acme">'})
        kind, p = self.by_id(self.discover(boards, probe=False))["acme"]
        self.assertEqual((kind, p["method"], p["via"]), ("proposal", "greenhouse", "careers page"))

    def test_careers_page_that_cant_be_read_is_named_in_the_follow_up(self):
        self.entry("acme", "Acme", careers="https://www.acme.example/careers")
        kind, f = self.by_id(self.discover(Boards()))["acme"]
        self.assertEqual(kind, "followUp")
        self.assertIn("careers page couldn't be read", f["reason"])
        self.assertEqual(list(f["pageErrors"]), ["https://www.acme.example/careers"])
        self.assertIn("HTTPError", f["pageErrors"]["https://www.acme.example/careers"])

    def test_icims_hosts_with_a_region_prefix(self):
        self.assertEqual(da.link_board("https://careersus-shure.icims.com/jobs/search?ss=1"),
                         ("icims", "https://careersus-shure.icims.com/jobs/search?ss=1"))
        self.assertEqual(da.link_board("https://uscareers-acme.icims.com/jobs/12/x/job"),
                         ("icims", "https://uscareers-acme.icims.com/jobs/search?ss=1"))
        self.assertIsNone(da.link_board("https://www.icims.com/products"))


class Output(Repo):
    def test_report_has_titles_only_and_changes_nothing_else(self):
        self.entry("acme", "Acme", careers="https://job-boards.greenhouse.io/acme")
        before = sorted(p.read_bytes() for p in (self.root / "watchlist").rglob("*.json"))
        boards = Boards(jobs={GH.format("acme"): [(f"Designer {i}", f"https://job-boards.greenhouse.io/acme/jobs/{i}")
                                                  for i in range(8)] + [("Accountant", "https://x.example/1")]})
        with boards.serve(), contextlib.redirect_stdout(io.StringIO()):
            da.main(["--root", str(self.root), "--workers", "1"])
        self.assertEqual(sorted(p.read_bytes() for p in (self.root / "watchlist").rglob("*.json")), before)
        data = json.loads((self.root / "reports" / "watchlist-proposals.json").read_text(encoding="utf-8"))
        p = data["proposals"][0]
        self.assertEqual((p["jobCount"], p["designJobs"], len(p["sampleTitles"])), (9, 8, 5))
        for name in ("watchlist-proposals.json", "watchlist-proposals.md"):
            self.assertNotIn("SENTINEL", (self.root / "reports" / name).read_text(encoding="utf-8"))
        self.assertIn("| `acme` Acme | search | greenhouse:", (self.root / "reports" / "watchlist-proposals.md")
                      .read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
