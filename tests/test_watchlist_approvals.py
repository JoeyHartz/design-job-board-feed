"""Tests for scripts/watchlist_approvals.py: the "Watchlist changes to review" issue (WP3)."""

import datetime as dt
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
# Live approval state in config/ (rejected and deferred proposals) changes as Joey ticks the
# watchlist issue; tests start from none, so a real rejection never changes a result.
LIVE_STATE = shutil.ignore_patterns("watchlist-rejected.json", "watchlist-deferred.json")
sys.path.insert(0, str(REPO / "scripts"))

import watchlist_approvals as wa  # noqa: E402

TODAY = dt.date(2026, 12, 7)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def proposal(i, verdict="verified"):
    return {"id": f"co-{i:02d}", "company": f"Co {i}", "file": f"watchlist/graphic-design/co-{i:02d}.json",
            "currentMethod": "search", "method": "greenhouse",
            "sourceUrl": f"https://boards-api.greenhouse.io/v1/boards/co{i}/jobs",
            "board": f"greenhouse:boards-api.greenhouse.io/v1/boards/co{i}/jobs", "via": "registry",
            "verdict": verdict, "jobCount": 3, "designJobs": 1, "sampleTitles": ["Graphic Designer"],
            "evidence": ["domain: the board gives co.example, which is also the entry's"], "alsoSeen": []}


