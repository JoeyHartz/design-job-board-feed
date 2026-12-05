#!/usr/bin/env python3
"""New-employer proposals: what scripts/registry_sweep.py (WP4) and
scripts/discover_new_employers.py (WP5) hand to the "Watchlist changes to review" issue.

Standard library only. A library with no command of its own. It never writes to
watchlist/: a new watchlist entry is created only by scripts/watchlist_approvals.py,
for a proposal an approver ticked (guardrail G4).

The proposals file, reports/new-employer-proposals.json, holds one list. Each script
replaces only its own proposals (by "via"), so the weekly loop never wipes out a
registry sweep's, and the reverse.

Ranking signals, from job titles only (never descriptions, G6):
  level     the title names an in-scope level: intern, co-op, junior, associate,
            entry, new grad (and their spellings)
  programs  the title uses a word from the ID, GD or UX scope lists in
            config/criteria.md (read, never changed: G1), plus "industrial" (ID)
            and "graphic" (GD), which those lists take as given
  region    a design title in Chicago (2) or elsewhere in the Midwest (1): a
            tiebreaker only
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_feed import md, md_link, norm_text  # noqa: E402

PROPOSALS = Path("reports") / "new-employer-proposals.json"
PROPOSALS_MD = Path("reports") / "new-employer-proposals.md"

LEVEL_RE = re.compile(r"\b(?:intern|interns|internship|internships|co-?op|co op|junior|jr|associate|entry|"
                      r"entry-level|new grad|new graduate|graduate program|early career|apprentice|apprenticeship)\b",
                      re.I)
# Words from the scope lists that say nothing about a program on their own.
GENERIC = {"design", "designer", "designers", "roles", "role", "and", "or", "the", "for", "of", "in", "at", "to", "on",
           "not", "development", "goods", "products", "product", "teams", "team", "main", "job", "e", "g", "etc",
           "companies", "software", "structural", "front", "site", "web", "other", "creative", "junior", "associate",
           "s", "a", "an", "with", "when", "is", "digital"}
# Words the scope lists take as given, or name only inside a longer phrase.
BASE_WORDS = {"ID": {"industrial", "store design", "retail design", "exhibit design"},
              "GD": {"graphic", "graphics", "visual designer", "visual design", "illustrator", "animator",
                     "communications designer", "marketing designer", "web designer", "art director"},
              "UX": {"product designer", "digital product"}}
# Single words too vague to name a program on their own (they still count inside a phrase,
# e.g. "art director", "production artist", "social media").
VAGUE = {"hard", "soft", "home", "research", "color", "art", "type", "media", "event", "book", "environment", "deck",
         "direction", "director", "production", "print", "layout", "human", "visual", "model", "making", "presentation",
         "communications", "marketing", "retail", "store", "outdoor", "accessories", "apparel"}
MIDWEST = {"il", "in", "wi", "mi", "oh", "mn", "ia", "mo", "ks", "ne", "nd", "sd", "illinois", "indiana", "wisconsin",
           "michigan", "ohio", "minnesota", "iowa", "missouri", "kansas", "nebraska", "north dakota", "south dakota"}
CHICAGO = ("chicago", "evanston", "oak brook", "schaumburg", "naperville", "deerfield", "northbrook", "skokie",
           "rosemont", "itasca", "lake forest", "glenview", "lincolnshire", "elk grove", "des plaines", "downers grove")


def scope_words(root: Path):
    """{program: set of words and phrases} from the scope lists in config/criteria.md."""
    out = {k: set(v) for k, v in BASE_WORDS.items()}
    try:
        text = (root / "config" / "criteria.md").read_text(encoding="utf-8")
    except OSError:
        return out
    for prog, line in re.findall(r"^\*\*(ID|GD|UX) \([^)]*\):\*\*(.*)$", text, re.M):
        line = re.sub(r"\"[^\"]*\"", lambda m: m.group(0).strip('"'), line)
        for part in re.split(r"[,;/()]|\band\b|\bor\b", line.lower()):
            words = [w for w in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", part) if w not in GENERIC]
            if not words:
                continue
            phrase = " ".join(words)            # e.g. "art direction", "model making", "footwear"
            if len(words) > 1 or (len(phrase) >= 2 and phrase not in VAGUE):
                out[prog].add(phrase)
    return out


def has_phrase(text, phrase):
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text) is not None


def title_programs(title, words):
    t = norm_text(title)
    return sorted(p for p, ws in words.items() if any(has_phrase(t, w) for w in ws))


def is_level(title):
    return LEVEL_RE.search(title or "") is not None and not re.search(r"\b(?:senior|sr|lead|principal|director|"
                                                                        r"manager|head)\b", title or "", re.I)


def region_rank(location):
    """2 for Chicago, 1 for elsewhere in the Midwest, 0 otherwise."""
    loc = norm_text(location)
    if any(c in loc for c in CHICAGO):
        return 2
    tokens = set(re.split(r"[^a-z]+", (location or "").lower()))
    if tokens & MIDWEST or any(f" {s}" in f" {loc}" for s in MIDWEST if " " in s):
        return 1
    return 0


def signals(jobs, words):
    """Ranking signals for a board from its design-titled jobs [(title, location)]."""
    level = [t for t, _ in jobs if is_level(t)]
    progs = {}
    for t, _ in jobs:
        for p in title_programs(t, words):
            progs[p] = progs.get(p, 0) + 1
    region = max((region_rank(loc) for _, loc in jobs), default=0)
    lvl_region = max((region_rank(loc) for t, loc in jobs if is_level(t)), default=0)
    return {"levelJobs": len(level), "programHits": sum(progs.values()), "programs": sorted(progs),
            "programCounts": progs, "region": max(region, lvl_region),
            "levelTitles": sorted(set(level))[:5]}


def rank_key(s):
    return (-s.get("levelJobs", 0), -s.get("programHits", 0), -s.get("region", 0), (s.get("company") or "").casefold())


def load_industries(root: Path):
    try:
        data = json.loads((root / "config" / "industries.json").read_text(encoding="utf-8"))
        return [i for i in data.get("industries", []) if isinstance(i, dict)]
    except (OSError, ValueError, AttributeError):
        return []


SEGMENT_STOP = {"other", "brands", "general", "consumer", "products", "commercial", "design", "designs", "house",
                "makers", "firms", "clients", "which", "their", "about", "above", "digital", "goods"}


def suggest_segment(company, titles, programs, industries):
    """An industry name from config/industries.json when the employer's name or titles use
    one of its words; "Software and digital" for a UX-only employer; else ""."""
    text = norm_text(" ".join([company or ""] + list(titles)))
    best, hits = "", 0
    for ind in industries:
        if ind.get("id") in ("other", "design-studios-agencies", "retail-consumer-brands"):
            continue
        words = {w for w in re.findall(r"[a-z]+", (ind.get("includes", "") + " " + ind.get("name", "")).lower())
                 if len(w) >= 5 and w not in SEGMENT_STOP}
        n = sum(1 for w in words if has_phrase(text, w) or has_phrase(text, w.rstrip("s")))
        if n > hits:
            best, hits = ind.get("name", ""), n
    if not best and re.search(r"\b(?:studio|agency|creative|branding)\b", text):
        best = next((i["name"] for i in industries if i.get("id") == "design-studios-agencies"), "")
    if not best and programs == ["UX"]:
        best = next((i["name"] for i in industries if i.get("id") == "software-digital"), "")
    return best


def slug(company):
    s = re.sub(r"\s*\([^)]*\)\s*$", "", company or "")
    s = re.sub(r"[^a-z0-9]+", "-", s.lower().replace("&", " and ")).strip("-")
    return s[:60].strip("-") or "employer"


def unique_id(company, taken):
    base = slug(company)
    out, n = base, 2
    while out in taken:
        out, n = f"{base}-{n}", n + 1
    taken.add(out)
    return out


def read(root: Path):
    try:
        data = json.loads((root / PROPOSALS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"proposals": []}
    if not isinstance(data, dict) or not isinstance(data.get("proposals"), list):
        return {"proposals": []}
    data["proposals"] = [p for p in data["proposals"] if isinstance(p, dict)]
    return data


def write(root: Path, via, proposals, meta, generated):
    """Replace this script's proposals (those with this "via") and keep the others."""
    data = read(root)
    kept = [p for p in data["proposals"] if p.get("via") != via]
    taken = {p.get("id") for p in kept}
    for p in proposals:
        if p["id"] in taken:
            p["id"] = unique_id(p["company"], taken)
        taken.add(p["id"])
    data["proposals"] = kept + proposals
    data.setdefault("sources", {})[via] = dict(meta, generated=generated, proposals=len(proposals))
    data["generated"] = generated
    out = root / PROPOSALS
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (root / PROPOSALS_MD).write_text(to_markdown(data), encoding="utf-8")
    return data


