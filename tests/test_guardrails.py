"""Guardrail tests for the discovery upgrade (docs/briefs/discovery-upgrade.md, G1-G7).

Work on where candidate jobs come from must never change how a job is judged.
Each test class pins one invariant. Offline: every network call is stubbed with
the recorded responses in tests/samples/guardrails/.

  G1  The vetting rules are unchanged (pinned SHA-256).
  G2  Every source goes through the one dispatcher, fetch_jobs.run(), and the same
      matches() and known_keys().
  G3  No discovery or report script creates or edits a posting file.
  G4  No such script changes a watchlist entry's method, sourceUrl or status.
  G5  No candidate carries a link on a blockedUrlHosts host (LinkedIn).
  G6  No job description text is written to disk.
  G7  Every candidate first listed since the last run is added or skipped with a reason
      (a "reopened" candidate counts as added only once its closed posting is reopened).

The WP7 flags (old, reopened, possibleRepost) are flags, never filters: see tests/test_flags.py.
"""

import contextlib
import copy
import datetime as dt
import hashlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
SAMPLES = Path(__file__).resolve().parent / "samples"
FIXTURES = SAMPLES / "guardrails"
sys.path.insert(0, str(REPO / "scripts"))

import build_feed  # noqa: E402
import build_site  # noqa: E402
import check_links  # noqa: E402
import collect_candidates  # noqa: E402
import discover_ats  # noqa: E402
import discover_new_employers  # noqa: E402
import employers_report  # noqa: E402
import fetch_jobs  # noqa: E402
import fingerprint  # noqa: E402
import gzip  # noqa: E402
import list_index  # noqa: E402
import new_entries  # noqa: E402
import refresh_registry  # noqa: E402
import registry_sweep  # noqa: E402
import skills_report  # noqa: E402
import trends_reports  # noqa: E402
import weekly_digest  # noqa: E402

TODAY = dt.date(2026, 12, 5)
NOW = dt.datetime(2026, 12, 5, 7, 55, tzinfo=build_feed.ZoneInfo("America/Chicago"))

# Text placed in every description the fixtures send. It must never reach a file (G6).
SENTINEL = "GUARDRAIL SENTINEL"

# The six titles every provider fixture lists, in this order.
TITLES = ["Industrial Design Intern", "Junior Graphic Designer", "UX Design Intern", "Packaging Designer",
          "Design Release Engineer", "Accountant"]
# "UX Design Intern" is already on the board for every provider (a posting in the fixture repo).
KNOWN_TITLE = "UX Design Intern"
# "Packaging Designer" has a LinkedIn link wherever the job system sends the link itself.
BLOCKED_TITLE = "Packaging Designer"

SOURCES = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
    "lever": "https://api.lever.co/v0/postings/acme?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/acme",
    "bamboohr": "https://acme.bamboohr.com/careers/list",
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/acme/postings",
    "workday": "https://acme.wd5.myworkdayjobs.com/Careers",
    "justidjobs": "https://justidjobs.com/jobs?level=internship",
    "workable": "https://apply.workable.com/acme",
    "recruitee": "https://acme.recruitee.com",
    "breezy": "https://acme.breezy.hr",
    "rippling": "https://ats.rippling.com/acme/jobs",
    "personio": "https://acme.jobs.personio.de",
    "teamtailor": "https://acme.teamtailor.com",
    "jazzhr": "https://acme.applytojob.com/apply",
    "applicantpro": "https://acme.applicantpro.com/jobs/",
    "icims": "https://careers-acme.icims.com/jobs/search?ss=1",
    "jobvite": "https://jobs.jobvite.com/acme",
    "successfactors": "https://jobs.acme.example",
    "phenom": "https://careers.acme.example/us/en",
    "oraclecloud": "https://acme.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1",
    "eightfold": "https://acme.eightfold.ai/careers?domain=acme.example",
}
# The link of the "UX Design Intern" job in each provider's fixture.
KNOWN_URLS = {
    "greenhouse": "https://job-boards.greenhouse.io/acme/jobs/1002",
    "lever": "https://jobs.lever.co/acme/lever-2",
    "ashby": "https://jobs.ashbyhq.com/acme/ashby-2",
    "bamboohr": "https://acme.bamboohr.com/careers/202",
    "smartrecruiters": "https://jobs.smartrecruiters.com/acme/3002",
    "workday": "https://acme.wd5.myworkdayjobs.com/Careers/job/Chicago/UX-Design-Intern_JR-400002",
    "justidjobs": "https://careers.example.org/jobs/502",
    "workable": "https://apply.workable.com/j/WK2",
    "recruitee": "https://acme.recruitee.com/o/recruitee-2",
    "breezy": "https://acme.breezy.hr/p/breezy-2",
    "rippling": "https://ats.rippling.com/acme/jobs/rippling-2",
    "personio": "https://acme.jobs.personio.de/job/802",
    "teamtailor": "https://acme.teamtailor.com/jobs/502-job",
    "jazzhr": "https://acme.applytojob.com/apply/JZ2/Job-2",
    "applicantpro": "https://acme.applicantpro.com/jobs/602",
    "icims": "https://careers-acme.icims.com/jobs/4002/job-2/job",
    "jobvite": "https://jobs.jobvite.com/acme/job/jv2",
    "successfactors": "https://jobs.acme.example/job/Chicago-Job-2/5002/",
    "phenom": "https://careers.acme.example/us/en/job/PH2/UX-Design-Intern",
    "oraclecloud": "https://acme.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/902",
    "eightfold": "https://acme.eightfold.ai/careers/job/1443000002",
}
# Providers whose fixture gives the job's link as data, so it can be a LinkedIn link.
LINK_FROM_DATA = ("greenhouse", "lever", "ashby", "workable", "recruitee", "breezy", "rippling", "teamtailor",
                  "oraclecloud", "eightfold")

