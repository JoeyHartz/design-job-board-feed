#!/usr/bin/env python3
"""Report which skills and tools employers ask for, by program and over time.

Standard library only, no AI: the same postings always give the same report.
Run by the maintenance Action every Monday. It reads every approved posting
(open and closed, including the archive) and combines two sources per posting:
the skill tags in its `skills` list, chosen by the routine when it read the
posting, and keyword matches of config/skills.json against our own write-up
(title, note and facts). It writes:

  reports/skills.json   machine-readable counts
  reports/skills.md     the same as a readable page
  reports/skills.html   the same as a dashboard with charts (one file, works offline),
                        built from the template scripts/skills_dashboard.html

It never changes a posting and never changes config/skills.json (only
skill_approvals.py does, when a person ticks a box in the "Skills to review" issue). The board
stores no original posting text, so the report reflects only what was written
up in each posting's title, note and facts.

  python3 scripts/skills_report.py              # writes both report files
  python3 scripts/skills_report.py --unmatched  # only prints frequent terms no skill matches
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_feed import Board, dump_json, md, parse_date  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_TEMPLATE = Path(__file__).resolve().parent / "skills_dashboard.html"
DATA_PLACEHOLDER = "__REPORT_JSON__"
COUNTED_STATUSES = ("open", "closed")     # pending, hidden and error postings are left out
TEXT_FACTS = ("summary", "duties", "requirements")
SMALL_SAMPLE = 20                         # below this many postings, no percentage is shown
UNMATCHED_LIMIT = 40
UNKNOWN_MONTH = "unknown"

# Words that are capitalized in requirements but are not skills or tools.
# Compared in lowercase. Edit freely; this list only affects "Unmatched terms".
STOP_WORDS = frozenset("""
a an and are as at be by for from in is it of on or the to with without no not must can may will
jan feb mar apr may jun jul aug sep sept oct nov dec january february march april june july august
september october november december spring summer fall autumn winter monday tuesday wednesday thursday friday
us usa u.s uk eu canada english french german italian spanish dutch mandarin chinese japanese korean
ba bs bfa bdes ma ms mfa mdes mba phd gpa pdf cv id gd ux ui ux/ui ui/ux hci cs it hr pc mac ipad
bachelor bachelors master masters associate degree diploma student students graduate graduates grad grads
junior juniors senior seniors sophomore sophomores freshman undergrad undergraduate enrolled pursuing
currently current recent completed graduating graduation portfolio resume experience internship intern
co-op design designer industrial graphic product interaction transportation automotive fashion furniture
footwear apparel art arts fine strong basic working knowledge familiarity interest ability skills
preferred required plus bonus eligible authorized authorization sponsorship visa opt cpt f-1 h-1b
hybrid remote on-site onsite full-time part-time linkedin posting asks open one two three four five
2d 3d 2d/3d some good also other similar related relevant equivalent any all each both either only
i ii iii b2 b2+ c1 bac+4 bac+5 pdo hq stem final background nyc familiar proficient proficiency
""".split())


# --------------------------------------------------------------------------
# Taxonomy and matching
# --------------------------------------------------------------------------

def load_taxonomy(root: Path):
    with open(root / "config" / "skills.json", encoding="utf-8") as fh:
        tax = json.load(fh)
    seen = set()
    for s in tax["skills"]:
        if s["id"] in seen:
            raise ValueError(f"config/skills.json: skill id used twice: {s['id']}")
        seen.add(s["id"])
        if s["category"] not in tax["categories"]:
            raise ValueError(f"config/skills.json: {s['id']} has an unknown category: {s['category']}")
    return tax


def clean(text):
    """One line of text with plain apostrophes and single spaces."""
    text = "" if text is None else str(text)
    return " ".join(text.replace("’", "'").replace("‘", "'").split())


def phrase_regex(terms, flags=re.IGNORECASE):
    """Whole-word match for any of the terms. A space in a term also matches a hyphen."""
    parts = []
    for term in sorted({clean(t) for t in terms if clean(t)}, key=lambda t: (-len(t), t)):
        parts.append(r"[\s\-]+".join(re.escape(w) for w in term.split(" ")))
    if not parts:
        return None
    return re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(parts) + r")(?![A-Za-z0-9])", flags)


def blank(text, spans):
    """Replace each (start, end) span with '|' so nothing matches in or across it."""
    for start, end in sorted(spans, reverse=True):
        text = text[:start] + "|" * (end - start) + text[end:]
    return text


LIST_SEP = r"\s*(?:,\s*(?:and|or)\b|,|/|&|\band\b|\bor\b)\s*"
SEP_BEFORE = re.compile(LIST_SEP + r"$", re.IGNORECASE)
SEP_AFTER = re.compile(r"^" + LIST_SEP, re.IGNORECASE)


class Matcher:
    """Finds taxonomy skills in text.

    Per skill, in config/skills.json:
      match         terms, matched as whole words or phrases, ignoring case
      matchCase     terms that must match with exactly these capitals ("Unity", "NX")
      exclude       phrases that contain a match term but mean something else
      skipTitle     true: don't look for this skill in a posting's title
      softwareList  exact-case names that count only when they sit next to
                    another software name in a list ("Figma or Sketch")
    """

    def __init__(self, taxonomy):
        self.skills = taxonomy["skills"]
        self.ids = {s["id"] for s in self.skills}
        self.rules = []
        for s in self.skills:
            self.rules.append((s, phrase_regex(s.get("match", [])), phrase_regex(s.get("exclude", [])),
                               phrase_regex(s.get("softwareList", []), flags=0),
                               phrase_regex(s.get("matchCase", []), flags=0)))

    def _spans(self, text, rule):
        _, rx, ex, _, cased = rule
        if ex is not None:
            text = blank(text, [m.span() for m in ex.finditer(text)])
        return [m.span() for r in (rx, cased) if r is not None for m in r.finditer(text)]

    def find(self, text, is_title=False):
        """Return ({skill id}, text with every match blanked out)."""
        text = clean(text)
        rules = [r for r in self.rules if not (is_title and r[0].get("skipTitle"))]
        software = [sp for r in rules if r[0]["category"] == "Software" for sp in self._spans(text, r)]
        starts = {a for a, _ in software}
        ends = {b for _, b in software}
        found, listed = set(), []
        for s, _, _, sl, _ in rules:
            if sl is None:
                continue
            for m in sl.finditer(text):
                before = SEP_BEFORE.search(text[:m.start()])
                after = SEP_AFTER.search(text[m.end():])
                if (before and before.start() in ends) or (after and m.end() + after.end() in starts):
                    found.add(s["id"])
                    listed.append(m.span())
        text = blank(text, listed)
        used = list(listed)
        for rule in rules:
            spans = self._spans(text, rule)
            if spans:
                found.add(rule[0]["id"])
                used += spans
        return found, blank(text, used)

    def keyword_skills(self, d):
        """Skill ids matched in a posting's title, note and facts."""
        facts = d.get("facts") if isinstance(d.get("facts"), dict) else {}
        found = self.find(d.get("title"), is_title=True)[0] | self.find(d.get("note"))[0]
        for key in TEXT_FACTS:
            found |= self.find(facts.get(key))[0]
        return found

    def tagged_skills(self, d):
        """(valid ids, unknown ids) from a posting's `skills` list; (None, []) when it has no list."""
        if not isinstance(d.get("skills"), list):
            return None, []
        names = [s if isinstance(s, str) else json.dumps(s, ensure_ascii=False) for s in d["skills"]]
        return {n for n in names if n in self.ids}, sorted({n for n in names if n not in self.ids})

    def posting_skills(self, d):
        """Skill ids for one posting: its skill tags together with keyword matches."""
        return self.keyword_skills(d) | (self.tagged_skills(d)[0] or set())


