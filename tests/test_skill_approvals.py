"""Offline tests for scripts/skill_approvals.py."""

import datetime as dt
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SAMPLES = Path(__file__).resolve().parent / "samples"
sys.path.insert(0, str(REPO / "scripts"))

import skill_approvals  # noqa: E402
import skills_report  # noqa: E402
from build_feed import Board  # noqa: E402

TODAY = dt.date(2026, 12, 1)


class SkillApprovalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="skill-approve-test-"))
        shutil.copytree(REPO / "config", self.tmp / "config")
        ignored = self.tmp / "config" / "skills-ignored.json"
        if ignored.exists():
            ignored.unlink()                                  # tests start with nothing rejected
        self.posting(id="a", newSkills=["Grasshopper", "Houdini"], facts={"requirements": "Rhino with Grasshopper; Houdini."})
        self.posting(id="b", newSkills=["grasshopper", "Zed"], programs=["ID", "GD"],
                     facts={"requirements": "Grasshopper scripting; Zed for layouts."})
        self.posting(id="c", newSkills=["Grasshopper"], status="pending", facts={"requirements": "Grasshopper."})
        self.posting(id="h", newSkills=["Hidden Tool"], status="hidden")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def posting(self, **kw):
        d = json.loads((SAMPLES / "posting.json").read_text(encoding="utf-8"))
        d.update(title=f"Job {kw['id']}", url=f"https://e.com/{kw['id']}")
        d.update(kw)
        p = self.tmp / "postings" / "industrial-design" / f"{d['id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, indent=2), encoding="utf-8")

    def body(self):
        return skill_approvals.render(self.tmp)[0]

    def tick(self, body, line):
        self.assertIn(f"- [ ] {line}", body)
        return body.replace(f"- [ ] {line}", f"- [x] {line}")

    def apply(self, body, go=True):
        if go:                                                   # the person ticks "Apply my choices" last
            body = body.replace("- [ ] **Apply my choices**", "- [x] **Apply my choices**")
        return skill_approvals.apply(self.tmp, body, TODAY, "JoeyHartz")

    def test_nothing_is_applied_until_apply_is_ticked(self):
        before = (self.tmp / "config" / "skills.json").read_text(encoding="utf-8")
        body = self.tick(self.tick(self.body(), "Add `grasshopper` as Software"), "Reject `houdini`")
        self.assertIn("- [ ] **Apply my choices**", body)
        done = self.apply(body, go=False)
        self.assertTrue(done["waiting"])
        self.assertEqual((done["added"], done["rejected"]), ([], []))
        self.assertEqual((self.tmp / "config" / "skills.json").read_text(encoding="utf-8"), before)
        self.assertFalse((self.tmp / "config" / "skills-ignored.json").exists())
        done = self.apply(body)                                  # then everything ticked goes in together
        self.assertEqual((done["added"], done["rejected"]), (["grasshopper"], ["houdini"]))
        self.assertNotIn("waiting", done)

    def test_a_list_without_the_apply_box_is_applied_as_before(self):
        body = self.tick(self.body(), "Add `grasshopper` as Software").replace("- [ ] **Apply my choices**\n", "")
        self.assertEqual(self.apply(body, go=False)["added"], ["grasshopper"])

    def test_suggested_category_comes_first_and_the_rest_fold_away(self):
        self.posting(id="a", newSkills=["Grasshopper", "Houdini"], newSkillCategories={"Grasshopper": "Software", "Houdini": "Nonsense"})
        self.posting(id="b", newSkills=["grasshopper", "Zed"], programs=["ID", "GD"],
                     newSkillCategories={"grasshopper": "Software", "Zed": ["Software"]})
        self.posting(id="c", newSkills=["Grasshopper"], status="pending", newSkillCategories={"Grasshopper": "Making and craft"})
        body = self.body()
        block = body[body.index("### Grasshopper"):body.index("### Houdini")]
        self.assertLess(block.index("- [ ] Add `grasshopper` as Software (suggested)"), block.index("- [ ] Reject `grasshopper`"))
        self.assertLess(block.index("- [ ] Reject `grasshopper`"), block.index("<details>"))
        self.assertLess(block.index("<details>"), block.index("- [ ] Add `grasshopper` as Making and craft"))
        self.assertEqual(block.count("- [ ] Add `grasshopper` as "), 5)             # every category still offered once
        self.assertNotIn("(suggested)", body[body.index("### Houdini"):])           # unknown or odd suggestions are ignored
        done = self.apply(self.tick(body, "Add `grasshopper` as Software (suggested)"))
        self.assertEqual(done["added"], ["grasshopper"])
        self.assertEqual(self.taxonomy()["skills"][-1]["category"], "Software")

    def test_a_folded_category_can_be_chosen_over_the_suggestion(self):
        self.posting(id="a", newSkills=["Grasshopper", "Houdini"], newSkillCategories={"Grasshopper": "Software"})
        done = self.apply(self.tick(self.body(), "Add `grasshopper` as Making and craft"))
        self.assertEqual(done["added"], ["grasshopper"])
        self.assertEqual(self.taxonomy()["skills"][-1]["category"], "Making and craft")

    def taxonomy(self):
        return json.loads((self.tmp / "config" / "skills.json").read_text(encoding="utf-8"))

    def test_render_lists_proposals_with_a_box_per_category(self):
        body, n = skill_approvals.render(self.tmp, "https://github.com/o/r")
        self.assertEqual(n, 3)                                   # Grasshopper, Houdini, Zed; not the hidden one
        self.assertLess(body.index("### Grasshopper"), body.index("### Houdini"))    # most postings first
        self.assertIn("Asked for by 3 postings (3 ID, 1 GD):", body)                # pending postings count too
        self.assertIn("- [Sample Co: Job a](https://e.com/a)", body)
        for category in self.taxonomy()["categories"]:
            self.assertIn(f"- [ ] Add `grasshopper` as {category}", body)
        self.assertIn("- [ ] Reject `grasshopper`", body)
        self.assertIn("<!-- notify: grasshopper -->", body)      # only skills with 2 or more postings notify
        self.assertIn('Short name: it will only match written exactly as "Zed"', body)
        self.assertNotIn("Hidden Tool", body)

    def test_add_writes_an_entry_and_keeps_the_file_layout(self):
        before = (self.tmp / "config" / "skills.json").read_text(encoding="utf-8")
        done = self.apply(self.tick(self.body(), "Add `grasshopper` as Software"))
        self.assertEqual(done, {"added": ["grasshopper"], "rejected": [], "conflicts": [], "notProposed": [], "badCategory": []})
        after = (self.tmp / "config" / "skills.json").read_text(encoding="utf-8")
        self.assertTrue(after.startswith(before[:before.rindex("}\n  ]")]))       # everything already there is untouched
        self.assertTrue(after.endswith('''    },
    {
      "id": "grasshopper",
      "name": "Grasshopper",
      "category": "Software",
      "programs": ["ID", "GD"],
      "match": ["grasshopper"]
    }
  ]
}
'''))
        skills_report.load_taxonomy(self.tmp)                     # still valid, no duplicate ids
        self.assertNotIn("grasshopper", self.body())             # no longer proposed
        report = skills_report.build_report(self.tmp, TODAY)     # earlier postings are counted from their requirements
        skill = next(s for s in report["skills"] if s["id"] == "grasshopper")
        self.assertEqual(skill["overall"]["count"], 2)           # a and b (c is pending, so not in the report yet)
        self.assertEqual([p["name"] for p in report["proposedSkills"]], ["Houdini", "Zed"])

    def test_short_name_is_added_with_exact_capitals(self):
        self.apply(self.tick(self.body(), "Add `zed` as Making and craft"))
        entry = self.taxonomy()["skills"][-1]
        self.assertEqual(entry, {"id": "zed", "name": "Zed", "category": "Making and craft", "programs": ["ID", "GD"],
                                 "match": [], "matchCase": ["Zed"]})
        matcher = skills_report.Matcher(skills_report.load_taxonomy(self.tmp))
        self.assertIn("zed", matcher.find("Zed for layouts")[0])
        self.assertNotIn("zed", matcher.find("a zed-shaped bracket")[0])

    def test_two_added_at_once(self):
        body = self.tick(self.tick(self.body(), "Add `grasshopper` as Software"), "Add `houdini` as Software")
        self.assertEqual(self.apply(body)["added"], ["grasshopper", "houdini"])
        self.assertEqual([s["id"] for s in self.taxonomy()["skills"][-2:]], ["grasshopper", "houdini"])

    def test_reject_goes_on_the_ignore_list_and_stays_off(self):
        tax_before = (self.tmp / "config" / "skills.json").read_bytes()
        done = self.apply(self.tick(self.body(), "Reject `houdini`"))
        self.assertEqual(done["rejected"], ["houdini"])
        self.assertEqual((self.tmp / "config" / "skills.json").read_bytes(), tax_before)
        ignored = json.loads((self.tmp / "config" / "skills-ignored.json").read_text(encoding="utf-8"))
        self.assertEqual(ignored, {"version": 1, "ignored": [{"name": "Houdini", "rejected": "2026-12-01", "by": "JoeyHartz"}]})
        self.assertNotIn("houdini", self.body().lower())
        self.posting(id="later", newSkills=["HOUDINI"])           # proposed again later, in another spelling
        self.assertNotIn("houdini", self.body().lower())
        report = skills_report.build_report(self.tmp, TODAY)
        self.assertNotIn("Houdini", [p["name"] for p in report["proposedSkills"]])
        self.apply(self.tick(self.body(), "Reject `zed`"))        # a second rejection keeps the first
        ignored = json.loads((self.tmp / "config" / "skills-ignored.json").read_text(encoding="utf-8"))
        self.assertEqual([e["name"] for e in ignored["ignored"]], ["Houdini", "Zed"])

    def test_two_boxes_for_one_skill_changes_nothing(self):
        before = (self.tmp / "config" / "skills.json").read_bytes()
        for second in ("Add `grasshopper` as Making and craft", "Reject `grasshopper`"):
            body = self.tick(self.tick(self.body(), "Add `grasshopper` as Software"), second)
            self.assertEqual(self.apply(body)["conflicts"], ["grasshopper"])
        self.assertEqual((self.tmp / "config" / "skills.json").read_bytes(), before)
        self.assertFalse((self.tmp / "config" / "skills-ignored.json").exists())

    def test_only_proposed_skills_and_real_categories_are_applied(self):
        before = (self.tmp / "config" / "skills.json").read_bytes()
        done = self.apply("- [x] Add `made-up` as Software\n- [x] Add `houdini` as Wizardry\n- [x] Reject `rhino`\n")
        self.assertEqual((done["notProposed"], done["badCategory"], done["added"]), (["made-up", "rhino"], ["houdini"], []))
        self.assertEqual((self.tmp / "config" / "skills.json").read_bytes(), before)

    def test_unticked_body_changes_nothing(self):
        before = (self.tmp / "config" / "skills.json").read_bytes()
        self.assertEqual(self.apply(self.body())["added"], [])
        self.assertEqual((self.tmp / "config" / "skills.json").read_bytes(), before)

    def test_unexpected_taxonomy_layout_is_refused(self):
        path = self.tmp / "config" / "skills.json"
        path.write_text(json.dumps(self.taxonomy()["skills"] and {**self.taxonomy(), "note": "x"}), encoding="utf-8")
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            self.apply(self.tick(self.body(), "Add `grasshopper` as Software"))
        self.assertEqual(path.read_bytes(), before)

    def test_nothing_proposed(self):
        for p in (self.tmp / "postings").rglob("*.json"):
            p.unlink()
        body, n = skill_approvals.render(self.tmp)
        self.assertEqual(n, 0)
        self.assertIn("Nothing to review right now.", body)
        self.assertNotIn("- [ ]", body)

    def test_main_writes_the_issue_body(self):
        self.assertEqual(skill_approvals.main(["render", "--root", str(self.tmp)]), 0)
        text = (self.tmp / "reports" / "skill-approvals.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(skill_approvals.MARKER))

    def test_board_config_has_the_issue_label_the_workflow_filters_on(self):
        label = Board(REPO).cfg["skillApproval"]["issueLabel"]
        workflow = (REPO / ".github" / "workflows" / "skill-approvals.yml").read_text(encoding="utf-8")
        self.assertIn(f"'{label}'", workflow)


if __name__ == "__main__":
    unittest.main()
