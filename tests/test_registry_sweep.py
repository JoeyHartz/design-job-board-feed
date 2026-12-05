"""Tests for scripts/registry_sweep.py (WP4) and scripts/new_entries.py. Offline: boards are
read by a fake reader, or by fetch_jobs with its HTTP stubbed."""

import datetime as dt
import gzip
import json
import os
import shutil
import signal
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import new_entries  # noqa: E402
import registry_sweep as rs  # noqa: E402

NOW = dt.datetime(2026, 12, 5, 9, 0)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def registry_rows():
    rows = []
    for i in range(6):
        rows.append({"ats": "greenhouse", "board": f"gh{i}", "careers_url": f"https://job-boards.greenhouse.io/gh{i}",
                     "name": f"Green {i}"})
        rows.append({"ats": "lever", "board": f"lv{i}", "careers_url": f"https://jobs.lever.co/lv{i}",
                     "name": f"Lever Co {i}"})
        rows.append({"ats": "recruitee", "board": f"rc{i}", "careers_url": f"https://rc{i}.recruitee.com",
                     "name": f"Recruit {i}"})
    rows.append({"ats": "join", "board": "j1", "careers_url": "https://join.com/companies/j1", "name": "Join Co"})
    rows.append({"ats": "lever", "board": "lv0", "careers_url": "https://jobs.lever.co/lv0", "name": "Lever Co 0"})
    return rows


def make_root(rows=None):
    root = Path(tempfile.mkdtemp(prefix="sweep-"))
    shutil.copytree(REPO / "config", root / "config")
    (root / "watchlist").mkdir()
    (root / "reports").mkdir()
    reg = root / "data" / "registry"
    reg.mkdir(parents=True)
    rows = registry_rows() if rows is None else rows
    (reg / "boards.ndjson.gz").write_bytes(gzip.compress("".join(json.dumps(r) + "\n" for r in rows).encode()))
    write_json(reg / "SOURCE.json", {"source": "test", "commit": "0" * 40, "committed": "2026-12-05", "rows": len(rows)})
    return root


TITLES = {
    "Green 0": [("Industrial Design Intern", "Chicago, IL"), ("Accountant", "")],
    "Green 1": [("Junior Graphic Designer", "Austin, TX")],
    "Green 2": [("Senior Product Designer", "Remote")],
    "Lever Co 1": [("UX Design Intern", "Columbus, OH"), ("Graphic Design Co-op", "Columbus, OH")],
    "Recruit 3": [("Footwear Design Intern", "Portland, OR")],
}


def fake_reader(log=None, delay=0.0):
    """A reader that answers from TITLES (titles already filtered, as fetch_jobs.run() would)."""
    words = new_entries.scope_words(REPO)

    def read(b, _words):
        if log is not None:
            log.append(b["key"])
        if delay:
            time.sleep(delay)
        jobs = [(t, loc) for t, loc in TITLES.get(b["name"], []) if "design" in t.lower()]
        out = {"type": "board", "key": b["key"], "method": b["method"], "sourceUrl": b["sourceUrl"], "name": b["name"],
               "website": "", "careersUrl": b["careersUrl"], "status": "ok", "total": len(TITLES.get(b["name"], [])) + 3,
               "design": len(jobs), "titles": [list(j) for j in jobs]}
        if jobs:
            sig = new_entries.signals(jobs, words)
            out.update({k: sig[k] for k in ("levelJobs", "programHits", "programs", "region")})
        return out
    return read


def quiet(*_):
    pass


