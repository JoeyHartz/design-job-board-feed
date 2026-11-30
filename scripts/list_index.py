#!/usr/bin/env python3
"""Print a compact index of every posting and watchlist entry.

The daily routine reads this instead of opening every file. One line per file,
tab-separated. Includes archived, inactive and error files so duplicates can
be spotted.

  python3 scripts/list_index.py              # postings and watchlist
  python3 scripts/list_index.py postings     # postings only
  python3 scripts/list_index.py watchlist    # watchlist only
  python3 scripts/list_index.py recheck      # open postings due for a re-check today
  python3 scripts/list_index.py searches     # the search entries to check today
  python3 scripts/list_index.py skills       # the skill ids to tag postings with
  python3 scripts/list_index.py industries   # the industry ids, and the rules for choosing one
  python3 scripts/list_index.py employers    # employers already on the board, with the company names under each
"""

import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent


def config():
    return json.loads((ROOT / "config" / "board.json").read_text(encoding="utf-8"))


def rows(top):
    for p in sorted((ROOT / top).rglob("*.json")):
        rel = p.relative_to(ROOT).as_posix()
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                raise ValueError
        except (ValueError, UnicodeDecodeError):
            yield rel, None
            continue
        yield rel, d


def clean(v):
    if isinstance(v, list):
        v = "+".join(map(str, v))
    return str(v if v is not None else "").replace("\t", " ").replace("\n", " ")


