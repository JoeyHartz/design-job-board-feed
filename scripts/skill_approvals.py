#!/usr/bin/env python3
"""Add or reject proposed skills from a GitHub issue checklist.

Standard library only, no AI. Used by the Skill approvals workflow. The routine
writes skills and tools that have no id yet into a posting's `newSkills` list;
this script turns those into a checklist, and applies the boxes a person ticks.
It is the only script that changes config/skills.json, and only on a tick.

  python3 scripts/skill_approvals.py render
      Writes reports/skill-approvals.md: the body of the "Skills to review"
      issue. Each proposed skill gets one "Add ... as <category>" checkbox per
      category and a Reject checkbox. When postings carry a suggested category
      for the name (`newSkillCategories`), that box comes first and the other
      categories are folded away. Prints the number proposed.

  python3 scripts/skill_approvals.py apply <issue-body-file>
      Does nothing until the "Apply my choices" box at the top is ticked, so
      any number of skills can be decided in one go. Then reads the ticked boxes:
      Add as <category> -> a new entry at the end of config/skills.json, and
                           its id on the tagged postings that proposed it
      Reject            -> the name goes into config/skills-ignored.json and
                           is never proposed again
      More than one box ticked for a skill -> left alone, and reported.
      Only skills that are still proposed are changed. Prints a JSON summary.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import skills_report  # noqa: E402
from build_feed import Board, dump_json, md, parse_date  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
MARKER = "<!-- skill-approvals:v1 -->"
PROPOSING_STATUSES = ("open", "closed", "pending")
SHORT_NAME = 5      # a one-word name this short or shorter is matched with exact capitals only
SUGGESTED = " (suggested)"
APPLY_TEXT = "**Apply my choices**"     # the Skill approvals workflow looks for this text, ticked, before it runs
APPLY_RE = re.compile(r"^\s*[-*]\s+\[([ xX])\]\s+" + re.escape(APPLY_TEXT), re.M)
ADD_RE = re.compile(r"^\s*[-*]\s+\[([ xX])\]\s+Add\s+`([a-z0-9][a-z0-9\-]*)`\s+as\s+(.+?)\s*$", re.M)
REJECT_RE = re.compile(r"^\s*[-*]\s+\[([ xX])\]\s+Reject\s+`([a-z0-9][a-z0-9\-]*)`", re.M)
LIST_END_RE = re.compile(r"\}(\s*)\](\s*)\}(\s*)$")


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")


def ignored_path(root: Path):
    return root / "config" / "skills-ignored.json"


def load_ignored(root: Path):
    """Rejected names, as the list stored in config/skills-ignored.json."""
    try:
        data = json.loads(ignored_path(root).read_text(encoding="utf-8"))
        return [e for e in data.get("ignored", []) if isinstance(e, dict) and isinstance(e.get("name"), str)]
    except (OSError, ValueError, AttributeError):
        return []


def proposals(root: Path):
    """Proposed skills still waiting for a decision, most postings first.

    Each is {"key", "name", "count", "postings", "programs", "exactCase", "suggested"}.
    "suggested" is the category most postings gave the name in `newSkillCategories`
    (a tie goes to the category listed first), or None. Names
    already covered by config/skills.json or rejected before are left out, and
    names that differ only in spelling or punctuation share one entry.
    """
    board = Board(root)
    taxonomy = skills_report.load_taxonomy(root)
    matcher = skills_report.Matcher(taxonomy)
    posts = skills_report.load_postings(root, board, statuses=PROPOSING_STATUSES)
    by_id = {str(d["id"]): d for d in posts}
    skip = {slug(e["name"]) for e in load_ignored(root)}
    merged = {}
    for p in skills_report.proposed_skills(matcher, posts):
        key = slug(p["name"])
        if not key or key in skip or key in matcher.ids:
            continue
        m = merged.setdefault(key, {"key": key, "name": p["name"], "top": p["count"], "postings": set()})
        if p["count"] > m["top"]:
            m["name"], m["top"] = p["name"], p["count"]
        m["postings"] |= set(p["postings"])
    out = []
    for m in merged.values():
        ids = sorted(m["postings"])
        progs = [p for p in board.program_order if any(p in by_id[i]["programs"] for i in ids)]
        name = m["name"]
        votes = {}
        for i in ids:
            given = by_id[i].get("newSkillCategories")
            for n, c in (given.items() if isinstance(given, dict) else ()):
                if isinstance(n, str) and slug(n) == m["key"] and c in taxonomy["categories"]:
                    votes[c] = votes.get(c, 0) + 1
        suggested = max(taxonomy["categories"], key=lambda c: votes.get(c, 0)) if votes else None
        out.append({"key": m["key"], "name": name, "count": len(ids), "postings": ids, "programs": progs,
                    "exactCase": " " not in name and len(name) <= SHORT_NAME, "suggested": suggested})
    out.sort(key=lambda p: (-p["count"], p["name"].casefold()))
    return out, taxonomy, by_id


def render(root: Path, repo_url: str = ""):
    board = Board(root)
    cfg = board.cfg.get("skillApproval", {})
    notify_at = cfg.get("notifyAtPostings", 2)
    items, taxonomy, by_id = proposals(root)
    lines = [MARKER,
             f"<!-- notify: {','.join(p['key'] for p in items if p['count'] >= notify_at)} -->",
             f"**{len(items)} proposed skill{'s' if len(items) != 1 else ''} to review.** "
             "These are skills and tools that postings asked for and that aren't in `config/skills.json` yet. "
             "To add one, tick the box for the kind of skill it is. Tick **Reject** to stop it being proposed. "
             "Tick one box per skill, for as many skills as you like; nothing happens yet. "
             "When you're done, tick **Apply my choices** below. Everything you ticked is applied together "
             "about a minute later and this list refreshes. Skills you leave unticked stay here.", ""]
    if not items:
        lines.append("Nothing to review right now.")
        return "\n".join(lines) + "\n", 0
    lines += [f"- [ ] {APPLY_TEXT}", ""]
    link = (lambda path: f"{repo_url}/blob/main/{path}") if repo_url else None
    for p in items:
        n = p["count"]
        per_prog = ", ".join(f"{sum(1 for i in p['postings'] if g in by_id[i]['programs'])} {g}" for g in p["programs"])
        lines += [f"### {md(p['name'])}", "",
                  f"Asked for by {n} posting{'s' if n != 1 else ''} ({per_prog}):", ""]
        for i in p["postings"][:5]:
            d = by_id[i]
            text = f"{md(d.get('company'))}: {md(d.get('title'))}"
            lines.append(f"- {'[' + text + '](' + str(d.get('url')) + ')' if d.get('url') else text}")
        if n > 5:
            lines.append(f"- and {n - 5} more")
        lines.append("")
        if p["exactCase"]:
            lines += [f"> Short name: it will only match written exactly as \"{md(p['name'])}\", capitals included, "
                      "so it can't match inside ordinary text.", ""]
        if p["suggested"]:
            lines += [f"- [ ] Add `{p['key']}` as {p['suggested']}{SUGGESTED}",
                      f"- [ ] Reject `{p['key']}`", "",
                      "<details><summary>Add it as another kind of skill</summary>", ""]
            lines += [f"- [ ] Add `{p['key']}` as {c}" for c in taxonomy["categories"] if c != p["suggested"]]
            lines += ["", "</details>", ""]
        else:
            lines += [f"- [ ] Add `{p['key']}` as {c}" for c in taxonomy["categories"]]
            lines += [f"- [ ] Reject `{p['key']}`", ""]
    lines += [f"- [ ] {APPLY_TEXT}", "", "---",
              "Adding a skill writes a simple entry that matches its name as a whole word. To give it other "
              "spellings or exclusions afterwards, edit "
              + (f"[config/skills.json]({link('config/skills.json')})" if link else "`config/skills.json`") + " by hand."]
    return "\n".join(lines) + "\n", len(items)


def parse(body: str):
    """Return ({key: [categories ticked]}, {keys ticked Reject})."""
    add, reject = {}, set()
    for mark, key, category in ADD_RE.findall(body or ""):
        if mark.lower() == "x":
            category = category.strip()
            add.setdefault(key, []).append(category[:-len(SUGGESTED)].strip() if category.endswith(SUGGESTED) else category)
    for mark, key in REJECT_RE.findall(body or ""):
        if mark.lower() == "x":
            reject.add(key)
    return add, reject


def waiting(body: str):
    """True when the list has an "Apply my choices" box and it isn't ticked yet.

    A list from before that box existed has none, and is applied as it is.
    """
    marks = APPLY_RE.findall(body or "")
    return bool(marks) and not any(m.lower() == "x" for m in marks)


def entry_text(entry):
    """One skill in the same hand-editable layout as the rest of config/skills.json."""
    j = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    items = list(entry.items())
    rows = [f"      {j(k)}: {j(v)}{',' if i < len(items) - 1 else ''}" for i, (k, v) in enumerate(items)]
    return "    {\n" + "\n".join(rows) + "\n    }"


def add_to_taxonomy(root: Path, entries):
    """Append entries to config/skills.json without reformatting what is already there."""
    path = root / "config" / "skills.json"
    text = path.read_text(encoding="utf-8")
    m = LIST_END_RE.search(text)
    if not m:
        raise ValueError("config/skills.json doesn't end with the skills list; add the skills by hand")
    new = text[:m.start()] + "},\n" + ",\n".join(entry_text(e) for e in entries) + "\n  ]\n}\n"
    data = json.loads(new)                                   # must still be valid JSON
    ids = [s["id"] for s in data["skills"]]
    if len(set(ids)) != len(ids) or [s["id"] for s in data["skills"][-len(entries):]] != [e["id"] for e in entries]:
        raise ValueError("adding these skills would break config/skills.json; add them by hand")
    path.write_text(new, encoding="utf-8")


SKILLS_LINE_RE = re.compile(r'^(\s*"skills": )\[[^\n]*?\](,?)$', re.M)


def tag_proposers(root: Path, new_ids):
    """Give an added skill's id to the tagged postings that proposed it.

    `new_ids` maps slug(proposed name) -> the new skill id. A posting that named
    the skill in `newSkills` and has a `skills` list gets the id appended, so the
    report counts it even when its requirements text doesn't name the tool.
    Only the one `skills` line changes. Returns the number of postings changed.
    """
    board = Board(root)
    base = root / board.paths["postings"]
    changed = 0
    for path in sorted(base.rglob("*.json")):
        if board.paths["errors"] in path.relative_to(base).parts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
            d = json.loads(text)
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        if not isinstance(d, dict) or not isinstance(d.get("skills"), list) or not isinstance(d.get("newSkills"), list):
            continue
        add = [new_ids[slug(n)] for n in d["newSkills"] if isinstance(n, str) and slug(n) in new_ids]
        skills = d["skills"] + [i for i in dict.fromkeys(add) if i not in d["skills"]]
        if skills == d["skills"]:
            continue
        d["skills"] = skills
        line = json.dumps(skills, ensure_ascii=False)
        new = SKILLS_LINE_RE.sub(lambda m: m.group(1) + line + m.group(2), text, count=1)
        try:
            ok = json.loads(new) == d
        except ValueError:
            ok = False
        path.write_text(new if ok else dump_json(d), encoding="utf-8")
        changed += 1
    return changed


def apply(root: Path, body: str, today: dt.date, approver: str = "a person"):
    add, reject = parse(body)
    items, taxonomy, _ = proposals(root)
    by_key = {p["key"]: p for p in items}
    done = {"added": [], "rejected": [], "conflicts": [], "notProposed": [], "badCategory": []}
    if waiting(body):
        return dict(done, waiting=True)
    entries, rejected = [], []
    for key in sorted(set(add) | reject):
        cats = add.get(key, [])
        if len(cats) + (key in reject) > 1:
            done["conflicts"].append(key)
        elif key not in by_key:
            done["notProposed"].append(key)
        elif key in reject:
            rejected.append(by_key[key])
            done["rejected"].append(key)
        elif cats[0] not in taxonomy["categories"]:
            done["badCategory"].append(key)
        else:
            p = by_key[key]
            entry = {"id": key, "name": p["name"], "category": cats[0], "programs": p["programs"]}
            if p["exactCase"]:
                entry.update(match=[], matchCase=[p["name"]])
            else:
                entry["match"] = [p["name"].casefold()]
            entries.append(entry)
            done["added"].append(key)
    if entries:
        add_to_taxonomy(root, entries)
        done["postingsTagged"] = tag_proposers(root, {e["id"]: e["id"] for e in entries})
    if rejected:
        ignored = load_ignored(root)
        ignored += [{"name": p["name"], "rejected": today.isoformat(), "by": approver} for p in rejected]
        ignored.sort(key=lambda e: e["name"].casefold())
        ignored_path(root).write_text(dump_json({"version": 1, "ignored": ignored}), encoding="utf-8")
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render")
    r.add_argument("--repo-url", default="")
    a_ = sub.add_parser("apply")
    a_.add_argument("body_file")
    a_.add_argument("--approver", default="a person")
    for s in (r, a_):
        s.add_argument("--today", help="YYYY-MM-DD; for tests only")
        s.add_argument("--root", default=str(DEFAULT_ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    board = Board(root)
    today = parse_date(a.today) if a.today else dt.datetime.now(board.tz).date()
    if a.cmd == "render":
        text, n = render(root, a.repo_url)
        (root / "reports").mkdir(exist_ok=True)
        (root / "reports" / "skill-approvals.md").write_text(text, encoding="utf-8")
        print(n)
    else:
        body = Path(a.body_file).read_text(encoding="utf-8")
        print(json.dumps(apply(root, body, today, a.approver)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