class Plan(unittest.TestCase):
    def setUp(self):
        self.root = make_root()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_counts_and_round_robin_order(self):
        rows, _ = rs.load_registry(self.root)
        order, counts = rs.plan(rows, self.root)
        self.assertEqual(counts["unreadable"], 1, "join.com isn't read here: counted, not fetched")
        self.assertEqual(counts["duplicate"], 1)
        self.assertEqual(len(order), 18)
        self.assertEqual([b["method"] for b in order[:3]], ["greenhouse", "lever", "recruitee"])

    def test_watchlist_proposed_and_rejected_boards_are_left_out(self):
        write_json(self.root / "watchlist" / "graphic-design" / "green-zero.json",
                   {"id": "green-zero", "company": "Something Else", "method": "greenhouse", "status": "active",
                    "sourceUrl": "https://boards-api.greenhouse.io/v1/boards/gh0/jobs"})
        write_json(self.root / "watchlist" / "_inactive" / "ui-ux" / "lever-1.json",
                   {"id": "lever-1", "company": "Lever Co 1", "method": "search", "status": "inactive"})
        write_json(self.root / "config" / "watchlist-rejected.json",
                   [{"id": "recruit-2", "board": "recruitee:rc2.recruitee.com"}])
        write_json(self.root / "reports" / "watchlist-proposals.json",
                   {"proposals": [{"id": "x", "board": "lever:api.lever.co/v0/postings/lv3"}]})
        rows, _ = rs.load_registry(self.root)
        order, counts = rs.plan(rows, self.root)
        names = {b["name"] for b in order}
        for gone in ("Green 0", "Lever Co 1", "Recruit 2", "Lever Co 3"):
            self.assertNotIn(gone, names)
        self.assertEqual(counts["excluded"], 4)


class Pacing(unittest.TestCase):
    def test_gap_between_request_starts_per_lane(self):
        t = [100.0]
        waits = []
        p = rs.Pacer(0.25, clock=lambda: t[0], sleep=waits.append)
        for _ in range(3):
            p("https://boards-api.greenhouse.io/v1/boards/a/jobs")
        p("https://api.lever.co/v0/postings/a")
        self.assertEqual(waits, [0.25, 0.5])
        self.assertEqual(p.requests, {"greenhouse.io": 3, "lever.co": 1})

    def test_lanes(self):
        self.assertEqual(rs.lane_of("https://acme.wd5.myworkdayjobs.com/Careers"), "myworkdayjobs.com")
        self.assertEqual(rs.lane_of("https://boards-api.eu.greenhouse.io/v1/boards/a/jobs"), "greenhouse.io")
        self.assertEqual(rs.lane_of("https://jobs.acme.com", "successfactors"), "jobs.acme.com")

    def test_lane_slots_are_never_exceeded(self):
        boards = [{"key": f"k{i}", "method": "greenhouse", "sourceUrl": f"https://boards-api.greenhouse.io/v1/boards/b{i}/jobs",
                   "name": f"B{i}", "careersUrl": ""} for i in range(12)]
        boards += [{"key": f"l{i}", "method": "lever", "sourceUrl": f"https://api.lever.co/v0/postings/l{i}",
                    "name": f"L{i}", "careersUrl": ""} for i in range(4)]
        busy, peak, lock = {}, {}, threading.Lock()

        def reader(b, _):
            lane = rs.lane_of(b["sourceUrl"], b["method"])
            with lock:
                busy[lane] = busy.get(lane, 0) + 1
                peak[lane] = max(peak.get(lane, 0), busy[lane])
            time.sleep(0.02)
            with lock:
                busy[lane] -= 1
            return {"type": "board", "key": b["key"], "status": "ok"}

        class W:
            lines = []

            def add(self, d):
                self.lines.append(d)
        w = W()
        rs.Sweep(boards, {}, w, workers=10, slots=2, reader=reader).run()
        self.assertEqual(sorted(d["key"] for d in w.lines), sorted(b["key"] for b in boards))
        self.assertEqual(peak["greenhouse.io"], 2)
        self.assertLessEqual(peak["lever.co"], 2)


