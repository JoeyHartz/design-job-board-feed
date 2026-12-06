"""Tests for scripts/discover_new_employers.py (WP5). Offline: the WP2 probe is stubbed."""

import datetime as dt
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
# Live approval state in config/ (rejected and deferred proposals) changes as Joey ticks the
# watchlist issue; tests start from none, so a real rejection never changes a result.
LIVE_STATE = shutil.ignore_patterns("watchlist-rejected.json", "watchlist-deferred.json")
sys.path.insert(0, str(REPO / "scripts"))

import discover_ats  # noqa: E402
import discover_new_employers as dne  # noqa: E402
import new_entries  # noqa: E402

TODAY = dt.date(2026, 12, 7)
NOW = dt.datetime(2026, 12, 7, 8, 0)


def rows():
    def r(name, total, on=False, companies=None):
        return {"employer": name, "total": total, "open": total, "onWatchlist": on, "programs": ["ID"],
                "industries": ["Fashion, footwear and accessories"], "companies": companies or [name]}
    return {"rows": [r("Crocs", 3), r("Hyundai Design", 5, companies=["Hyundai Design", "Hyundai Design NA"]),
                     r("Nike", 9, on=True), r("Once Co", 1)]}


def fake_resolve(path, entry, env, probe=True):
    if entry["company"] == "Hyundai Design":
        return {"proposal": {"method": "successfactors", "sourceUrl": "https://careers.example.com",
                             "board": "successfactors:careers.example.com", "verdict": "verified", "via": "registry",
                             "jobCount": 40, "designJobs": 2, "sampleTitles": ["UI/UX Designer", "Design Intern"],
                             "evidence": ["domain: the board gives example.com, which is also the entry's",
                                          'registry: career-ops lists "Hyundai Innovation Center Singapore" on this '
                                          'board (not counted as proof)']}}
    return {"followUp": {"reason": "no job system found: keep it as a web search or careers-page entry"}}


class NewEmployers(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="dne-"))
        shutil.copytree(REPO / "config", self.root / "config", ignore=LIVE_STATE)
        (self.root / "watchlist").mkdir()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def propose(self, **kw):
        with mock.patch.object(dne.employers_report, "build_report", lambda root, today: rows()), \
                mock.patch.object(discover_ats, "resolve", fake_resolve), \
                mock.patch.object(discover_ats, "environment", lambda root: ({"rejected": {}}, None)):
            return dne.propose(self.root, TODAY, NOW, **kw)

    def test_two_or_more_postings_off_the_watchlist_most_first(self):
        props, _, n = self.propose()
        self.assertEqual(n, 2)
        self.assertEqual([p["company"] for p in props], ["Hyundai Design", "Crocs"])
        self.assertTrue(all(p["kind"] == "new" and p["via"] == dne.VIA for p in props))

    def test_a_feed_found_by_the_probe_and_a_search_fallback(self):
        props, _, _ = self.propose()
        hy, crocs = props
        self.assertEqual((hy["method"], hy["board"]), ("successfactors", "successfactors:careers.example.com"))
        self.assertEqual(hy["verdict"], "new-check-name", "the registry names the board for another company")
        self.assertEqual(hy["levelJobs"], 1)
        self.assertIn("also listed as Hyundai Design NA", hy["evidence"][0])
        self.assertEqual((crocs["method"], crocs["sourceUrl"], crocs["board"]), ("search", "", "search:crocs"))
        self.assertEqual((crocs["programs"], crocs["segment"]), (["ID"], "Fashion, footwear and accessories"))

    def test_ids_never_take_a_watchlist_id(self):
        (self.root / "watchlist" / "_inactive").mkdir()
        (self.root / "watchlist" / "_inactive" / "crocs.json").write_text(json.dumps({"id": "crocs"}), encoding="utf-8")
        props, _, _ = self.propose()
        self.assertEqual(props[1]["id"], "crocs-2")

    def test_rerun_replaces_only_its_own_proposals(self):
        new_entries.write(self.root, "registry sweep", [{"id": "acme", "company": "Acme", "via": "registry sweep",
                                                         "board": "b"}], {}, "t0")
        props, meta, _ = self.propose()
        new_entries.write(self.root, dne.VIA, props, {}, "t1")
        props, meta, _ = self.propose(limit=1)
        data = new_entries.write(self.root, dne.VIA, props, {}, "t2")
        self.assertEqual([p["company"] for p in data["proposals"]], ["Acme", "Hyundai Design"])


if __name__ == "__main__":
    unittest.main()