class Approvals(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="wl-approvals-"))
        shutil.copytree(REPO / "config", self.root / "config", ignore=LIVE_STATE)
        self.props = [proposal(i) for i in range(28)] + [proposal(90, "name-only")]
        for p in self.props:
            write_json(self.root / p["file"], {"schemaVersion": 1, "id": p["id"], "company": p["company"],
                                               "programs": ["GD"], "status": "active", "method": "search",
                                               "sourceUrl": "", "careersUrl": "https://co.example/careers",
                                               "lastChecked": "2026-12-01", "found": 0, "statusHistory": []})
        write_json(self.root / "reports" / "watchlist-proposals.json", {"proposals": self.props})

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def entry(self, pid):
        return json.loads((self.root / "watchlist" / "graphic-design" / f"{pid}.json").read_text(encoding="utf-8"))

    def body(self, ticks=(), apply=True, approve_all=False):
        text, _ = wa.render(self.root)
        for action, pid in ticks:
            board = next(p["board"] for p in self.props if p["id"] == pid)
            text = text.replace(f"- [ ] {action} `{pid}` → `{board}`", f"- [x] {action} `{pid}` → `{board}`")
        if apply:
            text = text.replace("- [ ] **Apply my choices**", "- [x] **Apply my choices**", 1)
        if approve_all:
            text = text.replace("- [ ] **Approve all verified**", "- [x] **Approve all verified**")
        return text

    def test_render_shows_at_most_25_with_three_boxes_each(self):
        text, n = wa.render(self.root)
        self.assertEqual(n, 25)
        ids = [m[2] for m in wa.ITEM_RE.findall(text)]
        self.assertEqual(len(ids), 75)
        self.assertEqual(sorted(set(ids)), [f"co-{i:02d}" for i in range(25)])
        self.assertIn("**Approve all verified**", text)
        self.assertEqual(text.count("- [ ] **Apply my choices**"), 2)

    def test_nothing_happens_without_apply_my_choices(self):
        done = wa.apply(self.root, self.body([("Approve", "co-00")], apply=False), TODAY, "JoeyHartz")
        self.assertEqual(done["approved"], [])
        self.assertEqual(self.entry("co-00")["method"], "search")

    def test_approve_changes_only_method_source_and_history(self):
        before = self.entry("co-00")
        others = {p: (self.root / "watchlist" / "graphic-design" / f"{p}.json").read_bytes()
                  for p in ("co-01", "co-02")}
        done = wa.apply(self.root, self.body([("Approve", "co-00")]), TODAY, "JoeyHartz")
        self.assertEqual(done["approved"], ["co-00"])
        after = self.entry("co-00")
        self.assertEqual((after["method"], after["sourceUrl"]),
                         ("greenhouse", "https://boards-api.greenhouse.io/v1/boards/co0/jobs"))
        self.assertEqual(after["careersUrl"], before["careersUrl"])
        changed = {k for k in after if after[k] != before.get(k)}
        self.assertEqual(changed, {"method", "sourceUrl", "statusHistory"})
        line = after["statusHistory"][-1]
        self.assertEqual((line["date"], line["status"]), ("2026-12-07", "active"))
        self.assertIn("approved by JoeyHartz", line["reason"])
        self.assertIn("verified by domain", line["reason"])
        for p, data in others.items():
            self.assertEqual((self.root / "watchlist" / "graphic-design" / f"{p}.json").read_bytes(), data)

    def test_issue_text_cannot_change_the_url(self):
        text = self.body(apply=True)
        board = self.props[0]["board"]
        forged = text.replace(f"- [ ] Approve `co-00` → `{board}`",
                              "- [x] Approve `co-00` → `greenhouse:boards-api.greenhouse.io/v1/boards/evil/jobs`")
        done = wa.apply(self.root, forged, TODAY, "JoeyHartz")
        self.assertEqual((done["approved"], done["notInBatch"]), ([], ["co-00"]))
        self.assertEqual(self.entry("co-00")["method"], "search")

    def test_ticks_outside_the_batch_are_ignored(self):
        text = self.body() + f"\n- [x] Approve `co-27` → `{self.props[27]['board']}`\n"
        done = wa.apply(self.root, text, TODAY, "JoeyHartz")
        self.assertEqual(done["notInBatch"], ["co-27"])
        self.assertEqual(self.entry("co-27")["method"], "search")

    def test_approve_all_skips_name_only_and_respects_reject(self):
        for i in range(24):        # leave co-24 and the name-only one in the next batches
            (self.root / "watchlist" / "graphic-design" / f"co-{i:02d}.json").unlink()
        text = self.body([("Reject", "co-25")], approve_all=True)
        done = wa.apply(self.root, text, TODAY, "JoeyHartz")
        self.assertEqual(done["approved"], ["co-24", "co-26", "co-27"])
        self.assertEqual(done["rejected"], ["co-25"])
        self.assertEqual(self.entry("co-90")["method"], "search", "name-only needs its own tick")

    def test_approve_all_skips_proposals_that_share_a_board(self):
        for i in range(24):
            (self.root / "watchlist" / "graphic-design" / f"co-{i:02d}.json").unlink()
        for p in self.props[24:26]:
            p["board"], p["sameBoardAs"] = self.props[24]["board"], []
        self.props[24]["sameBoardAs"], self.props[25]["sameBoardAs"] = ["co-25"], ["co-24"]
        write_json(self.root / "reports" / "watchlist-proposals.json", {"proposals": self.props})
        self.assertIn("same job list as co-25", wa.render(self.root)[0])
        done = wa.apply(self.root, self.body(approve_all=True), TODAY, "JoeyHartz")
        self.assertEqual(done["approved"], ["co-26", "co-27"])

    def test_name_only_can_be_approved_by_its_own_tick(self):
        for i in range(28):
            (self.root / "watchlist" / "graphic-design" / f"co-{i:02d}.json").unlink()
        done = wa.apply(self.root, self.body([("Approve", "co-90")]), TODAY, "JoeyHartz")
        self.assertEqual(done["approved"], ["co-90"])

    def test_reject_is_remembered_and_not_shown_again(self):
        wa.apply(self.root, self.body([("Reject", "co-03")]), TODAY, "JoeyHartz")
        saved = json.loads((self.root / "config" / "watchlist-rejected.json").read_text(encoding="utf-8"))
        self.assertEqual([(d["id"], d["board"], d["by"]) for d in saved],
                         [("co-03", self.props[3]["board"], "JoeyHartz")])
        self.assertNotIn("`co-03`", wa.render(self.root)[0])
        self.assertEqual(self.entry("co-03")["method"], "search")

    def test_decide_later_moves_to_the_back(self):
        wa.apply(self.root, self.body([("Decide later", "co-00")]), TODAY, "JoeyHartz")
        text, _ = wa.render(self.root)
        self.assertNotIn("`co-00`", text)
        self.assertIn("`co-25`", text)
        batch, total, _ = wa.state(self.root)
        self.assertEqual(total, 29)

    def test_a_run_later_the_same_day_opens_the_next_batch(self):
        ct = dt.timezone(dt.timedelta(hours=-6))
        wa.apply(self.root, self.body([("Approve", "co-00")]), TODAY, "JoeyHartz",
                 at=dt.datetime(2026, 12, 7, 14, 4, tzinfo=ct))
        self.assertEqual(self.entry("co-00")["statusHistory"][-1]["at"], "2026-12-07T14:04-06:00")
        text, n = wa.render(self.root)
        self.assertEqual(n, 0)
        self.assertIn("approved on 2026-12-07 at 14:04", text)
        logs = self.root / "logs" / "2026" / "12"
        logs.mkdir(parents=True)
        (logs / "2026-12-07_0755-CT_collection.md").write_text("# before the approval\n", encoding="utf-8")
        self.assertEqual(wa.render(self.root)[1], 0, "a run earlier that day doesn't count")
        (logs / "2026-12-07_1629-CT_collection.md").write_text("# after the approval\n", encoding="utf-8")
        self.assertEqual(wa.render(self.root)[1], 25)

    def test_an_approval_with_a_date_only_waits_for_a_later_day(self):
        ct = dt.timezone(dt.timedelta(hours=-6))
        self.assertEqual(wa.approval_time({"date": "2026-12-07"}, ct),
                         dt.datetime(2026, 12, 7, 23, 59, 59, tzinfo=ct))
        self.assertEqual(wa.log_time("2026-12-07_1629-CT_collection.md", ct),
                         dt.datetime(2026, 12, 7, 16, 29, tzinfo=ct))
        self.assertEqual(wa.log_time("2026-12-07_x_collection.md", ct), dt.datetime(2026, 12, 7, 0, 0, tzinfo=ct))

    def test_two_choices_on_one_proposal_do_nothing(self):
        done = wa.apply(self.root, self.body([("Approve", "co-00"), ("Reject", "co-00")]), TODAY, "JoeyHartz")
        self.assertEqual(done["conflicts"], ["co-00"])
        self.assertEqual(self.entry("co-00")["method"], "search")

    def test_next_batch_waits_for_the_routine(self):
        wa.apply(self.root, self.body([("Approve", "co-00")]), TODAY, "JoeyHartz")
        text, n = wa.render(self.root)
        self.assertEqual(n, 0)
        self.assertIn("Waiting for the routine", text)
        self.assertEqual(wa.apply(self.root, self.body([("Approve", "co-01")]), TODAY, "JoeyHartz")["approved"], [])
        logs = self.root / "logs" / "2026" / "12"
        logs.mkdir(parents=True)
        (logs / "2026-12-07_0755-CT_collection.md").write_text("# same day\n", encoding="utf-8")
        self.assertEqual(wa.render(self.root)[1], 0, "a run on the day of the approval doesn't count")
        (logs / "2026-12-08_0755-CT_collection.md").write_text("# next run\n", encoding="utf-8")
        text, n = wa.render(self.root)
        self.assertEqual(n, 25)
        self.assertNotIn("`co-00`", text)

    def test_entry_changed_by_hand_drops_out(self):
        path = self.root / "watchlist" / "graphic-design" / "co-00.json"
        d = json.loads(path.read_text(encoding="utf-8"))
        d["method"] = "page"
        path.write_text(json.dumps(d), encoding="utf-8")
        self.assertIn("`co-00`", wa.render(self.root)[0], "page entries are still in scope")
        d["method"], d["sourceUrl"] = "lever", "https://api.lever.co/v0/postings/co0?mode=json"
        path.write_text(json.dumps(d), encoding="utf-8")
        self.assertNotIn("`co-00`", wa.render(self.root)[0])

    def test_no_proposals_file(self):
        (self.root / "reports" / "watchlist-proposals.json").unlink()
        text, n = wa.render(self.root)
        self.assertEqual(n, 0)
        self.assertIn("Nothing to review", text)


