#!/usr/bin/env python3
"""Build the public site: the job board and the Trends pages.

Standard library only, no AI: the same repo files always give the same pages.
Run by the "Publish site" Action after every feed build. The pages are built
into a folder and published from there; they are not committed to the repo.

  _site/index.html                  Jobs: the open postings, with search and filters
  _site/trends/index.html           sends visitors to the first Trends tab
  _site/trends/skills/index.html    Trends > Skills: the skills report with charts
  _site/trends/timing/index.html    Trends > Timing: when jobs are posted and how long they stay up
  _site/trends/pay/index.html       Trends > Pay: what the jobs say they pay
  _site/employers/index.html        Employers: one entry per employer, with what and when they hire

Every page is one self-contained file: nothing is loaded from outside, so
"save page as" in a browser gives a working copy.

The Jobs page lists exactly the postings in postings.json (the published
feed), with each one's industry, skills and the board's own write-up added
from its posting file. Pending, hidden and closed postings never appear.

  python3 scripts/build_site.py                 # writes _site/
  python3 scripts/build_site.py --out some/dir
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import derive_fields  # noqa: E402
import skills_report  # noqa: E402
from build_feed import Board, parse_date  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = Path(__file__).resolve().parent
JOBS_PLACEHOLDER = "__JOBS_JSON__"

# (key, label, path from the site root). Add a page here and every menu gets it.
MENU = [("jobs", "Jobs", ""), ("employers", "Employers", "employers/"), ("trends", "Trends", "trends/skills/")]
TREND_TABS = [("skills", "Skills", "trends/skills/"), ("timing", "Timing", "trends/timing/"), ("pay", "Pay", "trends/pay/")]

SITE_CSS = """
  .site-nav { background: var(--surface); border-bottom: 1px solid var(--border); }
  .site-nav div { max-width: 1040px; margin: 0 auto; padding: 10px 16px; display: flex; flex-wrap: wrap; gap: 6px 20px; align-items: baseline; }
  .site-nav .brand { font-weight: 700; color: var(--ink); text-decoration: none; margin-right: 8px; }
  .site-nav a { color: var(--ink-2); text-decoration: none; padding: 2px 0; }
  .site-nav a:hover { color: var(--ink); }
  .site-nav a[aria-current="page"] { color: var(--ink); font-weight: 600; box-shadow: 0 2px 0 var(--ink); }
  .tabs { display: flex; flex-wrap: wrap; gap: 4px; margin: 0 0 16px; border-bottom: 1px solid var(--axis); }
  .tabs a { padding: 8px 14px; color: var(--ink-2); text-decoration: none; border-radius: 8px 8px 0 0; }
  .tabs a[aria-current="page"] { color: var(--ink); font-weight: 600; background: var(--surface); border: 1px solid var(--axis); border-bottom-color: var(--surface); margin-bottom: -1px; }
  .site-footer { max-width: 1040px; margin: 0 auto; padding: 0 16px 40px; color: var(--ink-2); font-size: 13px; }
  .site-footer a { color: inherit; }
"""


def esc(text):
    return html.escape(str(text), quote=True)


def nav(board: Board, active: str, depth: int):
    """The menu shown on every page. `depth` is how many folders below the site root the page is."""
    up = "../" * depth
    links = "".join(f'<a href="{esc(up + path) or "./"}"{" aria-current=" + chr(34) + "page" + chr(34) if key == active else ""}>'
                    f"{esc(label)}</a>" for key, label, path in MENU)
    return (f'<nav class="site-nav" aria-label="Site"><div><a class="brand" href="{esc(up) or "./"}">'
            f'{esc(board.cfg.get("name", "Job board"))}</a>{links}</div></nav>')


def tabs(active: str, depth: int):
    up = "../" * depth
    links = "".join(f'<a href="{esc(up + path)}"{" aria-current=" + chr(34) + "page" + chr(34) if key == active else ""}>'
                    f"{esc(label)}</a>" for key, label, path in TREND_TABS)
    return f'<nav class="tabs" aria-label="Trends">{links}</nav>'


def footer(board: Board):
    site = board.cfg.get("site", {})
    parts = []
    if site.get("maintainer"):
        parts.append(f"Maintained by {esc(site['maintainer'])}.")
    if site.get("disclaimer"):
        parts.append(esc(site["disclaimer"]))
    if site.get("issuesUrl"):
        parts.append(f'<a href="{esc(site["issuesUrl"])}">Suggest a job or report a problem</a>.')
    return f'<footer class="site-footer"><p>{" ".join(parts)}</p></footer>'


def fill(page: str, board: Board, active: str, depth: int, tab: str = ""):
    """Put the shared menu, tab bar, footer and their styles into a page template."""
    for marker, value in (("/*__SITE_CSS__*/", SITE_CSS), ("<!--__SITE_NAV__-->", nav(board, active, depth)),
                          ("<!--__TRENDS_TABS__-->", tabs(tab, depth) if tab else ""),
                          ("<!--__SITE_FOOTER__-->", footer(board))):
        page = page.replace(marker, value)
    return page


def embed(template: str, placeholder: str, data):
    """Put JSON into a page's data <script>, safe whatever the text contains."""
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    blob = blob.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    if template.count(placeholder) != 1:
        raise ValueError(f"the page template must contain {placeholder} exactly once")
    return template.replace(placeholder, blob)