def to_markdown(data):
    props = data["proposals"]
    lines = ["# New employers proposed for the watchlist", "",
             f"Generated {data.get('generated', '')}. Proposals only: no employer is added to the watchlist until an "
             "approver ticks it in the \"Watchlist changes to review\" issue, and each needs its own tick "
             "(\"Approve all verified\" skips new employers).", ""]
    for via, meta in sorted((data.get("sources") or {}).items()):
        lines.append(f"- **{via}**: {meta.get('proposals', 0)} proposals ({meta.get('generated', '')}). "
                     f"{meta.get('note', '')}")
    lines += ["", "| # | Employer | From | Proposed | Programs | Segment | Level titles / design titles | Region | "
                  "Sample titles |", "|---:|---|---|---|---|---|---:|---|---|"]
    for i, p in enumerate(props, 1):
        region = {2: "Chicago", 1: "Midwest"}.get(p.get("region", 0), "")
        target = (f"{p['method']}: {md_link('board', p['sourceUrl'])}" if p.get("sourceUrl")
                  else f"{p.get('method', '')} {md_link('careers', p.get('careersUrl', ''))}")
        lines.append(f"| {i} | `{p.get('id', '')}` {md(p.get('company', ''))} | {md(p.get('via', ''))} | {target} | "
                     f"{md(', '.join(p.get('programs', [])))} | {md(p.get('segment', '')) or '—'} | "
                     f"{p.get('levelJobs', 0)} / {p.get('designJobs', 0)} | {region} | "
                     f"{md('; '.join(p.get('sampleTitles', []))) or '—'} |")
    if not props:
        lines.append("| — | | | | | | | | |")
    return "\n".join(lines) + "\n"