class Resume(unittest.TestCase):
    def setUp(self):
        self.root = make_root()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def run_sweep(self, reader, **kw):
        kw.setdefault("workers", 3)
        return rs.sweep(self.root, lambda: NOW, reader=reader, log=quiet, gap=0, **kw)

    def test_interrupt_then_resume_reads_every_board_once(self):
        reads = []
        base = fake_reader(reads, delay=0.01)

        def interrupting(b, w):
            if len(reads) == 5:
                os.kill(os.getpid(), signal.SIGINT)
            return base(b, w)

        code, _ = self.run_sweep(interrupting, dry_run=True)
        self.assertEqual(code, 130)
        first = len(reads)
        self.assertLess(first, 18, "the interrupt stopped the sweep early")
        state = (self.root / rs.STATE).read_text(encoding="utf-8")
        self.assertIn('"outcome": "interrupted"', state)
        code, report = self.run_sweep(fake_reader(reads), dry_run=True, resume=True)
        self.assertEqual(code, 0)
        self.assertEqual(len(reads), 18, "every board read once across both runs")
        self.assertEqual(len(set(reads)), 18)
        self.assertEqual(report["counts"]["read"], 18)
        self.assertEqual([s["outcome"] for s in report["sessions"]], ["interrupted", "finished"])

    def test_an_interrupted_run_queues_no_proposals(self):
        reads = []
        base = fake_reader(reads)

        def interrupting(b, w):
            if len(reads) == 2:
                os.kill(os.getpid(), signal.SIGTERM)
            return base(b, w)

        code, _ = self.run_sweep(interrupting)
        self.assertEqual(code, 130)
        self.assertFalse((self.root / new_entries.PROPOSALS).exists())

    def test_existing_progress_needs_resume_or_fresh(self):
        self.run_sweep(fake_reader(), dry_run=True)
        code, _ = self.run_sweep(fake_reader(), dry_run=True)
        self.assertEqual(code, 2)
        code, _ = self.run_sweep(fake_reader(), dry_run=True, fresh=True)
        self.assertEqual(code, 0)

    def test_resume_refuses_other_settings(self):
        self.run_sweep(fake_reader(), dry_run=True, limit=5)
        code, _ = self.run_sweep(fake_reader(), dry_run=True, resume=True, limit=6)
        self.assertEqual(code, 2)

    def test_a_torn_last_line_is_ignored(self):
        self.run_sweep(fake_reader(), dry_run=True, limit=4)
        with (self.root / rs.STATE).open("a", encoding="utf-8") as f:
            f.write('{"type": "board", "key": "greenhouse:boards-api.gree')
        reads = []
        code, report = self.run_sweep(fake_reader(reads), dry_run=True, resume=True, limit=4)
        self.assertEqual((code, reads), (0, []))
        self.assertEqual(report["counts"]["read"], 4)

    def test_sustained_429_stops_only_that_lane_and_retry_failed_reads_it_again(self):
        base = fake_reader()

        def throttled(b, w):
            if b["method"] == "greenhouse":
                return {"type": "board", "key": b["key"], "method": b["method"], "sourceUrl": b["sourceUrl"],
                        "name": b["name"], "status": "error", "error": "HTTPError: 429", "retry": True,
                        "rateLimited": True}
            return base(b, w)

        with unittest.mock.patch.object(rs, "SUSTAINED_429", 3):
            code, report = rs.sweep(self.root, lambda: NOW, reader=throttled, log=quiet, gap=0, workers=1, slots=1,
                                    dry_run=True)
        self.assertEqual(code, 0)
        self.assertEqual(report["counts"]["read"], 15, "3 greenhouse boards answered 429, then the lane stopped")
        self.assertEqual(report["counts"]["remaining"], 3)
        self.assertIn("greenhouse.io", report["sessions"][0]["outcome"])
        reads = []
        code, report = self.run_sweep(fake_reader(reads), dry_run=True, resume=True, retry_failed=True)
        self.assertEqual(len(reads), 6, "the 3 throttled and the 3 never read")
        self.assertEqual(report["counts"]["errors"], 0)