FEEDS = json.loads((FIXTURES / "feeds.json").read_text(encoding="utf-8"))
JUSTIDJOBS_HTML = (FIXTURES / "justidjobs.html").read_text(encoding="utf-8")
# XML and HTML job lists, keyed by full URL, or by URL without its query.
PAGES = json.loads((FIXTURES / "pages.json").read_text(encoding="utf-8"))


def fake_http(url, data=None):
    key = url.split("?")[0]
    if key not in FEEDS:
        raise urllib.error.URLError(f"no fixture for {url}")
    if isinstance(FEEDS[key], dict) and "__http_error__" in FEEDS[key]:
        raise urllib.error.HTTPError(url, FEEDS[key]["__http_error__"], "fixture error", {}, None)
    return copy.deepcopy(FEEDS[key])


def fake_http_text(url):
    if url.startswith("https://justidjobs.com/"):
        return JUSTIDJOBS_HTML
    if url.endswith("/robots.txt"):
        return ""                                   # no robots.txt rules: everything allowed
    for key in (url, url.split("?")[0]):
        if key in PAGES:
            return PAGES[key]
    raise urllib.error.URLError(f"no fixture for {url}")


@contextlib.contextmanager
def offline():
    """Serve every job list from the recorded fixtures; any other request fails."""
    with mock.patch.object(fetch_jobs, "http", fake_http), \
            mock.patch.object(fetch_jobs, "http_text", fake_http_text), \
            mock.patch.object(fetch_jobs, "http_page", lambda url: (fake_http_text(url), url)), \
            mock.patch.dict(fetch_jobs.ROBOTS, clear=True), \
            mock.patch.object(check_links, "fetch", lambda url: (200, url, "")):
        yield


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode("utf-8")).hexdigest()


def snapshot(folder):
    """{relative path: sha256} for every file under folder."""
    return {str(p.relative_to(folder)): sha(p.read_bytes()) for p in sorted(folder.rglob("*")) if p.is_file()}


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def make_repo(root):
    """A small board: the real config, one known posting per provider (in every status),
    and one watchlist entry per method."""
    shutil.copytree(REPO / "config", root / "config")
    base = json.loads((SAMPLES / "posting.json").read_text(encoding="utf-8"))
    statuses = ["open", "pending", "closed", "hidden"]
    for i, (method, url) in enumerate(sorted(KNOWN_URLS.items())):
        status = statuses[i % len(statuses)]
        d = dict(base, id=f"acme-{method}-ux-design-intern", title=KNOWN_TITLE, company="Acme", url=url,
                 status=status, source=f"Watchlist · Acme {method}")
        if status == "closed":
            d.update(closedAt="2026-11-30", closedReason="no longer listed")
        folder = "_archive/industrial-design" if status in ("closed", "hidden") else "industrial-design"
        write_json(root / "postings" / folder / f"{d['id']}.json", d)
    watch = json.loads((SAMPLES / "watchlist.json").read_text(encoding="utf-8"))
    entries = dict(SOURCES, search="", page="https://acme.example.com/careers")
    # The search and page entries carry careers links on job systems, so discover_ats.py reads
    # recorded boards (with their descriptions) in the G3, G4 and G6 runs below.
    careers = {"search": "https://job-boards.greenhouse.io/acme", "page": SOURCES["workday"]}
    for method, url in entries.items():
        d = dict(watch, id=f"acme-{method}", company=f"Acme {method}", method=method, sourceUrl=url,
                 careersUrl=careers.get(method, ""))
        write_json(root / "watchlist" / "industrial-design" / f"{d['id']}.json", d)
    (root / "reports").mkdir()
    (root / "logs").mkdir()


class RepoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="guardrails-"))
        make_repo(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


# --------------------------------------------------------------------------------------
# G1: the vetting rules are unchanged
# --------------------------------------------------------------------------------------

# Changing any of these needs Joey's explicit sign-off in the PR (docs/briefs/discovery-upgrade.md, G1).
# Update a hash here only in a PR he has approved for that change.
PINNED_FILE_HASHES = {
    "config/criteria.md": "0dce09a1616ff8d4ee74ee3936c08d43b7c161fd820af1843636c605eab2f1ad",
}
PINNED_ROUTINE_STEPS_4_5 = "3db8e9f8dee2ec3c91099407fa63b2844bd1b07b2cf4317f43aabb4ee7be5aa5"
PINNED_BOARD_KEYS = {
    "approval": "09bb111102970e57eee373712eafbb79616c1d4bda89e6c009961eeef23d584b",
    "scopeFlags": "75739cc3d0e50279edd845133e5ab32666a39956217b3a5da6ada790f0d10c1d",
    "jobKeywords": "290c369e2f645218fe45d2046c4d7fda686843be9c961057e2c649db60743eb6",
    "jobExcludeWords": "85074365770d02a5c56c1fe699bb9467175f9767f2440ee587b3d8f6059201d9",   # + "brand representative", signed off by Joey Dec 5, 2026
    "blockedUrlHosts": "2be6567c1ef97c48fc60e516dd8786cb7d7d5511d1dd806a15e07744a7e40293",
}
SIGN_OFF = " changed. This is a vetting rule (guardrail G1): it needs Joey's explicit sign-off in the PR."


def routine_steps_4_5(text):
    """ROUTINE.md from the "## 4. Qualify" heading up to "## 6. Tidy"."""
    return text[text.index("\n## 4. Qualify"):text.index("\n## 6. Tidy")]


class G1VettingRulesPinned(unittest.TestCase):
    def test_criteria_is_byte_for_byte_unchanged(self):
        for rel, want in PINNED_FILE_HASHES.items():
            self.assertEqual(sha((REPO / rel).read_bytes()), want, rel + SIGN_OFF)

    def test_routine_steps_4_and_5_unchanged(self):
        text = (REPO / "ROUTINE.md").read_text(encoding="utf-8")
        self.assertEqual(sha(routine_steps_4_5(text)), PINNED_ROUTINE_STEPS_4_5, "ROUTINE.md steps 4-5" + SIGN_OFF)

    def test_board_vetting_keys_unchanged(self):
        cfg = json.loads((REPO / "config" / "board.json").read_text(encoding="utf-8"))
        for key, want in PINNED_BOARD_KEYS.items():
            got = sha(json.dumps(cfg.get(key), sort_keys=True, ensure_ascii=False))
            self.assertEqual(got, want, f"config/board.json {key!r}" + SIGN_OFF)

    def test_other_board_keys_may_change(self):
        # Pins are per key, so adding a method elsewhere in board.json doesn't trip G1.
        cfg = json.loads((REPO / "config" / "board.json").read_text(encoding="utf-8"))
        cfg["watchlistMethods"].append("workable")
        for key, want in PINNED_BOARD_KEYS.items():
            self.assertEqual(sha(json.dumps(cfg.get(key), sort_keys=True, ensure_ascii=False)), want)


# --------------------------------------------------------------------------------------
# G2: one dispatcher, one title filter, one known-jobs check
# --------------------------------------------------------------------------------------

class G2OneDispatcher(RepoTest):
    def expected_new(self):
        words = fetch_jobs.keywords()
        return [t for t in TITLES if fetch_jobs.matches(t, words) and t != KNOWN_TITLE]

    def test_every_provider_is_filtered_identically(self):
        known = fetch_jobs.known_keys(self.tmp)
        want = [t for t in self.expected_new() if t != BLOCKED_TITLE]
        self.assertEqual(want, ["Industrial Design Intern", "Junior Graphic Designer"])
        with offline():
            for method in fetch_jobs.METHODS:
                with self.subTest(method=method):
                    rows, total, hidden = fetch_jobs.new_jobs(method, SOURCES[method], known)
                    titles = [r[0] for r in rows if r[0] != BLOCKED_TITLE]
                    self.assertEqual(sorted(titles), sorted(want))
                    self.assertEqual(hidden, 1, "the job already on the board is hidden")
                    self.assertEqual(total, len(TITLES))

    def test_every_provider_returns_row(self):
        with offline():
            for method in fetch_jobs.METHODS:
                with self.subTest(method=method):
                    rows, _ = fetch_jobs.run(method, SOURCES[method], show_all=True)
                    self.assertTrue(rows)
                    for r in rows:
                        self.assertIsInstance(r, fetch_jobs.Row)
                        self.assertEqual(len(r), 4)

    def test_known_check_covers_every_posting_status(self):
        known = fetch_jobs.known_keys(self.tmp)
        statuses = {json.loads(p.read_text(encoding="utf-8"))["status"] for p in (self.tmp / "postings").rglob("*.json")}
        self.assertEqual(statuses, {"open", "pending", "closed", "hidden"})
        for method, url in KNOWN_URLS.items():
            self.assertTrue(fetch_jobs.job_keys(url) & known, method)

    def test_collect_candidates_reads_every_list_through_run(self):
        calls = []
        real_run = fetch_jobs.run

        def spy(method, url, show_all=False):
            calls.append(method)
            return real_run(method, url, show_all)

        with offline(), mock.patch.object(fetch_jobs, "run", spy):
            report = collect_candidates.collect(self.tmp, TODAY, NOW, workers=1)
        self.assertEqual(sorted(calls), sorted(fetch_jobs.METHODS))
        self.assertTrue(all(e["status"] == "ok" for e in report["entries"]), report["entries"])

    def test_methods_are_declared_in_config(self):
        cfg = json.loads((REPO / "config" / "board.json").read_text(encoding="utf-8"))
        schema = json.loads((REPO / "schema" / "watchlist.schema.json").read_text(encoding="utf-8"))
        enum = schema["properties"]["method"]["enum"]
        for method in fetch_jobs.METHODS:
            self.assertIn(method, cfg["watchlistMethods"])
            self.assertIn(method, cfg["routineChecks"]["fetchedMethods"])
            self.assertIn(method, enum)

    def test_no_script_calls_a_provider_directly(self):
        names = "|".join(sorted(set(fetch_jobs.METHODS) | {f.__name__ for f in fetch_jobs.METHODS.values()}))
        direct = re.compile(rf"\bfetch_jobs\.({names})\s*\(")
        for path in sorted((REPO / "scripts").glob("*.py")):
            if path.name == "fetch_jobs.py":
                continue
            self.assertIsNone(direct.search(path.read_text(encoding="utf-8")),
                              f"{path.name} calls a job-list provider without fetch_jobs.run()")
        # Inside fetch_jobs, only run() and the provider-specific detail helpers reach METHODS.
        src = (REPO / "scripts" / "fetch_jobs.py").read_text(encoding="utf-8")
        users = [m.start() for m in re.finditer(r"METHODS\[", src)]
        self.assertEqual(len(users), 1, "only run() should index METHODS")
        self.assertGreater(users[0], src.index("\ndef run("))


# --------------------------------------------------------------------------------------
# G3 and G4: scripts never write postings or change watchlist entries
# --------------------------------------------------------------------------------------

# Scripts that are allowed to change postings or watchlist entries, and why. A new script
# must be added either here (with Joey's agreement) or to SCRIPT_RUNS below.
WRITES_BY_DESIGN = {
    "build_feed.py": "validates, archives and moves files; its watchlist effect is tested in G4 below",
    "close_expired.py": "closes postings whose deadline has passed (the daily Action)",
    "approvals.py": "applies Joey's ticks from the approval issue",
    "skill_approvals.py": "applies approved skill names to postings",
    "derive_fields.py": "fills derived fields with --write, run by hand",
    "feed_markdown.py": "a library with no command of its own",
    "watchlist_approvals.py": "applies Joey's ticks from the \"Watchlist changes to review\" issue: the one "
                              "script that may change a watchlist entry's method and sourceUrl, or add a new "
                              "employer's entry, and only for a ticked proposal (G4)",
}


def run_main(main, *args):
    with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
        main(list(args))
    return out.getvalue()


def run_list_index(root):
    out = []
    with mock.patch.object(list_index, "ROOT", root):
        for which in ("all", "searches", "recheck", "skills", "industries", "employers"):
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                list_index.main(["list_index.py", which])
            out.append(buf.getvalue())
    return "".join(out)


def run_fetch_jobs(root):
    out = []
    with mock.patch.object(fetch_jobs, "ROOT", root):
        for method, url in SOURCES.items():
            for extra in ([], ["--all"], ["--known"]):
                out.append(run_main(fetch_jobs.main, "--method", method, "--url", url, *extra))
    return "".join(out)


def run_refresh_registry(root):
    """A tiny career-ops checkout, so the snapshot script runs offline."""
    src = root / "_career-ops"
    boards = src / "employers" / "boards" / "greenhouse"
    boards.mkdir(parents=True, exist_ok=True)
    (boards / "a.ndjson").write_text(json.dumps({"ats": "greenhouse", "region": "us", "board": "acme",
                                                 "careers_url": "https://job-boards.greenhouse.io/acme",
                                                 "name": "Acme search"}) + "\n", encoding="utf-8")
    (src / "employers" / "LICENSE").write_text("CC BY 4.0\n", encoding="utf-8")
    out = run_main(refresh_registry.main, "--source", str(src), "--commit", "0" * 40, "--committed", "2026-12-05",
                   "--root", str(root))
    shutil.rmtree(src)
    return out


SWEEP_BOARD = "https://boards-api.greenhouse.io/v1/boards/acme-two/jobs"


def run_registry_sweep(root):
    """A three-row registry: a board not on the watchlist (served from the recorded Greenhouse
    fixture, descriptions and all), one that is, and one on a job system this repo can't read."""
    reg = root / "data" / "registry"
    reg.mkdir(parents=True, exist_ok=True)
    rows = [{"ats": "greenhouse", "board": "acme-two", "careers_url": "https://job-boards.greenhouse.io/acme-two",
             "name": "Acme Two"},
            {"ats": "greenhouse", "board": "acme", "careers_url": "https://job-boards.greenhouse.io/acme",
             "name": "Acme greenhouse"},
            {"ats": "join", "board": "acme", "careers_url": "https://join.com/companies/acme", "name": "Acme Join"}]
    (reg / "boards.ndjson.gz").write_bytes(gzip.compress("".join(json.dumps(r) + "\n" for r in rows).encode()))
    write_json(reg / "SOURCE.json", {"source": "fixture", "commit": "0" * 40, "rows": len(rows)})
    gh = "https://boards-api.greenhouse.io/v1/boards/acme/jobs"
    with mock.patch.dict(FEEDS, {SWEEP_BOARD: FEEDS[gh]}):
        return run_main(registry_sweep.main, "--root", str(root), "--fresh", "--workers", "2", "--lane-gap", "0")


SCRIPT_RUNS = {
    "fetch_jobs.py": run_fetch_jobs,
    "collect_candidates.py": lambda r: run_main(collect_candidates.main, "--root", str(r)),
    "check_links.py": lambda r: run_main(check_links.main, "--root", str(r)),
    "employers_report.py": lambda r: run_main(employers_report.main, "--root", str(r), "--today", TODAY.isoformat()),
    "skills_report.py": lambda r: run_main(skills_report.main, "--root", str(r), "--today", TODAY.isoformat()),
    "weekly_digest.py": lambda r: run_main(weekly_digest.main, "--root", str(r), "--today", TODAY.isoformat()),
    "trends_reports.py": lambda r: run_main(trends_reports.main, "--root", str(r), "--today", TODAY.isoformat()),
    "build_site.py": lambda r: run_main(build_site.main, "--root", str(r), "--out", str(r / "_site"),
                                        "--today", TODAY.isoformat()),
    "list_index.py": run_list_index,
    "refresh_registry.py": run_refresh_registry,
    "discover_ats.py": lambda r: run_main(discover_ats.main, "--root", str(r), "--workers", "1"),
    "registry_sweep.py": run_registry_sweep,
    "discover_new_employers.py": lambda r: run_main(discover_new_employers.main, "--root", str(r),
                                                    "--today", TODAY.isoformat(), "--min-postings", "1"),
    # A library with no command: it writes new-employer proposals to reports/ only.
    "new_entries.py": lambda r: new_entries.scope_words(r) and "",
    # A library with no command: hashing a description returns a string and writes nothing.
    "fingerprint.py": lambda r: fingerprint.fingerprint(SENTINEL + " design intern " * 40) and "",
}


def watch_fields(root):
    out = {}
    for p in (root / "watchlist").rglob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        out[d["id"]] = (d.get("method"), d.get("sourceUrl"), d.get("status"))
    return out


class G3G4ScriptsLeavePostingsAndWatchlistAlone(RepoTest):
    def test_every_script_is_classified(self):
        scripts = {p.name for p in (REPO / "scripts").glob("*.py")}
        unclassified = scripts - set(SCRIPT_RUNS) - set(WRITES_BY_DESIGN)
        self.assertFalse(unclassified, "add each new script to SCRIPT_RUNS (G3/G4) or, with sign-off, to "
                                       f"WRITES_BY_DESIGN: {sorted(unclassified)}")

    def test_scripts_leave_postings_and_watchlist_unchanged(self):
        before_posts, before_watch = snapshot(self.tmp / "postings"), snapshot(self.tmp / "watchlist")
        with offline():
            for name, run in SCRIPT_RUNS.items():
                with self.subTest(script=name):
                    run(self.tmp)
                    self.assertEqual(snapshot(self.tmp / "postings"), before_posts, f"G3: {name} changed postings/")
                    self.assertEqual(snapshot(self.tmp / "watchlist"), before_watch, f"G4: {name} changed watchlist/")
        self.assertTrue((self.tmp / "reports" / "candidates.json").exists(), "collect_candidates really ran")
        proposals = json.loads((self.tmp / "reports" / "watchlist-proposals.json").read_text(encoding="utf-8"))
        self.assertEqual(proposals["counts"]["entries"], 2, "discover_ats really ran on the search and page entries")
        read = [c for f in proposals["followUp"] for c in f["candidates"]] + proposals["proposals"]
        self.assertTrue(any(c.get("jobCount") for c in read), "discover_ats read a recorded board")

    def test_discovery_writes_only_to_reports(self):
        before = {k: v for k, v in snapshot(self.tmp).items() if not k.startswith("reports/")}
        with offline():
            run_main(discover_ats.main, "--root", str(self.tmp), "--workers", "1")
        after = {k: v for k, v in snapshot(self.tmp).items() if not k.startswith("reports/")}
        self.assertEqual(after, before, "G4: discover_ats.py wrote outside reports/")
        self.assertEqual(sorted(p.name for p in (self.tmp / "reports").iterdir()),
                         ["watchlist-proposals.json", "watchlist-proposals.md"])

    def test_new_employer_scripts_write_only_to_reports(self):
        # WP4 and WP5: proposals only. A new entry reaches watchlist/ only through a ticked
        # approval (tests/test_watchlist_approvals.py, NewEmployers).
        before = {k: v for k, v in snapshot(self.tmp).items() if not k.startswith(("reports/", "data/"))}
        with offline():
            out = run_registry_sweep(self.tmp)
            run_main(discover_new_employers.main, "--root", str(self.tmp), "--today", TODAY.isoformat(),
                     "--min-postings", "1")
        after = {k: v for k, v in snapshot(self.tmp).items() if not k.startswith(("reports/", "data/"))}
        self.assertEqual(after, before, "G4: a new-employer script wrote outside reports/")
        written = {k for k in snapshot(self.tmp) if k.startswith("data/")}
        self.assertEqual(written - {"data/registry/boards.ndjson.gz", "data/registry/SOURCE.json"},
                         {"data/cache/registry-sweep-state.jsonl"})
        report = json.loads((self.tmp / "reports" / "registry-sweep.json").read_text(encoding="utf-8"))
        self.assertEqual(report["counts"]["read"], 1, out)
        self.assertEqual((report["counts"]["unreadable"], report["counts"]["excluded"]), (1, 1))
        queued = json.loads((self.tmp / "reports" / "new-employer-proposals.json").read_text(encoding="utf-8"))
        self.assertIn("Acme Two", [p["company"] for p in queued["proposals"]])

    def test_sweep_titles_go_through_the_dispatcher(self):
        # G2: the sweep reads every board through fetch_jobs.run() and keeps what matches() keeps.
        calls = []
        real_run = fetch_jobs.run

        def spy(method, url, show_all=False):
            calls.append((method, show_all))
            return real_run(method, url, show_all)

        with offline(), mock.patch.object(fetch_jobs, "run", spy):
            run_registry_sweep(self.tmp)
        self.assertEqual(calls, [("greenhouse", False)])
        line = [json.loads(x) for x in (self.tmp / "data/cache/registry-sweep-state.jsonl").read_text().splitlines()
                if '"board"' in x][0]
        words = fetch_jobs.keywords()
        self.assertEqual([t for t, _ in line["titles"]],
                         [t for t in TITLES if fetch_jobs.matches(t, words) and t != BLOCKED_TITLE])

    def test_watchlist_approvals_workflow_checks_the_approver(self):
        # G4: only approval.approvers (or admins) may change entries through the issue.
        text = (REPO / ".github" / "workflows" / "watchlist-approvals.yml").read_text(encoding="utf-8")
        apply_step = text[text.index("- name: Apply ticked boxes"):text.index("- name: Commit and push")]
        self.assertIn("steps.who.outputs.ok == 'true'", apply_step)
        self.assertIn("cfg.approvers", text)
        self.assertNotIn("schedule:", text, "batches open only when someone runs it or applies ticks")

    def test_build_keeps_watchlist_method_source_and_status(self):
        before = watch_fields(self.tmp)
        for kind in ("edit", "collection"):
            build_feed.Build(self.tmp, kind, today=TODAY, now=NOW).run()
            self.assertEqual(watch_fields(self.tmp), before, kind)


# --------------------------------------------------------------------------------------
# G5: never a LinkedIn (blockedUrlHosts) link
# --------------------------------------------------------------------------------------

class G5NoBlockedLinks(RepoTest):
    def test_blocked_hosts_come_from_config(self):
        self.assertIn("linkedin.com", fetch_jobs.blocked_hosts())
        for url in ("https://www.linkedin.com/jobs/view/1", "https://uk.linkedin.com/jobs/view/1",
                    "https://LinkedIn.com/jobs/view/1"):
            self.assertTrue(fetch_jobs.blocked(url), url)
        for url in ("https://notlinkedin.com/jobs/1", "https://example.com/linkedin.com", ""):
            self.assertFalse(fetch_jobs.blocked(url), url)

    def test_dispatcher_drops_blocked_links_for_every_method(self):
        def provider(url):
            yield fetch_jobs.row("UX Design Intern", "", "", "https://www.linkedin.com/jobs/view/42")
            yield fetch_jobs.row("Graphic Design Intern", "", "", "https://uk.linkedin.com/jobs/view/43")
            yield fetch_jobs.row("Brand Designer", "", "", "https://example.com/jobs/44")

        with mock.patch.dict(fetch_jobs.METHODS, {"fake": provider}):
            for show_all in (False, True):
                rows, _ = fetch_jobs.run("fake", "https://example.com", show_all)
                self.assertEqual([r[3] for r in rows], ["https://example.com/jobs/44"])

    def test_linkedin_rows_never_reach_the_candidates(self):
        with offline():
            for method in LINK_FROM_DATA:
                rows, _ = fetch_jobs.run(method, SOURCES[method], show_all=True)
                self.assertNotIn(BLOCKED_TITLE, [r[0] for r in rows], method)
            run_main(collect_candidates.main, "--root", str(self.tmp))
        text = (self.tmp / "reports" / "candidates.json").read_text(encoding="utf-8")
        self.assertNotIn("linkedin.com", text.lower())
        self.assertNotIn("linkedin.com", (self.tmp / "reports" / "candidates.md").read_text(encoding="utf-8").lower())

    def test_justidjobs_shows_its_own_job_page_for_a_linkedin_apply_link(self):
        with offline():
            rows, _ = fetch_jobs.run("justidjobs", SOURCES["justidjobs"])
        pkg = [r for r in rows if r[0] == BLOCKED_TITLE]
        self.assertEqual(len(pkg), 1)
        self.assertEqual(pkg[0][3], "https://justidjobs.com/jobs/00000003-aaaa-bbbb-cccc-dddddddddddd")
        self.assertEqual(pkg[0].alias, "https://www.linkedin.com/jobs/view/4000000001")
        # Employer links that aren't blocked are kept as the board gives them.
        self.assertIn("https://careers.example.org/jobs/500", [r[3] for r in rows])

    def test_swapped_link_keeps_its_first_listed_date(self):
        old = {"date": "2026-11-20", "entries": [{"id": "acme-justidjobs", "jobs": [
            {"title": BLOCKED_TITLE, "url": "https://www.linkedin.com/jobs/view/4000000001", "firstListed": "2026-11-20"}]}]}
        write_json(self.tmp / "reports" / "candidates.json", old)
        with offline():
            report = collect_candidates.collect(self.tmp, TODAY, NOW, workers=1)
        jobs = {j["title"]: j for e in report["entries"] if e["id"] == "acme-justidjobs" for j in e["jobs"]}
        self.assertEqual(jobs[BLOCKED_TITLE]["firstListed"], "2026-11-20")
        self.assertNotIn("_alias", jobs[BLOCKED_TITLE])


# --------------------------------------------------------------------------------------
# G6: no description text on disk
# --------------------------------------------------------------------------------------

class G6NoDescriptionsOnDisk(RepoTest):
    def test_fixtures_really_send_descriptions(self):
        with offline():
            rows, _ = fetch_jobs.run("greenhouse", SOURCES["greenhouse"])
        self.assertIn(SENTINEL, rows[0].text)

    def test_no_script_writes_or_prints_description_text(self):
        # The fixture descriptions are short; fingerprint them anyway so the hash path is exercised.
        with offline(), mock.patch.object(fingerprint, "MIN_TEXT", 10):
            printed = "".join(run(self.tmp) for run in SCRIPT_RUNS.values())
        self.assertNotIn(SENTINEL, printed)
        for p in self.tmp.rglob("*"):
            if p.is_file():
                self.assertNotIn(SENTINEL, p.read_text(encoding="utf-8", errors="replace"), str(p))
        report = json.loads((self.tmp / "reports" / "candidates.json").read_text(encoding="utf-8"))
        tagged = [j for e in report["entries"] for j in e["jobs"] if j.get("suggestedSkills") is not None]
        self.assertTrue(tagged, "descriptions were read for skill suggestions")
        # WP7 fingerprints: a 64-bit hash per description, and nothing else from it.
        prints = [j["fingerprint"] for e in report["entries"] for j in e["jobs"] if "fingerprint" in j]
        prints += [h["fingerprint"] for h in report.get("fingerprints", [])]
        self.assertTrue(prints, "descriptions were fingerprinted")
        for fp in prints:
            self.assertRegex(fp, r"^[0-9a-f]{16}$")
        for h in report["fingerprints"]:
            self.assertEqual(sorted(h), ["company", "date", "entry", "fingerprint", "url"])


# --------------------------------------------------------------------------------------
# G7: every new candidate is accounted for
# --------------------------------------------------------------------------------------

G7_CHECK = "Every candidate first listed since the last run is added or skipped with a reason"


class G7CandidatesAccountedFor(RepoTest):
    A = "https://job-boards.greenhouse.io/acme/jobs/2001"
    C = "https://justidjobs.com/jobs/00000009-aaaa-bbbb-cccc-dddddddddddd"
    OLD = "https://job-boards.greenhouse.io/acme/jobs/1990"
    WD = "https://acme.wd5.myworkdayjobs.com/Careers/job/Chicago/Graphic-Design-Intern_JR-777777"

    def setUp(self):
        super().setUp()
        (self.tmp / "logs/2026/12").mkdir(parents=True)
        (self.tmp / "logs/2026/12/2026-12-03_0755-CT_collection.md").write_text("# last run\n", encoding="utf-8")
        write_json(self.tmp / "reports" / "candidates.json", {"date": "2026-12-05", "entries": [
            {"id": "acme-greenhouse", "jobs": [
                {"title": "Industrial Design Intern", "url": self.A, "firstListed": "2026-12-04"},
                {"title": "Junior Graphic Designer", "url": self.OLD, "firstListed": "2026-12-01"}]},
            {"id": "acme-justidjobs", "jobs": [
                {"title": "Packaging Designer", "url": self.C, "firstListed": "2026-12-03"}]},
            {"id": "acme-workday", "jobs": [
                {"title": "Graphic Design Intern", "url": self.WD, "firstListed": "2026-12-05"}]}]})

    def check(self, pending):
        write_json(self.tmp / "run" / "pending.json", pending)
        b = build_feed.Build(self.tmp, "collection", today=TODAY, now=NOW)
        b.run()
        rows = {name: (ok, detail) for name, ok, detail in b.checks}
        self.assertIn(G7_CHECK, rows)
        return rows[G7_CHECK]

    def add_posting(self, pid, url):
        base = json.loads((SAMPLES / "posting.json").read_text(encoding="utf-8"))
        write_json(self.tmp / "postings" / "graphic-design" / f"{pid}.json",
                   dict(base, id=pid, url=url, status="pending", programs=["GD"]))

    def test_nothing_reported_fails_and_names_each_job(self):
        ok, detail = self.check({"skipped": []})
        self.assertFalse(ok)
        self.assertIn("0 of 3", detail)
        for url in (self.A, self.C, self.WD):
            self.assertIn(url, detail)
        self.assertNotIn(self.OLD, detail, "jobs listed before the last run were reviewed then")

    def test_added_skipped_and_mapped_candidates_pass(self):
        self.add_posting("acme-packaging-designer", "https://careers.example.org/jobs/503")
        # Same requisition number on the employer's own site counts as added.
        self.add_posting("acme-graphic-design-intern", "https://careers.acme.example/jobs/jr-777777/graphic-design-intern")
        ok, detail = self.check({
            "skipped": [{"company": "Acme", "title": "Industrial Design Intern", "url": self.A, "reason": "senior role"}],
            "fromCandidates": {self.C: "acme-packaging-designer"}})
        self.assertTrue(ok, detail)
        self.assertIn("3 of 3", detail)

    def test_skipped_without_a_reason_does_not_count(self):
        ok, detail = self.check({"skipped": [{"url": self.A, "reason": " "}, {"url": self.C, "reason": "x"},
                                             {"url": self.WD, "reason": "x"}]})
        self.assertFalse(ok)
        self.assertIn(self.A, detail)

    def test_mapping_to_a_missing_posting_does_not_count(self):
        ok, detail = self.check({"skipped": [{"url": self.A, "reason": "x"}, {"url": self.WD, "reason": "x"}],
                                 "fromCandidates": {self.C: "no-such-posting"}})
        self.assertFalse(ok)
        self.assertIn(self.C, detail)

    def test_no_candidates_report_passes(self):
        (self.tmp / "reports" / "candidates.json").unlink()
        self.assertEqual(self.check({}), (True, "no reports/candidates.json"))

    def test_rebuild_the_same_day_keeps_the_window(self):
        (self.tmp / "logs/2026/12/2026-12-05_0700-CT_collection.md").write_text("# earlier today\n", encoding="utf-8")
        ok, detail = self.check({"skipped": []})
        self.assertIn("since 2026-12-03", detail)

    def test_reopened_candidate_needs_its_posting_reopened(self):
        # WP7: a reopened job matches its closed posting by design; that match alone is not "added".
        closed = "acme-greenhouse-ux-design-intern"
        path = next((self.tmp / "postings").rglob(f"{closed}.json"))
        d = json.loads(path.read_text(encoding="utf-8"))
        url = d["url"]
        if d["status"] != "closed":
            d.update(status="closed", closedAt="2026-10-01", closedReason="no longer listed")
            path.write_text(json.dumps(d, indent=2), encoding="utf-8")
        report = json.loads((self.tmp / "reports" / "candidates.json").read_text(encoding="utf-8"))
        report["entries"][0]["jobs"].append({"title": KNOWN_TITLE, "url": url, "firstListed": "2026-12-05",
                                             "reopened": closed})
        write_json(self.tmp / "reports" / "candidates.json", report)
        skipped = [{"url": u, "reason": "x"} for u in (self.A, self.C, self.WD)]
        ok, detail = self.check({"skipped": skipped})
        self.assertFalse(ok)
        self.assertIn(f"reopened {closed} still closed", detail)
        ok, detail = self.check({"skipped": skipped + [{"url": url, "reason": "now a senior role"}]})
        self.assertTrue(ok, detail)

    def test_check_shows_in_the_log(self):
        self.check({"skipped": []})
        logs = sorted((self.tmp / "logs").rglob("*_collection.md"))
        text = logs[-1].read_text(encoding="utf-8")
        self.assertIn(G7_CHECK, text)


if __name__ == "__main__":
    unittest.main()
