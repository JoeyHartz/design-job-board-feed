"""Offline tests for scripts/employers_report.py."""

import csv
import datetime as dt
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SAMPLES = Path(__file__).resolve().parent / "samples"
sys.path.insert(0, str(REPO / "scripts"))

import employers_report  # noqa: E402

TODAY = dt.date(2026, 11, 30)


class EmployersReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="employers-test-"))
        shutil.copytree(REPO / "config", self.tmp / "config")
        self.posting(id="a1", company="Acme Toys", employer="Acme", source="Watchlist · Acme")
        self.posting(id="a2", company="Acme", status="closed", closedAt="2026-11-12", firstSeen="2026-11-02",
                     closedReason="deadline passed", folder="_archive/industrial-design", source="Watchlist · Big Board")
        self.posting(id="b1", company="Bolt & Co", source="Watchlist · Big Board")
        self.posting(id="b2", company="Bolt & Co", source="Web search", programs=["GD"])
        self.posting(id="c1", company="Cedar Works", source="Watchlist · Cedar")           # the entry is called "Cedar (outdoor)"
        self.posting(id="d1", company="Dune", source="Web search")
        self.posting(id="p1", company="Pending Co", status="pending")
        self.watch(id="acme", company="Acme Inc.", method="greenhouse", lastChecked="2026-11-30", careersUrl="https://acme.example/careers")
        self.watch(id="cedar", company="Cedar (outdoor)", method="page")
        self.watch(id="quiet", company="Quiet Studio", method="search", segment="Branding studio", programs=["GD"])
        self.watch(id="gone", company="Gone Corp", status="inactive", folder="_inactive/industrial-design")
        self.watch(id="board", company="Big Board (job board)", method="board", lastChecked="2026-11-29")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def posting(self, folder="industrial-design", **kw):
        d = json.loads((SAMPLES / "posting.json").read_text(encoding="utf-8"))
        d.update(url=f"https://e.com/{kw['id']}", title=f"Job {kw['id']}", **kw)
        d.pop("postedAt", None)
        p = self.tmp / "postings" / folder / f"{d['id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, indent=2), encoding="utf-8")

    def watch(self, folder="industrial-design", **kw):
        d = json.loads((SAMPLES / "watchlist.json").read_text(encoding="utf-8"))
        d.update(kw)
        p = self.tmp / "watchlist" / folder / f"{d['id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, indent=2), encoding="utf-8")

    def report(self):
        return employers_report.build_report(self.tmp, TODAY)

    def test_name_key(self):
        k = employers_report.name_key
        self.assertEqual(k("Acme Inc."), k("ACME"))
        self.assertEqual(k("Andersen Corporation"), k("Andersen"))
        self.assertEqual(k("Essential Design (PA Consulting)"), "essential design")
        self.assertEqual(k("The Company Group"), "the company group")       # nothing left if every word were dropped
        self.assertNotEqual(k("Weber"), k("Weber Blackstone"))

    def test_rows_link_the_watchlist_to_employers(self):
        r = self.report()
        rows = {x["employer"]: x for x in r["rows"]}
        self.assertEqual([x["employer"] for x in r["rows"]][:2], ["Acme", "Bolt & Co"])      # most postings first
        acme = rows["Acme"]
        self.assertEqual((acme["onWatchlist"], acme["checkedBy"], acme["lastChecked"], acme["careersUrl"]),
                         (True, "greenhouse", "2026-11-30", "https://acme.example/careers"))    # matched by name
        self.assertEqual((acme["total"], acme["open"], acme["companies"], acme["daysUp"]), (2, 1, ["Acme", "Acme Toys"], 10))
        self.assertTrue(rows["Cedar Works"]["onWatchlist"])                                    # matched by its postings' source
        self.assertEqual((rows["Bolt & Co"]["onWatchlist"], rows["Bolt & Co"]["programs"]), (False, ["ID", "GD"]))
        self.assertFalse(rows["Dune"]["onWatchlist"])
        quiet = rows["Quiet Studio"]
        self.assertEqual((quiet["total"], quiet["onWatchlist"], quiet["segment"], quiet["checkedBy"], quiet["programs"]),
                         (0, True, "Branding studio", "web search", ["GD"]))
        self.assertEqual(rows["Gone Corp"]["watchlistStatus"], "inactive")
        self.assertNotIn("Pending Co", rows)                                                   # not approved, so not counted
        self.assertNotIn("Big Board (job board)", rows)                                        # a board is not an employer
        self.assertEqual(r["boards"], [{"name": "Big Board (job board)", "status": "active", "lastChecked": "2026-11-29",
                                        "postings": 2, "employers": 2}])
        self.assertEqual(r["counts"], {"withPostings": 4, "watchlist": 5, "watchlistEmployers": 4, "watchlistWithPostings": 2,
                                       "watchlistWithout": 2, "offWatchlist": 2})

    def test_markdown_sections(self):
        text = employers_report.to_markdown(self.report())
        self.assertIn("is **not** published on the site", text)
        self.assertIn("| Acme | yes | 1 open of 2 | ID |", text)
        self.assertIn("10 days (1 closed)", text)
        self.assertIn("| Gone Corp (inactive) | ID |", text)
        self.assertIn("| Quiet Studio | GD | Branding studio | web search |", text)
        self.assertIn("| Big Board (job board) | 2 | 2 | 2026-11-29 |", text)
        outside = text.split("## Found outside the watchlist")[1]
        self.assertIn("| Bolt & Co | 2 open of 2 | ID, GD |", outside)                         # two postings, no entry
        self.assertNotIn("Dune", outside)                                                      # only one posting
        self.assertNotIn("Acme", outside)

    def test_csv_has_one_row_per_employer_or_watchlist_company(self):
        rows = list(csv.DictReader(io.StringIO(employers_report.to_csv(self.report()))))
        self.assertEqual(list(rows[0]), employers_report.CSV_COLUMNS)
        self.assertEqual(sorted(r["employer"] for r in rows), ["Acme", "Bolt & Co", "Cedar Works", "Dune", "Gone Corp", "Quiet Studio"])
        acme = rows[0]
        self.assertEqual((acme["on_watchlist"], acme["jobs_total"], acme["jobs_open"], acme["typical_days_up"], acme["company_names"]),
                         ("yes", "2", "1", "10", "Acme; Acme Toys"))
        self.assertEqual(next(r for r in rows if r["employer"] == "Quiet Studio")["jobs_total"], "0")

    def test_main_writes_both_files_the_same_twice_and_nothing_else(self):
        before = sorted(p.relative_to(self.tmp).as_posix() for p in self.tmp.rglob("*") if p.is_file())
        self.assertEqual(employers_report.main(["--root", str(self.tmp), "--today", "2026-11-30"]), 0)
        first = [(self.tmp / "reports" / n).read_bytes() for n in ("employers.md", "employers.csv")]
        self.assertEqual(employers_report.main(["--root", str(self.tmp), "--today", "2026-11-30"]), 0)
        self.assertEqual(first, [(self.tmp / "reports" / n).read_bytes() for n in ("employers.md", "employers.csv")])
        after = sorted(p.relative_to(self.tmp).as_posix() for p in self.tmp.rglob("*") if p.is_file())
        self.assertEqual(sorted(set(after) - set(before)), ["reports/employers.csv", "reports/employers.md"])

    def test_the_site_does_not_carry_the_watchlist(self):
        import build_site
        from build_feed import Board
        (self.tmp / "postings.json").write_text("[]", encoding="utf-8")
        pages = build_site.build(self.tmp, self.tmp / "_site", TODAY)
        for name in ("Quiet Studio", "Gone Corp", "acme.example"):
            for page in pages.values():
                self.assertNotIn(name, page)
        self.assertEqual(json.loads((REPO / "config" / "board.json").read_text(encoding="utf-8"))["site"]["pageSize"], 25)


if __name__ == "__main__":
    unittest.main()