class Ranking(unittest.TestCase):
    def setUp(self):
        self.root = make_root()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_ranked_by_level_then_program_then_region(self):
        code, report = rs.sweep(self.root, lambda: NOW, reader=fake_reader(), log=quiet, gap=0, workers=2)
        self.assertEqual(code, 0)
        ranked = [p["company"] for p in report["proposals"]]
        # Lever Co 1: two entry-level titles. Green 0 (Chicago) beats Recruit 3 and Green 1 on region.
        self.assertEqual(ranked, ["Lever Co 1", "Green 0", "Green 1", "Recruit 3"])
        top = report["proposals"][0]
        self.assertEqual(top["programs"], ["GD", "UX"])
        self.assertEqual(top["region"], 1)
        self.assertEqual(top["kind"], "new")
        self.assertEqual([u["company"] for u in report["unranked"]], ["Green 2"])
        self.assertEqual(report["unranked"][0]["why"], "no entry-level title")
        queued = json.loads((self.root / new_entries.PROPOSALS).read_text(encoding="utf-8"))
        self.assertEqual([p["company"] for p in queued["proposals"]], ranked)
        self.assertFalse(list((self.root / "watchlist").rglob("*.json")), "nothing is added to the watchlist (G4)")

    def test_dry_run_queues_nothing(self):
        code, report = rs.sweep(self.root, lambda: NOW, reader=fake_reader(), log=quiet, gap=0, dry_run=True)
        self.assertEqual(len(report["proposals"]), 4)
        self.assertFalse((self.root / new_entries.PROPOSALS).exists())
        self.assertIn("(dry run)", (self.root / rs.REPORT_MD).read_text(encoding="utf-8"))

    def test_a_board_added_to_the_watchlist_since_is_not_proposed(self):
        rs.sweep(self.root, lambda: NOW, reader=fake_reader(), log=quiet, gap=0, dry_run=True)
        write_json(self.root / "watchlist" / "ui-ux" / "lever-co-1.json",
                   {"id": "lever-co-1", "company": "Lever Co 1", "method": "search", "status": "active"})
        _, report = rs.sweep(self.root, lambda: NOW, reader=fake_reader(), log=quiet, gap=0, dry_run=True, resume=True)
        self.assertNotIn("Lever Co 1", [p["company"] for p in report["proposals"]])

    def test_no_registry_is_not_an_error(self):
        shutil.rmtree(self.root / "data")
        self.assertEqual(rs.sweep(self.root, lambda: NOW, log=quiet), (0, None))


class NewEntries(unittest.TestCase):
    def test_programs_and_level(self):
        w = new_entries.scope_words(REPO)
        self.assertEqual(new_entries.title_programs("Industrial Design Intern", w), ["ID"])
        self.assertEqual(new_entries.title_programs("Junior Visual Designer", w), ["GD"])
        self.assertEqual(new_entries.title_programs("Product Designer, New Grad", w), ["UX"])
        self.assertEqual(new_entries.title_programs("CMF Design Co-op", w), ["ID"])
        self.assertTrue(new_entries.is_level("Graphic Design Co-op"))
        self.assertTrue(new_entries.is_level("Associate Brand Designer"))
        self.assertFalse(new_entries.is_level("Senior Associate Brand Designer"))
        self.assertFalse(new_entries.is_level("Internal Communications Designer"))

    def test_regions(self):
        self.assertEqual(new_entries.region_rank("Chicago, IL"), 2)
        self.assertEqual(new_entries.region_rank("Grand Rapids, MI"), 1)
        self.assertEqual(new_entries.region_rank("Indianapolis, Indiana"), 1)
        self.assertEqual(new_entries.region_rank("Inverness, United Kingdom"), 0)

    def test_segment(self):
        ind = new_entries.load_industries(REPO)
        self.assertEqual(new_entries.suggest_segment("Acme Footwear", ["Designer"], ["ID"], ind),
                         "Fashion, footwear and accessories")
        self.assertEqual(new_entries.suggest_segment("Figma", ["Product Designer"], ["UX"], ind), "Software and digital")
        self.assertEqual(new_entries.suggest_segment("Garrett Motion", ["Graphics Design Intern"], ["GD"], ind), "")

    def test_write_keeps_the_other_sources_proposals(self):
        root = Path(tempfile.mkdtemp(prefix="new-entries-"))
        try:
            a = {"id": "acme", "company": "Acme", "via": "registry sweep", "method": "lever", "sourceUrl": "u",
                 "board": "b1"}
            b = {"id": "acme", "company": "Acme", "via": "employers report", "method": "search", "board": "search:acme"}
            new_entries.write(root, "registry sweep", [a], {}, "t1")
            data = new_entries.write(root, "employers report", [b], {}, "t2")
            self.assertEqual([(p["via"], p["id"]) for p in data["proposals"]],
                             [("registry sweep", "acme"), ("employers report", "acme-2")])
            data = new_entries.write(root, "registry sweep", [], {}, "t3")
            self.assertEqual([p["via"] for p in data["proposals"]], ["employers report"])
        finally:
            shutil.rmtree(root, ignore_errors=True)



if __name__ == "__main__":
    unittest.main()