# --------------------------------------------------------------------------
# Jobs page
# --------------------------------------------------------------------------

def posting_files(root: Path, board: Board):
    """{id: posting} for every readable posting file outside _errors."""
    base = root / board.paths["postings"]
    out = {}
    for p in sorted(base.rglob("*.json")):
        if board.paths["errors"] in p.relative_to(base).parts:
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(d, dict) and isinstance(d.get("id"), str):
            out[d["id"]] = d
    return out


def cycle_order(cycle):
    """Sort key: dated cycles in calendar order, then Full-time, then Rolling."""
    parts = cycle.split(" ")
    if len(parts) == 2 and parts[0] in derive_fields.SEASONS:
        return (0, int(parts[1]), derive_fields.SEASONS.index(parts[0]))
    return (1, derive_fields.OPEN_ENDED.index(cycle) if cycle in derive_fields.OPEN_ENDED else 9, 0)


def jobs_data(root: Path, board: Board, today: dt.date):
    """Everything the Jobs page shows: the feed rows, each with its industry, skills and write-up."""
    try:
        feed = json.loads((root / board.paths["feedJson"]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        feed = []
    posts = posting_files(root, board)
    try:
        taxonomy = skills_report.load_taxonomy(root)
        matcher = skills_report.Matcher(taxonomy)
    except (OSError, ValueError, KeyError, TypeError):
        taxonomy, matcher = {"skills": []}, None
    industries = skills_report.load_industries(root)
    industry_ids = {i["id"] for i in industries}
    names = {s["id"]: s["name"] for s in taxonomy["skills"]}
    eligibility = board.cfg.get("eligibility", {})

    rows = []
    for r in feed:
        d = posts.get(r.get("id"))
        if not isinstance(d, dict) or d.get("status") != "open":
            continue                                  # the feed is the gate; a file that disagrees is left out
        facts = d.get("facts") if isinstance(d.get("facts"), dict) else {}
        found = matcher.posting_skills(d) if matcher else set()
        rows.append({
            "title": r.get("title", ""), "company": r.get("company", ""), "program": r.get("program", ""),
            "programs": [p for p in board.program_order if p in (d.get("programs") or [])],
            "type": r.get("type", ""), "term": r.get("term", ""), "location": r.get("location", ""),
            "region": r.get("region", ""), "pay": r.get("pay", ""),
            "deadline": r.get("apply_by", "") if parse_date(r.get("apply_by")) else "",
            "found": r.get("found", ""), "note": r.get("note", ""), "url": r.get("link", ""),
            "industry": d.get("industry") if d.get("industry") in industry_ids else "",
            "employer": d["employer"] if isinstance(d.get("employer"), str) and d["employer"] != r.get("company") else "",
            "cycle": d["cycle"] if derive_fields.valid_cycle(d.get("cycle")) else "",
            "eligibility": {k: v for k, v in (d.get("eligibility") or {}).items()
                            if k in eligibility and v in {x[0] for x in eligibility[k]}}
            if isinstance(d.get("eligibility"), dict) else None,
            "skillIds": sorted(found, key=lambda s: names[s].casefold()),
            "summary": skills_report.clean(facts.get("summary")), "duties": skills_report.clean(facts.get("duties")),
            "requirements": skills_report.clean(facts.get("requirements")),
        })
    used = sorted({s for r in rows for s in r["skillIds"]}, key=lambda s: names[s].casefold())
    index = {s: i for i, s in enumerate(used)}
    for r in rows:
        r["skills"] = [index[s] for s in r.pop("skillIds")]
    site = board.cfg.get("site", {})
    notice = board.cfg.get("feed", {}).get("markdown", {}).get("notice", "")
    return {
        "name": board.cfg.get("name", "Job board"), "date": today.isoformat(),
        "audience": site.get("audience", ""), "emphasis": site.get("emphasis", ""), "notice": notice,
        "newDays": site.get("newDays", 7), "pageSize": site.get("pageSize", 25), "closingSoonDays": board.thresholds.get("closingSoonDays", 14),
        "programs": [{"id": p, "label": board.programs[p]["label"]} for p in board.program_order],
        "types": list(board.cfg.get("levels", [])), "regions": list(board.cfg.get("regions", [])),
        "industries": industries, "skills": [{"id": s, "name": names[s]} for s in used],
        "cycles": sorted({r["cycle"] for r in rows if r["cycle"]}, key=cycle_order), "eligibility": eligibility,
        "jobs": rows,
    }


def jobs_page(root: Path, board: Board, today: dt.date):
    template = (TEMPLATES / "site_jobs.html").read_text(encoding="utf-8")
    return embed(fill(template, board, "jobs", 0), JOBS_PLACEHOLDER, jobs_data(root, board, today))


# --------------------------------------------------------------------------
# Timing and employers
# --------------------------------------------------------------------------

class Timing:
    """The dates a posting contributes to timing figures, and which postings are left out.

    Left out of every timing figure: postings first seen on the days the board was
    imported (their dates say when the import ran, not when the job appeared), and
    closures that were housekeeping, not a job ending (config: site.timing).
    """

    def __init__(self, board: Board):
        cfg = board.cfg.get("site", {}).get("timing", {})
        self.ignore_first_seen = set(cfg.get("ignoreFirstSeen", []))
        self.ignore_reasons = tuple(cfg.get("ignoreClosedReasons", []))
        self.min_for_median = cfg.get("minForMedian", 5)
        self.min_for_employer_row = cfg.get("minForEmployerRow", 3)

    def start(self, d):
        """(date the job appeared, True if it is the employer's own posted date), or (None, False)."""
        posted = parse_date(d.get("postedAt"))
        if posted:
            return posted, True
        if d.get("firstSeen") in self.ignore_first_seen:
            return None, False
        return parse_date(d.get("firstSeen")), False

    def days_up(self, d):
        """Days from appearing to closing for a closed job that really ended, else None."""
        start, _ = self.start(d)
        end = parse_date(d.get("closedAt"))
        if d.get("status") != "closed" or not start or not end or end < start:
            return None
        if str(d.get("closedReason") or "").startswith(self.ignore_reasons) and self.ignore_reasons:
            return None
        return (end - start).days


def counted_postings(root: Path, board: Board):
    """Approved postings, open and closed, in id order (the same set the skills report counts)."""
    return skills_report.load_postings(root, board)


def employer_of(d):
    return skills_report.clean(d.get("employer") or d.get("company"))


def median(values):
    s = sorted(values)
    n = len(s)
    if not n:
        return None
    m = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    return int(m) if float(m).is_integer() else m


def timing_data(root: Path, board: Board, today: dt.date):
    timing = Timing(board)
    posts = counted_postings(root, board)
    programs = list(board.program_order)
    industries = skills_report.load_industries(root)
    ind_index = {i["id"]: n for n, i in enumerate(industries)}
    types = list(board.cfg.get("levels", []))
    cycles = sorted({d["cycle"] for d in posts if derive_fields.valid_cycle(d.get("cycle"))}, key=cycle_order)
    starts = {d["id"]: timing.start(d) for d in posts}
    months = sorted({s.strftime("%Y-%m") for s, _ in starts.values() if s})
    employers = sorted({employer_of(d) for d in posts}, key=str.casefold)
    emp_index = {e: i for i, e in enumerate(employers)}
    rows = []
    for d in posts:
        start, by_employer = starts[d["id"]]
        up = timing.days_up(d)
        rows.append([sum(1 << programs.index(p) for p in d["programs"] if p in programs),
                     ind_index.get(d.get("industry"), -1),
                     types.index(d["level"]) if d.get("level") in types else -1,
                     cycles.index(d["cycle"]) if d.get("cycle") in cycles else -1,
                     months.index(start.strftime("%Y-%m")) if start else -1, int(by_employer),
                     int(d.get("status") == "open"), -1 if up is None else up, emp_index[employer_of(d)]])
    return {
        "date": today.isoformat(), "smallSampleBelow": skills_report.SMALL_SAMPLE,
        "minForMedian": timing.min_for_median, "minForEmployerRow": timing.min_for_employer_row,
        "programs": [{"id": p, "label": board.programs[p]["label"]} for p in programs],
        "industries": industries, "types": types, "cycles": cycles, "months": months, "employers": employers,
        "caveat": ("A job's date is the employer's own posted date when the board has it, and otherwise the day "
                   "the board found it, which can be days later. Jobs brought in when the board was first set up "
                   "have no usable date and are left out of the timing figures, as are jobs removed for "
                   "housekeeping reasons. This is a few weeks of data: treat it as a first look, not a pattern."),
        "upCaveat": ("Closing dates before December 2026 are the day the board noticed, which can be up to two "
                     "weeks after the job came down, so earlier figures run long."),
        "rows": rows,
    }


def employers_data(root: Path, board: Board, today: dt.date):
    timing = Timing(board)
    posts = counted_postings(root, board)
    groups = {}
    for d in posts:
        groups.setdefault(employer_of(d), []).append(d)
    out = []
    for name in sorted(groups, key=str.casefold):
        ds = groups[name]
        starts = [timing.start(d)[0] for d in ds]
        ups = [u for u in (timing.days_up(d) for d in ds) if u is not None]
        jobs = sorted(ds, key=lambda d: (d.get("status") != "open", d.get("firstSeen", ""), d.get("title", "")))
        out.append({
            "name": name,
            "companies": sorted({skills_report.clean(d.get("company")) for d in ds}, key=str.casefold),
            "total": len(ds), "open": sum(1 for d in ds if d.get("status") == "open"),
            "programs": [p for p in board.program_order if any(p in d["programs"] for d in ds)],
            "industries": sorted({d["industry"] for d in ds if isinstance(d.get("industry"), str) and d["industry"]}),
            "cycles": sorted({d["cycle"] for d in ds if derive_fields.valid_cycle(d.get("cycle"))}, key=cycle_order),
            "months": sorted({s.strftime("%Y-%m") for s in starts if s}),
            "daysUp": median(ups), "closedMeasured": len(ups),
            "lastSeen": max((d.get("firstSeen") or "" for d in ds), default=""),
            "jobs": [{"title": d.get("title", ""), "company": skills_report.clean(d.get("company")),
                      "type": d.get("level", ""), "cycle": d["cycle"] if derive_fields.valid_cycle(d.get("cycle")) else "",
                      "found": (d.get("firstSeen") or "")[:7], "open": d.get("status") == "open"} for d in jobs],
        })
    return {
        "date": today.isoformat(), "pageSize": board.cfg.get("site", {}).get("pageSize", 25),
        "programLabels": {p: board.programs[p]["label"] for p in board.program_order},
        "industries": skills_report.load_industries(root),
        "caveat": ("Built from the jobs this board has listed since October 2026, open and closed, so it shows what "
                   "the board has seen, not everything an employer hires for. \"Posted in\" and \"Time up\" leave "
                   "out jobs brought in when the board was first set up, whose dates aren't usable. Most employers "
                   "have one or two jobs here: read these as notes, not patterns."),
        "employers": out,
    }


HOURS_PER_YEAR = 2080       # 40 hours a week for 52 weeks
HOURS_PER_MONTH = HOURS_PER_YEAR / 12
HOURLY_TYPES = ("Internship", "Co-op")


def comparable_pay(d):
    """(basis, low, high) in US dollars, or None when a posting's pay can't be compared.

    Internships and co-ops are compared per hour, entry-level jobs per year, and
    a figure is only converted within its own kind (a monthly stipend becomes an
    hourly rate; an hourly full-time wage becomes a salary). Pay in another
    currency and one-off stipends are left out: converting them would mean
    guessing an exchange rate or the hours worked.
    """
    pay = d.get("payDetail")
    if not derive_fields.valid_pay_detail(pay) or pay["currency"] != "USD" or pay["period"] == "total":
        return None
    per_hour = {"hour": 1, "week": 1 / 40, "month": 1 / HOURS_PER_MONTH, "year": 1 / HOURS_PER_YEAR}[pay["period"]]
    if d.get("level") in HOURLY_TYPES:
        return 0, round(pay["low"] * per_hour, 2), round(pay["high"] * per_hour, 2)
    if d.get("level") == "Entry-level":
        return 1, round(pay["low"] * per_hour * HOURS_PER_YEAR), round(pay["high"] * per_hour * HOURS_PER_YEAR)
    return None


def pay_data(root: Path, board: Board, today: dt.date):
    timing = Timing(board)
    posts = counted_postings(root, board)
    programs = list(board.program_order)
    industries = skills_report.load_industries(root)
    ind_index = {i["id"]: n for n, i in enumerate(industries)}
    types = list(board.cfg.get("levels", []))
    rows = []
    for d in posts:
        pay = comparable_pay(d)
        rows.append([sum(1 << programs.index(p) for p in d["programs"] if p in programs),
                     ind_index.get(d.get("industry"), -1),
                     types.index(d["level"]) if d.get("level") in types else -1,
                     pay[0] if pay else -1, pay[1] if pay else 0, pay[2] if pay else 0,
                     int(bool(skills_report.clean(d.get("pay"))))])
    return {
        "date": today.isoformat(), "smallSampleBelow": skills_report.SMALL_SAMPLE, "minForMedian": timing.min_for_median,
        "programs": [{"id": p, "label": board.programs[p]["label"]} for p in programs],
        "industries": industries, "types": types, "hourlyTypes": list(HOURLY_TYPES),
        "caveat": ("These are the figures employers put in their postings, for the jobs this board has listed since "
                   "October 2026, open and closed. Only jobs that give a figure in US dollars are compared. Many "
                   "postings say nothing about pay, and the ones that do may not be typical of the rest. "
                   "A typical figure is the median, shown only when at least 5 jobs can be compared. Figures are by "
                   "program, industry and type, never by employer."),
        "hourCaveat": "Monthly stipends are turned into an hourly rate at 40 hours a week; one-off stipends are left out.",
        "yearCaveat": "Hourly full-time wages are turned into a yearly figure at 2,080 hours.",
        "rows": rows,
    }


def pay_page(root: Path, board: Board, today: dt.date):
    template = (TEMPLATES / "site_pay.html").read_text(encoding="utf-8")
    return embed(fill(template, board, "trends", 2, tab="pay"), "__PAY_JSON__", pay_data(root, board, today))


def timing_page(root: Path, board: Board, today: dt.date):
    template = (TEMPLATES / "site_timing.html").read_text(encoding="utf-8")
    return embed(fill(template, board, "trends", 2, tab="timing"), "__TIMING_JSON__", timing_data(root, board, today))


def employers_page(root: Path, board: Board, today: dt.date):
    template = (TEMPLATES / "site_employers.html").read_text(encoding="utf-8")
    return embed(fill(template, board, "employers", 1), "__EMPLOYERS_JSON__", employers_data(root, board, today))


# --------------------------------------------------------------------------
# Trends pages
# --------------------------------------------------------------------------

def skills_page(root: Path, board: Board, today: dt.date):
    template = (TEMPLATES / "skills_dashboard.html").read_text(encoding="utf-8")
    report = skills_report.build_report(root, today)
    return skills_report.to_html(report, board, fill(template, board, "trends", 2, tab="skills"))


def redirect_page(board: Board, target: str, label: str):
    name = esc(board.cfg.get("name", "Job board"))
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><title>{name}</title>'
            f'<meta http-equiv="refresh" content="0; url={esc(target)}"></head>'
            f'<body><p><a href="{esc(target)}">{esc(label)}</a></p></body></html>\n')


def build(root: Path, out: Path, today: dt.date):
    board = Board(root)
    pages = {
        "index.html": jobs_page(root, board, today),
        "trends/index.html": redirect_page(board, "skills/", "Go to Trends: Skills"),
        "trends/skills/index.html": skills_page(root, board, today),
        "trends/timing/index.html": timing_page(root, board, today),
        "trends/pay/index.html": pay_page(root, board, today),
        "employers/index.html": employers_page(root, board, today),
    }
    for rel, text in pages.items():
        path = out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return pages


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="_site", help="folder to write the pages into (default: _site)")
    ap.add_argument("--today", help="YYYY-MM-DD; for tests only")
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    board = Board(root)
    today = parse_date(a.today) if a.today else dt.datetime.now(board.tz).date()
    out = Path(a.out) if Path(a.out).is_absolute() else root / a.out
    pages = build(root, out, today)
    print(f"# {len(pages)} pages written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