def new_proposal(i, **kw):
    d = {"kind": "new", "id": f"new-{i:02d}", "company": f"New Co {i}", "via": "registry sweep",
         "method": "lever", "sourceUrl": f"https://api.lever.co/v0/postings/new{i}?mode=json",
         "board": f"lever:api.lever.co/v0/postings/new{i}", "careersUrl": f"https://jobs.lever.co/new{i}",
         "verdict": "new", "programs": ["ID"], "segment": "Consumer products", "jobCount": 9, "designJobs": 2,
         "levelJobs": 1, "region": 2, "sampleTitles": ["Industrial Design Intern"],
         "evidence": ["registry: career-ops lists \"New Co\" on this board"]}
    d.update(kw)
    return d


class NewEmployers(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="wl-new-"))
        shutil.copytree(REPO / "config", self.root / "config", ignore=LIVE_STATE)
        self.switch = [proposal(i) for i in range(2)]
        for p in self.switch:
            write_json(self.root / p["file"], {"schemaVersion": 1, "id": p["id"], "company": p["company"],
                                               "programs": ["GD"], "status": "active", "method": "search",
                                               "sourceUrl": "", "careersUrl": "", "lastChecked": "", "found": 0,
                                               "statusHistory": []})
        write_json(self.root / "reports" / "watchlist-proposals.json", {"proposals": self.switch})
        self.new = [new_proposal(i) for i in range(30)]
        self.new[1].update(programs=["GD", "UX"], segment="")
        write_json(self.root / "reports" / "new-employer-proposals.json", {"proposals": self.new})

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def body(self, ticks=(), approve_all=False):
        text, _ = wa.render(self.root)
        boards = {p["id"]: p["board"] for p in self.switch + self.new}
        for action, pid in ticks:
            text = text.replace(f"- [ ] {action} `{pid}` → `{boards[pid]}`", f"- [x] {action} `{pid}` → `{boards[pid]}`")
        text = text.replace("- [ ] **Apply my choices**", "- [x] **Apply my choices**", 1)
        if approve_all:
            text = text.replace("- [ ] **Approve all verified**", "- [x] **Approve all verified**")
        return text

    def files(self):
        return sorted(p.relative_to(self.root / "watchlist").as_posix() for p in (self.root / "watchlist").rglob("*.json"))

    def test_feed_changes_first_then_new_employers_25_in_all(self):
        text, n = wa.render(self.root)
        self.assertEqual(n, 25)
        self.assertLess(text.index("co-00"), text.index("New employer: New Co 0"))
        self.assertIn("New employer: New Co 22", text)
        self.assertNotIn("New Co 23", text)
        self.assertIn("23 new employers, with 46 design-titled jobs", text)

    def test_approve_all_never_adds_a_new_employer(self):
        before = self.files()
        done = wa.apply(self.root, self.body(approve_all=True), TODAY, "JoeyHartz")
        self.assertEqual(sorted(done["approved"]), ["co-00", "co-01"])
        self.assertEqual(done["added"], [])
        self.assertEqual(self.files(), before)

    def test_ticked_new_employer_is_added_with_history(self):
        done = wa.apply(self.root, self.body([("Approve", "new-00"), ("Approve", "new-01")]), TODAY, "JoeyHartz")
        self.assertEqual(done["added"], ["new-00", "new-01"])
        d = json.loads((self.root / "watchlist" / "industrial-design" / "new-00.json").read_text(encoding="utf-8"))
        self.assertEqual((d["method"], d["sourceUrl"], d["status"], d["programs"], d["segment"]),
                         ("lever", self.new[0]["sourceUrl"], "active", ["ID"], "Consumer products"))
        self.assertEqual(d["careersUrl"], "https://jobs.lever.co/new0")
        self.assertTrue(d["statusHistory"][0]["reason"].startswith("new entry approved by JoeyHartz"))
        self.assertTrue((self.root / "watchlist" / "multi-program" / "new-01.json").exists())
        # A new entry counts as an approval: the next batch waits for the routine.
        _, _, waiting = wa.state(self.root)
        self.assertEqual(waiting.date(), TODAY)

    def test_unticked_and_rejected_new_employers_add_nothing(self):
        before = self.files()
        done = wa.apply(self.root, self.body([("Reject", "new-02"), ("Decide later", "new-03")]), TODAY, "JoeyHartz")
        self.assertEqual((done["rejected"], done["deferred"], done["added"]), (["new-02"], ["new-03"], []))
        self.assertEqual(self.files(), before)
        rejected = json.loads((self.root / "config" / "watchlist-rejected.json").read_text(encoding="utf-8"))
        self.assertEqual(rejected[0]["board"], self.new[2]["board"])
        text, _ = wa.render(self.root)
        self.assertNotIn("New Co 2 ", text)

    def test_a_board_already_on_the_watchlist_is_not_offered_or_added(self):
        write_json(self.root / "watchlist" / "graphic-design" / "someone.json",
                   {"schemaVersion": 1, "id": "someone", "company": "Someone", "programs": ["GD"], "status": "active",
                    "method": "lever", "sourceUrl": self.new[0]["sourceUrl"]})
        text, _ = wa.render(self.root)
        self.assertNotIn("New Co 0 ", text)

    def test_issue_text_cannot_add_an_unlisted_employer(self):
        body = self.body() + "\n- [x] Approve `evil-co` → `lever:api.lever.co/v0/postings/evil`\n"
        before = self.files()
        done = wa.apply(self.root, body, TODAY, "JoeyHartz")
        self.assertEqual(done["notInBatch"], ["evil-co"])
        self.assertEqual(self.files(), before)


if __name__ == "__main__":
    unittest.main()