# --------------------------------------------------------------------------
# Postings
# --------------------------------------------------------------------------

def load_postings(root: Path, board: Board, statuses=COUNTED_STATUSES):
    """Approved postings (open or closed), sorted by id. Skips _errors and unreadable files."""
    base = root / board.paths["postings"]
    out = []
    for p in sorted(base.rglob("*.json")):
        if board.paths["errors"] in p.relative_to(base).parts:
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if not isinstance(d, dict) or d.get("status") not in statuses:
            continue
        if not isinstance(d.get("programs"), list):
            continue
        d.setdefault("id", p.stem)
        out.append(d)
    out.sort(key=lambda d: str(d["id"]))
    return out


def load_industries(root: Path):
    """[{id, name}] from config/industries.json, or [] when the file is missing or unreadable."""
    try:
        data = json.loads((root / "config" / "industries.json").read_text(encoding="utf-8"))
        return [{"id": i["id"], "name": i.get("name", i["id"])} for i in data["industries"]]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def requirements_text(d):
    facts = d.get("facts") if isinstance(d.get("facts"), dict) else {}
    return clean(facts.get("requirements"))


def month_of(d):
    date = parse_date(d.get("firstSeen"))
    return date.strftime("%Y-%m") if date else UNKNOWN_MONTH


# --------------------------------------------------------------------------
# Unmatched terms
# --------------------------------------------------------------------------

TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+#&.'\-]*")


def _tokens(text):
    """(word, start, end) for each word, without trailing punctuation or possessive 's."""
    out = []
    for m in TOKEN_RE.finditer(text):
        word = m.group().rstrip(".'-&")
        if word.endswith("'s"):
            word = word[:-2]
        if word:
            out.append((word, m.start(), m.start() + len(word)))
    return out


def _capitalized(word):
    return any(c.isupper() for c in word) and any(c.isalpha() for c in word)


def _skip(key):
    """Single letters, stop words, and hyphenated words that start with one ("Junior-status")."""
    return len(key) < 2 or key in STOP_WORDS or key.split("-")[0] in STOP_WORDS


def unmatched_terms(matcher: Matcher, texts, limit=UNMATCHED_LIMIT):
    """Most frequent capitalized words and two-word phrases that no skill matches.

    Counts each term once per text. A word that shows up in lowercase at least
    as often as capitalized is treated as an ordinary word and dropped.
    """
    caps, lower, pairs = Counter(), Counter(), Counter()
    shown = {}
    for text in texts:
        rest = matcher.find(text)[1]
        toks = _tokens(rest)
        seen_caps, seen_pairs = set(), set()
        for i, (word, start, end) in enumerate(toks):
            key = word.casefold()
            if not _capitalized(word):
                lower[key] += 1
                continue
            if _skip(key):
                continue
            seen_caps.add(key)
            shown.setdefault(key, word)
            if i + 1 < len(toks):
                nxt, nstart, _ = toks[i + 1]
                if _capitalized(nxt) and not _skip(nxt.casefold()) and rest[end:nstart] == " ":
                    pair = f"{key} {nxt.casefold()}"
                    seen_pairs.add(pair)
                    shown.setdefault(pair, f"{word} {nxt}")
        caps.update(seen_caps)
        pairs.update(seen_pairs)
    terms = dict(pairs)
    for key, n in caps.items():
        if lower[key] >= n:
            continue
        if any(pn == n and key in pair.split(" ") for pair, pn in pairs.items()):
            continue      # only ever seen as part of that two-word phrase
        terms[key] = n
    ranked = sorted(terms.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return [{"term": shown[key], "count": n} for key, n in ranked]


# --------------------------------------------------------------------------
# Proposed skills
# --------------------------------------------------------------------------

def ignored_names(root: Path):
    """Lowercase names a person rejected in the "Skills to review" issue (config/skills-ignored.json)."""
    try:
        data = json.loads((root / "config" / "skills-ignored.json").read_text(encoding="utf-8"))
        return {clean(e["name"]).casefold() for e in data.get("ignored", [])
                if isinstance(e, dict) and isinstance(e.get("name"), str)}
    except (OSError, ValueError, AttributeError):
        return set()


def proposed_skills(matcher: Matcher, posts, ignored=frozenset()):
    """Names from postings' `newSkills` lists that the taxonomy still doesn't cover.

    The routine writes a name there when a posting asks for a skill or tool with
    no id. Once a person adds it to config/skills.json (as an id or a match
    term) or rejects it, it drops off this list. Most postings first, then by name.
    """
    seen, spellings = {}, {}
    for d in posts:
        names = d.get("newSkills") if isinstance(d.get("newSkills"), list) else []
        for name in sorted({clean(n) for n in names if isinstance(n, str) and clean(n)}):
            key = name.casefold()
            if key in ignored or key in matcher.ids or matcher.find(name)[0]:
                continue
            seen.setdefault(key, set()).add(str(d["id"]))
            spellings.setdefault(key, Counter())[name] += 1
    out = []
    for key, ids in seen.items():
        name = sorted(spellings[key].items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        out.append({"name": name, "count": len(ids), "postings": sorted(ids)})
    out.sort(key=lambda p: (-p["count"], p["name"].casefold()))
    return out


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------

def stat(count, of):
    small = of < SMALL_SAMPLE
    return {"count": count, "of": of, "share": None if small else round(count / of, 4), "smallSample": small}


def build_report(root: Path, today: dt.date):
    board = Board(root)
    taxonomy = load_taxonomy(root)
    matcher = Matcher(taxonomy)
    posts = load_postings(root, board)
    programs = list(board.program_order)
    industries = load_industries(root)
    industry_ids = {i["id"] for i in industries}

    rows, unknown = [], {}
    for d in posts:
        keywords = matcher.keyword_skills(d)
        tags, bad = matcher.tagged_skills(d)
        if bad:
            unknown[str(d["id"])] = bad
        rows.append({"id": str(d["id"]), "programs": [p for p in programs if p in d["programs"]],
                     "month": month_of(d), "skills": keywords | (tags or set()),
                     "industry": d.get("industry") if d.get("industry") in industry_ids else None,
                     "hasRequirements": bool(requirements_text(d)),
                     "tagged": tags is not None, "keywords": bool(keywords)})
    months = sorted({r["month"] for r in rows})
    groups = {"overall": rows,
              "byProgram": {p: [r for r in rows if p in r["programs"]] for p in programs},
              "byIndustry": {i["id"]: [r for r in rows if r["industry"] == i["id"]] for i in industries},
              "byMonth": {m: [r for r in rows if r["month"] == m] for m in months}}

    def breakdown(hit):
        return {"overall": stat(sum(1 for r in rows if hit(r)), len(rows)),
                "byProgram": {p: stat(sum(1 for r in g if hit(r)), len(g)) for p, g in groups["byProgram"].items()},
                "byMonth": {m: stat(sum(1 for r in g if hit(r)), len(g)) for m, g in groups["byMonth"].items()},
                "byIndustry": {i: stat(sum(1 for r in g if hit(r)), len(g)) for i, g in groups["byIndustry"].items()}}

    def by_program_month(hit):
        return {p: {m: stat(sum(1 for r in g if r["month"] == m and hit(r)), sum(1 for r in g if r["month"] == m))
                    for m in months} for p, g in groups["byProgram"].items()}

    skills = []
    for s in taxonomy["skills"]:
        hit = lambda r, i=s["id"]: i in r["skills"]  # noqa: E731
        skills.append({"id": s["id"], "name": s["name"], "category": s["category"],
                       "programs": s.get("programs", []), **breakdown(hit),
                       "byProgramMonth": by_program_month(hit)})
    skills.sort(key=lambda s: (-s["overall"]["count"], s["name"].casefold(), s["id"]))

    by_cat = {c: {s["id"] for s in taxonomy["skills"] if s["category"] == c} for c in taxonomy["categories"]}
    categories = [{"name": c, "skills": len(ids), **breakdown(lambda r, ids=ids: bool(r["skills"] & ids))}
                  for c, ids in by_cat.items()]

    return {
        "date": today.isoformat(),
        "taxonomyVersion": taxonomy.get("version"),
        "smallSampleBelow": SMALL_SAMPLE,
        "postings": {"counted": len(rows),
                     "byProgram": {p: len(g) for p, g in groups["byProgram"].items()},
                     "byMonth": {m: len(g) for m, g in groups["byMonth"].items()},
                     "byIndustry": {i: len(g) for i, g in groups["byIndustry"].items()}},
        "industries": industries,
        "withIndustry": stat(sum(1 for r in rows if r["industry"]), len(rows)),
        # One anonymous row per counted posting, for the dashboard (not written to skills.json).
        "rows": [{"programs": r["programs"], "month": r["month"], "industry": r["industry"],
                  "hasRequirements": r["hasRequirements"], "tagged": r["tagged"],
                  "skills": sorted(r["skills"])} for r in rows],
        "coverage": breakdown(lambda r: r["hasRequirements"]),
        "withAnySkill": breakdown(lambda r: bool(r["skills"])),
        "sources": {"skillTags": breakdown(lambda r: r["tagged"]),
                    "keywordMatch": breakdown(lambda r: r["keywords"]),
                    "both": breakdown(lambda r: r["tagged"] and r["keywords"]),
                    "neither": breakdown(lambda r: not r["tagged"] and not r["keywords"])},
        "unknownSkillIds": unknown,
        "skills": skills,
        "categories": categories,
        "proposedSkills": proposed_skills(matcher, posts, ignored_names(root)),
        "noSkillMatched": [r["id"] for r in rows if not r["skills"]],
        "unmatchedTerms": unmatched_terms(matcher, [t for t in map(requirements_text, posts) if t]),
    }


def show(st, noun=""):
    """'41 of 180 ID postings (23%)', or '(small sample)' with no percentage for a small group."""
    of = f"{st['of']} {noun}".strip()
    if st["of"] == 0:
        return f"0 of 0 {noun}".strip()
    tail = "small sample" if st["smallSample"] else f"{st['share'] * 100:.0f}%"
    return f"{st['count']} of {of} ({tail})"


def to_markdown(report, board: Board):
    programs = list(report["postings"]["byProgram"])
    months = list(report["postings"]["byMonth"])
    skills = [s for s in report["skills"] if s["overall"]["count"] > 0]
    cov = report["coverage"]
    src = report["sources"]
    lines = [f"# Skills employers ask for: {report['date']}", "",
             f"Generated by the maintenance Action from {report['postings']['counted']} approved postings "
             f"(open and closed; pending and hidden ones are left out): "
             + ", ".join(f"{report['postings']['byProgram'][p]} {p}" for p in programs)
             + ". A posting open to more than one program counts toward each.", "",
             f"**Coverage: {show(cov['overall'], 'postings')} have written-up requirements, and "
             f"{show(src['skillTags']['overall'], 'postings')} have skill tags** chosen by reading the posting. "
             "This report reflects the requirements we wrote up for each posting, not the full posting text, "
             "so it undercounts skills wherever requirements and tags weren't recorded. Read the counts as "
             "\"at least this many\".", "",
             "| Program | Postings | With requirements | With skill tags | With keyword matches | With both "
             "| With at least one skill |", "|---|---:|---|---|---|---|---|"]
    for p in programs:
        lines.append(f"| {md(board.programs[p]['label'])} ({p}) | {report['postings']['byProgram'][p]} | "
                     f"{show(cov['byProgram'][p])} | {show(src['skillTags']['byProgram'][p])} | "
                     f"{show(src['keywordMatch']['byProgram'][p])} | {show(src['both']['byProgram'][p])} | "
                     f"{show(report['withAnySkill']['byProgram'][p])} |")
    lines += [f"| All | {report['postings']['counted']} | {show(cov['overall'])} | "
              f"{show(src['skillTags']['overall'])} | {show(src['keywordMatch']['overall'])} | "
              f"{show(src['both']['overall'])} | {show(report['withAnySkill']['overall'])} |", "",
              "A posting's skills are its tags and its keyword matches together; each skill counts once per posting. "
              "\"With skill tags\" counts postings that were read and tagged, including any where the posting "
              "named no skills.", "",
              f"Groups with fewer than {report['smallSampleBelow']} postings are marked \"small sample\" "
              "and show no percentage.", ""]

    lines += ["## Top 15 skills overall", "", "| # | Skill | Category | Postings |", "|---:|---|---|---|"]
    for i, s in enumerate(skills[:15], 1):
        lines.append(f"| {i} | {md(s['name'])} | {md(s['category'])} | {show(s['overall'], 'postings')} |")
    lines.append("")

    lines += ["## Top 10 skills by program", ""]
    for p in programs:
        ranked = sorted((s for s in skills if s["byProgram"][p]["count"] > 0),
                        key=lambda s: (-s["byProgram"][p]["count"], s["name"].casefold(), s["id"]))[:10]
        lines += [f"### {md(board.programs[p]['label'])} ({p})", ""]
        if not ranked:
            lines += ["No skills matched.", ""]
            continue
        lines += ["| # | Skill | Postings |", "|---:|---|---|"]
        for i, s in enumerate(ranked, 1):
            lines.append(f"| {i} | {md(s['name'])} | {show(s['byProgram'][p], p + ' postings')} |")
        lines.append("")

    lines += ["## Categories", "", "Postings that mention at least one skill in the category.", "",
              "| Category | Overall | " + " | ".join(programs) + " |", "|---|---|" + "---|" * len(programs)]
    for c in report["categories"]:
        lines.append(f"| {md(c['name'])} | {show(c['overall'])} | "
                     + " | ".join(show(c["byProgram"][p]) for p in programs) + " |")
    lines.append("")

    if report["industries"]:
        ind = report["withIndustry"]
        lines += ["## By industry", "",
                  f"{show(ind, 'postings')} have an industry. The top skills are counts of postings in that "
                  "industry that ask for the skill; most industries are small samples for now, so compare the "
                  "counts with the \"With requirements\" column before reading much into them.", "",
                  "| Industry | Postings | With requirements | Top 5 skills |", "|---|---:|---|---|"]
        for i in report["industries"]:
            n = report["postings"]["byIndustry"][i["id"]]
            top = sorted((s for s in report["skills"] if s["byIndustry"][i["id"]]["count"] > 0),
                         key=lambda s: (-s["byIndustry"][i["id"]]["count"], s["name"].casefold(), s["id"]))[:5]
            lines.append(f"| {md(i['name'])} | {n} | {show(cov['byIndustry'][i['id']])} | "
                         + (", ".join(f"{md(s['name'])} ({s['byIndustry'][i['id']]['count']})" for s in top) or "none yet")
                         + " |")
        lines.append("")

    lines += ["## Month by month: top 10 skills", "",
              "By the month each posting was first found. With only a few months of data, treat these as "
              "snapshots rather than trends.", "",
              "| Skill | " + " | ".join(months) + " |", "|---|" + "---|" * len(months)]
    for s in skills[:10]:
        lines.append(f"| {md(s['name'])} | " + " | ".join(show(s["byMonth"][m]) for m in months) + " |")
    lines.append("")

    lines += ["## Proposed skills", "",
              "Skills and tools the routine saw a posting ask for that have no entry in `config/skills.json` yet "
              "(number of postings in brackets). Add or reject them by ticking boxes in the \"Skills to review\" "
              "GitHub issue; see \"Adding skills as new ones appear\" in `README.md`. A name drops off this "
              "list once it is added or rejected.", ""]
    proposed = report["proposedSkills"]
    lines += [", ".join(f"{md(p['name'])} ({p['count']})" for p in proposed) if proposed else "None.", ""]

    lines += ["## Unmatched terms", "",
              "Capitalized words and two-word phrases in the written-up requirements that no skill in "
              "`config/skills.json` matches, most frequent first (number of postings in brackets). "
              "Review these and add any real skills or tools to `config/skills.json` by hand.", ""]
    terms = report["unmatchedTerms"]
    lines += [", ".join(f"{md(t['term'])} ({t['count']})" for t in terms) if terms else "None.", ""]

    lines += ["## Postings with no skill matched", "",
              f"{len(report['noSkillMatched'])} of {report['postings']['counted']} postings. "
              "Their ids are listed in `reports/skills.json` under `noSkillMatched`.", ""]
    if report["unknownSkillIds"]:
        lines += ["## Skill tags not in the taxonomy", "",
                  "These tags are ignored until the id is fixed in the posting or added to `config/skills.json`.", "",
                  "| Posting | Unknown ids |", "|---|---|"]
        lines += [f"| {md(pid)} | {md(', '.join(ids))} |" for pid, ids in sorted(report["unknownSkillIds"].items())]
        lines.append("")
    return "\n".join(lines)


def to_html(report, board: Board, template: str):
    """The dashboard page: the template with the report's numbers embedded.

    It carries one anonymous row per posting (programs, month, industry and skill
    indexes) so the page can count for any mix of filters. Posting ids, titles,
    companies and the unmatched-terms list are left out.
    """
    skill_index = {s["id"]: i for i, s in enumerate(report["skills"])}
    programs = list(report["postings"]["byProgram"])
    months = list(report["postings"]["byMonth"])
    industry_index = {i["id"]: n for n, i in enumerate(report["industries"])}
    data = {
        "date": report["date"],
        "smallSampleBelow": report["smallSampleBelow"],
        "boardName": board.cfg.get("name", "job board"),
        "programs": [{"id": p, "label": board.programs[p]["label"]} for p in programs],
        "months": months,
        "industries": report["industries"],
        "categories": [c["name"] for c in report["categories"]],
        "skills": [{"id": s["id"], "name": s["name"], "category": s["category"]} for s in report["skills"]],
        "proposedSkills": [{"name": p["name"], "count": p["count"]} for p in report["proposedSkills"]],
        # One row per posting, with no ids or names: [program bits, month index, industry index or -1,
        # flags (1 = has requirements, 2 = has skill tags), [skill indexes]]. The page counts from these.
        "rows": [[sum(1 << programs.index(p) for p in r["programs"]), months.index(r["month"]),
                  industry_index.get(r["industry"], -1), int(r["hasRequirements"]) + 2 * int(r["tagged"]),
                  sorted(skill_index[s] for s in r["skills"])] for r in report["rows"]],
    }
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    # Safe inside a <script> block whatever a skill or program is called.
    blob = blob.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    if template.count(DATA_PLACEHOLDER) != 1:
        raise ValueError(f"the dashboard template must contain {DATA_PLACEHOLDER} exactly once")
    return template.replace(DATA_PLACEHOLDER, blob)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--unmatched", action="store_true",
                    help="only print the unmatched terms; write nothing")
    ap.add_argument("--today", help="YYYY-MM-DD; for tests only")
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    board = Board(root)
    today = parse_date(a.today) if a.today else dt.datetime.now(board.tz).date()
    report = build_report(root, today)
    if a.unmatched:
        for t in report["unmatchedTerms"]:
            print(f"{t['count']:4d}  {t['term']}")
        return 0
    out = root / "reports"
    out.mkdir(exist_ok=True)
    # The per-posting rows only feed the dashboard; they would triple the size of skills.json.
    (out / "skills.json").write_text(dump_json({k: v for k, v in report.items() if k != "rows"}), encoding="utf-8")
    (out / "skills.md").write_text(to_markdown(report, board) + "\n", encoding="utf-8")
    (out / "skills.html").write_text(to_html(report, board, DASHBOARD_TEMPLATE.read_text(encoding="utf-8")),
                                     encoding="utf-8")
    cov = report["coverage"]["overall"]
    print(f"# {report['postings']['counted']} postings counted, {cov['count']} with requirements, "
          f"{len(report['noSkillMatched'])} with no skill matched")
    return 0


if __name__ == "__main__":
    sys.exit(main())
