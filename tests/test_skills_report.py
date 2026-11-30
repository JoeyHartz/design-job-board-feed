"""Offline tests for scripts/skills_report.py. No network."""

import datetime as dt
import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SAMPLES = Path(__file__).resolve().parent / "samples" / "skills"
sys.path.insert(0, str(REPO / "scripts"))

import skills_report  # noqa: E402
from build_feed import Board  # noqa: E402

TODAY = dt.date(2026, 11, 29)

# sample file -> folder under postings/
LAYOUT = {
    "open-id": "industrial-design",
    "open-ux": "ui-ux",
    "open-bare": "graphic-design",
    "pending-gd": "graphic-design",
    "closed-multi": "_archive/multi-program",
    "hidden-gd": "_archive/graphic-design",
    "errored-gd": "_errors",
}


class MatchingTests(unittest.TestCase):
    """Matching rules, checked against the real config/skills.json."""

    @classmethod
    def setUpClass(cls):
        cls.matcher = skills_report.Matcher(skills_report.load_taxonomy(REPO))

    def find(self, text, **kw):
        return self.matcher.find(text, **kw)[0]

    def test_whole_words_only(self):
        self.assertIn("figma", self.find("Figma and a portfolio"))
        self.assertIn("figma", self.find("knows FIGMA."))
        self.assertEqual(self.find("Figmatic workflows and prefigma tools"), set())
        self.assertNotIn("rhino", self.find("rhinos welcome"))
        self.assertNotIn("cad-general", self.find("a cadence of reviews"))

    def test_phrases_and_hyphens(self):
        self.assertIn("after-effects", self.find("Photoshop/After Effects"))
        self.assertIn("model-making", self.find("drawing and model-making"))
        self.assertIn("3d-printing", self.find("3D printing a plus"))
        self.assertNotIn("print-production", self.find("3D printing a plus"))

    def test_ai_is_not_illustrator(self):
        self.assertNotIn("illustrator", self.find("AI prototyping tools are a plus; AI/PS/ID"))
        self.assertIn("illustrator", self.find("Adobe Illustrator"))
        self.assertIn("illustrator", self.find("strong Illustrator skills"))

    def test_illustrator_job_title_is_not_the_software(self):
        self.assertNotIn("illustrator", self.find("Scientific Illustrator (16-week internship)", is_title=True))

    def test_sketching_is_hand_sketching(self):
        for text in ("strong sketching", "Hand sketching and CAD", "hand sketch ideas", "hand and iPad drawing",
                     "Sketch and render concepts", "Research trends, sketch, make mood boards"):
            found = self.find(text)
            self.assertIn("hand-sketching", found, text)
            self.assertNotIn("sketch-app", found, text)

    def test_sketch_app_only_in_a_software_list(self):
        for text in ("Familiar with Figma or Sketch", "Sketch, Figma and Adobe XD", "Sketch/Figma", "the Sketch app"):
            found = self.find(text)
            self.assertIn("sketch-app", found, text)
            self.assertNotIn("hand-sketching", found, text)
        self.assertNotIn("sketch-app", self.find("Sketch and CAD footwear"))

    def test_excludes(self):
        self.assertNotIn("hand-sketching", self.find("Gravity Sketch"))
        self.assertIn("gravity-sketch", self.find("Gravity Sketch"))
        self.assertNotIn("hand-sketching", self.find("2D technical drawing"))
        self.assertIn("technical-drawings", self.find("2D technical drawing"))
        self.assertNotIn("adobe-creative-cloud", self.find("Adobe Illustrator and Adobe Photoshop"))
        self.assertIn("adobe-creative-cloud", self.find("Adobe CC (InDesign)"))

    def test_premiere(self):
        self.assertIn("premiere-pro", self.find("Premiere and After Effects"))
        self.assertIn("premiere-pro", self.find("Premiere Pro"))
        self.assertNotIn("premiere-pro", self.find("the premier studio; it premiered in May"))

    def test_exact_case_names(self):
        self.assertIn("unity", self.find("basic Unity familiarity"))
        self.assertNotIn("unity", self.find("brand unity across channels"))
        self.assertIn("nx", self.find("NX/Rhino/SolidWorks"))
        self.assertIn("clo-3d", self.find("CLO or similar 3D tools"))
        self.assertNotIn("clo-3d", self.find("close to campus"))

    def test_creo_and_keynote(self):
        self.assertEqual(self.find("Creo; Keynote"), {"creo", "keynote"})


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="skills-test-"))
        shutil.copytree(REPO / "config", self.tmp / "config")
        for name, folder in LAYOUT.items():
            dest = self.tmp / "postings" / folder
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copy(SAMPLES / f"{name}.json", dest / f"{name}.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def posting(self, pid, folder="industrial-design", **kw):
        d = json.loads((SAMPLES / "open-bare.json").read_text(encoding="utf-8"))
        d.update(id=pid, **kw)
        p = self.tmp / "postings" / folder / f"{pid}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, indent=2), encoding="utf-8")

    def report(self):
        return skills_report.build_report(self.tmp, TODAY)

    def skill(self, report, sid):
        return next(s for s in report["skills"] if s["id"] == sid)

    def posting_hashes(self):
        return {p.relative_to(self.tmp).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted((self.tmp / "postings").rglob("*")) if p.is_file()}


class ReportTests(Repo):
    def test_pending_hidden_and_errors_left_out_closed_included(self):
        r = self.report()
        self.assertEqual(r["postings"]["counted"], 4)          # open-id, open-ux, open-bare, closed-multi
        self.assertEqual(self.skill(r, "indesign")["overall"]["count"], 0)   # only in the left-out files
        self.assertEqual(self.skill(r, "figma")["overall"]["count"], 1)      # open-ux only
        self.assertEqual(self.skill(r, "photoshop")["overall"]["count"], 1)  # the closed posting

    def test_open_posting_in_errors_folder_is_left_out(self):
        self.posting("stray", folder="_errors", facts={"requirements": "InDesign"})
        self.assertEqual(self.skill(self.report(), "indesign")["overall"]["count"], 0)

    def test_skill_counts_once_per_posting(self):
        # open-id mentions Rhino in duties and twice in requirements
        self.assertEqual(self.skill(self.report(), "rhino")["overall"], {"count": 1, "of": 4, "share": None, "smallSample": True})

    def test_multi_program_counts_toward_each_program(self):
        r = self.report()
        self.assertEqual(r["postings"]["byProgram"], {"ID": 2, "GD": 2, "UX": 1})
        ill = self.skill(r, "illustrator")["byProgram"]
        self.assertEqual((ill["ID"]["count"], ill["GD"]["count"], ill["UX"]["count"]), (1, 1, 0))
        self.assertEqual(self.skill(r, "illustrator")["overall"]["count"], 1)

    def test_months_and_coverage(self):
        r = self.report()
        self.assertEqual(r["postings"]["byMonth"], {"2026-10": 1, "2026-11": 3})
        self.assertEqual(self.skill(r, "rhino")["byMonth"]["2026-10"]["count"], 1)
        self.assertEqual(self.skill(r, "rhino")["byMonth"]["2026-11"]["count"], 0)
        self.assertEqual((r["coverage"]["overall"]["count"], r["coverage"]["overall"]["of"]), (3, 4))
        self.assertEqual(r["noSkillMatched"], ["open-bare"])

    def test_categories(self):
        cats = {c["name"]: c["overall"]["count"] for c in self.report()["categories"]}
        self.assertEqual(cats["Software"], 3)
        self.assertEqual(cats["Making and craft"], 1)
        self.assertEqual(cats["Research and strategy"], 1)     # "concepts" in open-id's duties
        self.assertEqual(cats["Business and communication"], 0)

    def test_skill_tags_combine_with_keyword_matches(self):
        # tags only; tags plus keywords (Figma from the text, Keynote from the tag); an empty, reviewed list
        self.posting("tagged", skills=["keynote", "not-a-skill", "rhino"])
        self.posting("tagged-and-text", skills=["keynote", "figma"], facts={"requirements": "Figma and InDesign."})
        self.posting("tagged-none", skills=[])
        r = self.report()
        self.assertEqual(self.skill(r, "keynote")["overall"]["count"], 2)
        self.assertEqual(self.skill(r, "rhino")["overall"]["count"], 2)      # open-id (keyword) + tagged
        self.assertEqual(self.skill(r, "figma")["overall"]["count"], 2)      # open-ux + tagged-and-text, once each
        self.assertEqual(self.skill(r, "indesign")["overall"]["count"], 1)   # keyword only, not in the tags
        src = {k: v["overall"]["count"] for k, v in r["sources"].items()}
        self.assertEqual(src, {"skillTags": 3, "keywordMatch": 4, "both": 1, "neither": 1})
        self.assertEqual(r["sources"]["skillTags"]["byProgram"]["GD"]["count"], 3)
        self.assertEqual(r["unknownSkillIds"], {"tagged": ["not-a-skill"]})
        self.assertNotIn("tagged", r["noSkillMatched"])
        self.assertIn("tagged-none", r["noSkillMatched"])
        text = skills_report.to_markdown(r, Board(self.tmp))
        self.assertIn("3 of 7 postings (small sample) have skill tags", text)
        self.assertIn("| tagged | not-a-skill |", text)

    def test_proposed_skills_from_new_skills_lists(self):
        self.posting("p1", newSkills=["Grasshopper", "Substance Painter", "Figma"])
        self.posting("p2", newSkills=["grasshopper", "Grasshopper", " ", 7], programs=["ID"])
        self.posting("p3", newSkills=["Grasshopper", "rhino"])
        self.posting("p4", newSkills="Houdini")
        self.posting("p5", folder="graphic-design", status="pending", newSkills=["Houdini"])
        r = self.report()
        self.assertEqual(r["proposedSkills"], [
            {"name": "Grasshopper", "count": 3, "postings": ["p1", "p2", "p3"]},
            {"name": "Substance Painter", "count": 1, "postings": ["p1"]}])   # Figma and rhino are already covered
        text = skills_report.to_markdown(r, Board(self.tmp))
        self.assertIn("Grasshopper (3), Substance Painter (1)", text)
        # once a person adds the skill, it drops off the list
        path = self.tmp / "config" / "skills.json"
        tax = json.loads(path.read_text(encoding="utf-8"))
        tax["skills"].append({"id": "grasshopper", "name": "Grasshopper", "category": "Software",
                              "programs": ["ID"], "match": ["grasshopper"]})
        path.write_text(json.dumps(tax), encoding="utf-8")
        self.assertEqual([p["name"] for p in self.report()["proposedSkills"]], ["Substance Painter"])

    def test_by_industry(self):
        self.posting("bad-industry", industry="not-an-industry", facts={"requirements": "Rhino."})
        r = self.report()
        self.assertEqual(r["postings"]["byIndustry"]["consumer-products"], 1)
        self.assertEqual(r["postings"]["byIndustry"]["design-studios-agencies"], 1)
        self.assertEqual(r["postings"]["byIndustry"]["software-digital"], 1)     # open-ux; the pending one isn't counted
        self.assertEqual(sum(r["postings"]["byIndustry"].values()), 3)
        self.assertEqual((r["withIndustry"]["count"], r["withIndustry"]["of"]), (3, 5))   # unknown id counts as none
        rhino = self.skill(r, "rhino")["byIndustry"]
        self.assertEqual(rhino["consumer-products"], {"count": 1, "of": 1, "share": None, "smallSample": True})
        self.assertEqual(rhino["software-digital"]["count"], 0)
        self.assertEqual(r["coverage"]["byIndustry"]["design-studios-agencies"]["count"], 1)
        text = skills_report.to_markdown(r, Board(self.tmp))
        self.assertIn("## By industry", text)
        self.assertIn("| Consumer products | 1 | 1 of 1 (small sample) | ", text)
        self.assertIn("| Transportation | 0 | 0 of 0 | none yet |", text)

    def test_missing_industry_list_still_reports(self):
        (self.tmp / "config" / "industries.json").unlink()
        r = self.report()
        self.assertEqual((r["industries"], r["postings"]["byIndustry"]), ([], {}))
        self.assertNotIn("## By industry", skills_report.to_markdown(r, Board(self.tmp)))

    def test_no_tags_yet(self):
        r = self.report()
        self.assertEqual(r["sources"]["skillTags"]["overall"]["count"], 0)
        self.assertEqual(r["unknownSkillIds"], {})
        self.assertEqual(r["proposedSkills"], [])
        self.assertNotIn("Skill tags not in the taxonomy", skills_report.to_markdown(r, Board(self.tmp)))

    def test_small_sample_rule(self):
        r = self.report()
        text = skills_report.to_markdown(r, Board(self.tmp))
        self.assertIn("1 of 2 ID postings (small sample)", text)
        self.assertNotIn("%", text.split("## Top 15")[1].split("## Unmatched")[0])
        for i in range(18):                                    # 2 ID postings -> 20
            self.posting(f"extra-{i:02d}", programs=["ID"], facts={"requirements": "SolidWorks" if i < 4 else "A portfolio."})
        r = self.report()
        sw = self.skill(r, "solidworks")
        self.assertEqual(sw["byProgram"]["ID"], {"count": 5, "of": 20, "share": 0.25, "smallSample": False})
        self.assertTrue(sw["byProgram"]["GD"]["smallSample"])
        self.assertIsNone(sw["byProgram"]["GD"]["share"])
        text = skills_report.to_markdown(r, Board(self.tmp))
        self.assertIn("5 of 20 ID postings (25%)", text)
        self.assertIn("(small sample)", text)

    def test_unmatched_terms(self):
        terms = {t["term"]: t["count"] for t in self.report()["unmatchedTerms"]}
        self.assertEqual(terms.get("Pantone"), 2)
        self.assertEqual(terms.get("Grasshopper Studio"), 1)
        self.assertNotIn("Grasshopper", terms)                 # only seen inside the phrase
        for known in ("Rhino", "SolidWorks", "Illustrator", "Figma", "Sketch", "Familiar"):
            self.assertNotIn(known, terms)

    def test_unmatched_is_capped_and_sorted(self):
        for i in range(60):
            self.posting(f"tool-{i:02d}", facts={"requirements": f"uses Zeta{chr(65 + i % 26)}{i:02d}x daily"})
        terms = self.report()["unmatchedTerms"]
        self.assertEqual(len(terms), 40)
        self.assertEqual(terms[0], {"term": "Pantone", "count": 2})
        self.assertEqual([t["term"].casefold() for t in terms[1:]], sorted(t["term"].casefold() for t in terms[1:]))


class RunTests(Repo):
    def run_main(self, *args):
        return skills_report.main(["--root", str(self.tmp), "--today", TODAY.isoformat(), *args])

    def test_writes_reports_twice_identically_and_changes_no_posting(self):
        before = self.posting_hashes()
        taxonomy = (self.tmp / "config" / "skills.json").read_bytes()
        self.assertEqual(self.run_main(), 0)
        names = ("skills.json", "skills.md")
        first = [(self.tmp / "reports" / n).read_bytes() for n in names]
        self.assertEqual(self.run_main(), 0)
        second = [(self.tmp / "reports" / n).read_bytes() for n in names]
        self.assertEqual(first, second)
        self.assertEqual(self.posting_hashes(), before)
        self.assertEqual((self.tmp / "config" / "skills.json").read_bytes(), taxonomy)
        report = json.loads(first[0])
        self.assertEqual(report["date"], "2026-11-29")
        md = first[1].decode("utf-8")
        for heading in ("## Top 15 skills overall", "## Top 10 skills by program", "## Categories",
                        "## Month by month: top 10 skills", "## Unmatched terms"):
            self.assertIn(heading, md)
        self.assertIn("3 of 4 postings (small sample) have written-up requirements", md)
        self.assertIn("not the full posting text", md)

    def dashboard(self):
        """The Trends > Skills page as the site builder makes it (the page is no longer written to reports/)."""
        import build_site
        self.assertEqual(self.run_main(), 0)
        self.assertFalse((self.tmp / "reports" / "skills.html").exists())
        return build_site.skills_page(self.tmp, Board(self.tmp), TODAY)

    def embedded(self, page):
        import re
        blob = re.search(r'<script id="report-data" type="application/json">(.*?)</script>', page, re.S).group(1)
        return json.loads(blob)

    def test_dashboard_embeds_one_anonymous_row_per_posting(self):
        page = self.dashboard()
        data = self.embedded(page)
        report = json.loads((self.tmp / "reports" / "skills.json").read_text(encoding="utf-8"))
        self.assertNotIn(skills_report.DATA_PLACEHOLDER, page)
        self.assertNotIn("rows", report)                           # rows feed the page only
        self.assertEqual(data["date"], "2026-11-29")
        self.assertEqual([p["id"] for p in data["programs"]], ["ID", "GD", "UX"])
        self.assertEqual(data["programs"][2]["label"], "UI/UX & Digital Product")
        self.assertEqual(data["months"], ["2026-10", "2026-11"])
        self.assertEqual(len(data["rows"]), report["postings"]["counted"])
        names = [s["id"] for s in data["skills"]]
        inds = [i["id"] for i in data["industries"]]
        # recount from the rows and compare with the report's own numbers
        for sid in ("rhino", "figma", "illustrator"):
            full = next(s for s in report["skills"] if s["id"] == sid)
            hits = [r for r in data["rows"] if names.index(sid) in r[4]]
            self.assertEqual(len(hits), full["overall"]["count"], sid)
            for bit, prog in enumerate(("ID", "GD", "UX")):
                self.assertEqual(sum(1 for r in hits if r[0] >> bit & 1), full["byProgram"][prog]["count"], (sid, prog))
            for ind, st in full["byIndustry"].items():
                self.assertEqual(sum(1 for r in hits if r[2] == inds.index(ind)), st["count"], (sid, ind))
        self.assertEqual(sum(1 for r in data["rows"] if r[3] & 1), report["coverage"]["overall"]["count"])
        self.assertEqual(sum(1 for r in data["rows"] if r[2] == -1), 1)            # open-bare has no industry
        self.assertEqual(sorted(len(r) for r in data["rows"]), [5, 5, 5, 5])

    def test_dashboard_is_one_offline_file_without_posting_ids(self):
        page = self.dashboard()
        for outside in ("<link", "src=", "@import", "url(", "//cdn"):          # nothing is loaded from outside
            self.assertNotIn(outside, page)
        for pid in ("open-id", "closed-multi", "open-bare"):       # ids stay in skills.json
            self.assertNotIn(pid, page)

    def test_dashboard_data_cannot_break_out_of_its_script_block(self):
        path = self.tmp / "config" / "skills.json"
        tax = json.loads(path.read_text(encoding="utf-8"))
        tax["skills"].append({"id": "odd", "name": "</script><b>R&D", "category": "Software",
                              "programs": ["ID"], "match": ["oddtool"]})
        path.write_text(json.dumps(tax), encoding="utf-8")
        page = self.dashboard()
        self.assertEqual(page.count("</script>"), 2)
        self.assertEqual(next(s for s in self.embedded(page)["skills"] if s["id"] == "odd")["name"], "</script><b>R&D")

    def test_template_needs_exactly_one_placeholder(self):
        report = skills_report.build_report(self.tmp, TODAY)
        with self.assertRaises(ValueError):
            skills_report.to_html(report, Board(self.tmp), "<html>no data here</html>")

    def test_unmatched_flag_writes_nothing(self):
        self.assertEqual(self.run_main("--unmatched"), 0)
        self.assertFalse((self.tmp / "reports").exists())


class TaxonomyTests(unittest.TestCase):
    def test_real_taxonomy_is_well_formed(self):
        tax = skills_report.load_taxonomy(REPO)
        self.assertEqual(tax["categories"], ["Software", "Making and craft", "Research and strategy",
                                             "Business and communication", "Engineering and production"])
        programs = set(Board(REPO).programs)
        for s in tax["skills"]:
            self.assertRegex(s["id"], r"^[a-z0-9][a-z0-9\-]*$")
            self.assertTrue(s["name"] and (s["match"] or s.get("matchCase")), s["id"])
            self.assertTrue(set(s["programs"]) <= programs, s["id"])

    def test_duplicate_id_is_rejected(self):
        tmp = Path(tempfile.mkdtemp(prefix="skills-tax-"))
        try:
            (tmp / "config").mkdir()
            skill = {"id": "x", "name": "X", "category": "Software", "programs": ["ID"], "match": ["x"]}
            (tmp / "config" / "skills.json").write_text(
                json.dumps({"version": 1, "categories": ["Software"], "skills": [skill, skill]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                skills_report.load_taxonomy(tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