def host(url):
    try:
        return (urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return ""


def recheck():
    t = config()["thresholds"]
    skip = t.get("recheckSkipHosts", [])
    due = []
    for rel, d in rows("postings"):
        if not d or d.get("status") != "open" or "_errors" in rel:
            continue
        h = host(d.get("url"))
        if any(h == s or h.endswith("." + s) for s in skip):
            continue
        due.append((last_attempt(d), d.get("firstSeen") or "", d.get("id", ""), d, rel))
    due.sort(key=lambda x: x[:3])
    n = t.get("recheckPerRun", 25)
    cols = ["id", "lastVerified", "lastCheckFailed", "deadline", "company", "title", "url"]
    print("# RECHECK\t" + "\t".join(cols) + "\tfill in\tfile")
    for *_, d, rel in due[:n]:
        print("\t".join(["R"] + [clean(d.get(c)) for c in cols] + ["+".join(fill_in(d)), rel]))
    print(f"# {min(n, len(due))} of {len(due)} open non-LinkedIn postings, longest since the last attempt first")
    blocked = sum(1 for *_, d, _rel in due if str(d.get("lastCheckFailed") or "") > str(d.get("lastVerified") or ""))
    print(f"# {blocked} of {len(due)} couldn't be read on their last attempt")
    todo = sum(1 for *_, d, _rel in due if fill_in(d))
    print(f"# {todo} of {len(due)} still need requirements or skills filled in")


def last_attempt(d):
    """Date of the last re-check attempt: the later of lastVerified (page read) and
    lastCheckFailed (page couldn't be read). A posting whose page can't be read
    therefore moves to the back of the queue instead of being tried every day."""
    return max(str(d.get("lastVerified") or d.get("firstSeen") or ""), str(d.get("lastCheckFailed") or ""))


def fill_in(d):
    """Which skills-report fields a posting still lacks: 'requirements', 'skills' or both."""
    facts = d.get("facts") if isinstance(d.get("facts"), dict) else {}
    out = []
    if not str(facts.get("requirements") or "").strip():
        out.append("requirements")
    if not isinstance(d.get("skills"), list):
        out.append("skills")
    if not d.get("industry"):
        out.append("industry")
    if not isinstance(d.get("eligibility"), dict):
        out.append("eligibility")
    if not d.get("cycle") and not d.get("postedAt"):
        out.append("cycle/postedAt")      # worth a look; either may still be unstated on the page
    return out


def skills():
    try:
        tax = json.loads((ROOT / "config" / "skills.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("# SKILLS\t(config/skills.json is missing or unreadable)")
        return
    print("# SKILLS\tid\tname\tcategory")
    for s in tax.get("skills", []):
        print("\t".join(["K"] + [clean(s.get(c)) for c in ("id", "name", "category")]))
    print(f"# {len(tax.get('skills', []))} skills; use these ids in a posting's skills list")
    try:
        ignored = json.loads((ROOT / "config" / "skills-ignored.json").read_text(encoding="utf-8")).get("ignored", [])
    except (OSError, ValueError, AttributeError):
        ignored = []
    names = [clean(e.get("name")) for e in ignored if isinstance(e, dict) and e.get("name")]
    if names:
        print("# REJECTED (never put these in newSkills)\t" + "\t".join(names))


def searches():
    cfg = config()
    n = cfg.get("routineChecks", {}).get("searchEntriesPerRun", 12)
    entries = [d for rel, d in rows("watchlist")
               if d and d.get("status") == "active" and d.get("method") == "search"]
    entries.sort(key=lambda d: (d.get("lastChecked") or "", d.get("id", "")))
    cols = ["id", "company", "lastChecked", "careersUrl", "segment"]
    print("# SEARCH ENTRIES\t" + "\t".join(cols))
    for d in entries[:n]:
        print("\t".join(["S"] + [clean(d.get(c)) for c in cols]))
    print(f"# {min(n, len(entries))} of {len(entries)} active search entries, oldest lastChecked first")


def industries():
    try:
        cfg = json.loads((ROOT / "config" / "industries.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("# INDUSTRIES\t(config/industries.json is missing or unreadable)")
        return
    print("# INDUSTRIES\tid\tname\tincludes")
    for i in cfg.get("industries", []):
        print("\t".join(["I"] + [clean(i.get(c)) for c in ("id", "name", "includes")]))
    for rule in cfg.get("rules", []):
        print(f"# RULE\t{clean(rule)}")


def employers():
    """One line per employer that groups more than one company name, then every other company name."""
    names = {}
    for rel, d in rows("postings"):
        if d and d.get("company") and "_errors" not in rel:
            names.setdefault(clean(d.get("employer") or d["company"]), set()).add(clean(d["company"]))
    print("# EMPLOYERS\temployer\tcompany names filed under it")
    for emp in sorted(names, key=str.casefold):
        if names[emp] != {emp}:
            print("\t".join(["E", emp, " | ".join(sorted(names[emp], key=str.casefold))]))
    print("# OTHER COMPANIES (each is its own employer)\t" + "\t".join(sorted((e for e in names if names[e] == {e}), key=str.casefold)))


def main(argv):
    which = argv[1] if len(argv) > 1 else "all"
    if which == "recheck":
        recheck()
        return 0
    if which == "searches":
        searches()
        return 0
    if which == "skills":
        skills()
        return 0
    if which == "industries":
        industries()
        return 0
    if which == "employers":
        employers()
        return 0
    if which in ("all", "postings"):
        cols = ["id", "status", "programs", "industry", "company", "title", "term", "deadline", "lastVerified", "url"]
        print("# POSTINGS\t" + "\t".join(cols) + "\tfile")
        n = 0
        for rel, d in rows("postings"):
            n += 1
            print("\t".join(["P"] + [clean(d.get(c)) for c in cols] + [rel]) if d
                  else "P\t(unreadable)" + "\t" * len(cols) + rel)
        print(f"# {n} posting files")
    if which in ("all", "watchlist"):
        cols = ["id", "status", "method", "programs", "company", "lastChecked", "found", "sourceUrl", "careersUrl"]
        print("# WATCHLIST\t" + "\t".join(cols) + "\tfile")
        n = 0
        for rel, d in rows("watchlist"):
            n += 1
            print("\t".join(["W"] + [clean(d.get(c)) for c in cols] + [rel]) if d
                  else "W\t(unreadable)" + "\t" * len(cols) + rel)
        print(f"# {n} watchlist files")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
