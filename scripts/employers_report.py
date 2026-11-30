#!/usr/bin/env python3
"""Write the full employer list: every employer with a posting, plus the whole watchlist.

Standard library only, no AI. Run by the maintenance Action every Monday. This
is a working file for the board's owner, kept in the repo and NOT published on
the site: the site's Employers page shows only employers that have had a posting.

It writes:
  reports/employers.md    readable: employers with postings, watchlist companies with
                          none yet, the job boards on the watchlist, and employers found
                          outside the watchlist
  reports/employers.csv   one row per employer or watchlist company, for a spreadsheet

A watchlist entry is tied to an employer when their names match (ignoring
capitals, punctuation, a trailing bracket and words like "Inc." or "Group"), or
when every posting whose `source` names that entry belongs to one employer.

  python3 scripts/employers_report.py
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_site  # noqa: E402
import skills_report  # noqa: E402
from build_feed import Board, md, md_link, norm_text, parse_date  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
BOARD_METHODS = ("board", "justidjobs")          # watchlist entries that are job boards, not employers
SUFFIXES = {"inc", "llc", "ltd", "co", "corp", "corporation", "company", "group", "gmbh", "usa", "the"}
METHOD_LABELS = {"search": "web search", "page": "careers page", "board": "job board", "justidjobs": "job board"}
CSV_COLUMNS = ["employer", "on_watchlist", "watchlist_status", "checked_by", "last_checked", "careers_url", "segment",
               "jobs_total", "jobs_open", "programs", "industries", "cycles", "months_posted", "typical_days_up",
               "closed_jobs_measured", "last_new_job", "company_names"]


def name_key(name):
    """A name reduced for matching: no trailing bracket, capitals, punctuation or corporate suffix words."""
    words = norm_text(re.sub(r"\s*\([^)]*\)\s*$", "", str(name or ""))).split()
    kept = [w for w in words if w not in SUFFIXES]
    return " ".join(kept or words)


def source_label(entry):
    """The `source` text the routine gives a posting found through this entry."""
    return "Watchlist · " + re.sub(r"\s*\([^)]*\)\s*$", "", str(entry.get("company") or "")).strip()


def watchlist(root: Path, board: Board):
    """Every readable watchlist entry outside _errors, in company order."""
    base = root / board.paths["watchlist"]
    out = []
    for p in sorted(base.rglob("*.json")):
        if board.paths["errors"] in p.relative_to(base).parts:
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(d, dict) and d.get("company"):
            out.append(d)
    return sorted(out, key=lambda d: (str(d["company"]).casefold(), str(d.get("id", ""))))


def build_report(root: Path, today: dt.date):
    board = Board(root)
    posts = build_site.counted_postings(root, board)
    employers = build_site.employers_data(root, board, today)["employers"]
    entries = watchlist(root, board)
    industries = {i["id"]: i["name"] for i in skills_report.load_industries(root)}

    by_key = {}
    for e in employers:
        for name in [e["name"]] + e["companies"]:
            by_key.setdefault(name_key(name), e["name"])
    by_source = {}
    for d in posts:
        by_source.setdefault(str(d.get("source") or ""), set()).add(build_site.employer_of(d))

    boards, linked, unlinked = [], {}, []
    for w in entries:
        sourced = by_source.get(source_label(w), set())
        if w.get("method") in BOARD_METHODS:
            boards.append({"name": w["company"], "status": w.get("status", ""), "lastChecked": w.get("lastChecked", ""),
                           "postings": sum(1 for d in posts if d.get("source") == source_label(w)),
                           "employers": len(sourced)})
            continue
        target = by_key.get(name_key(w["company"])) or (next(iter(sourced)) if len(sourced) == 1 else None)
        if target:
            linked.setdefault(target, []).append(w)
        else:
            unlinked.append(w)

    def watch_fields(ws):
        w = ws[0] if ws else {}
        return {"onWatchlist": bool(ws), "watchlistStatus": w.get("status", ""),
                "checkedBy": METHOD_LABELS.get(w.get("method"), w.get("method", "")) if ws else "",
                "lastChecked": w.get("lastChecked", ""), "careersUrl": w.get("careersUrl") or "", "segment": w.get("segment", "")}

    rows = []
    for e in sorted(employers, key=lambda e: (-e["total"], e["name"].casefold())):
        rows.append({"employer": e["name"], **watch_fields(linked.get(e["name"], [])), "total": e["total"], "open": e["open"],
                     "programs": e["programs"], "industries": [industries.get(i, i) for i in e["industries"]],
                     "cycles": e["cycles"], "months": e["months"], "daysUp": e["daysUp"],
                     "closedMeasured": e["closedMeasured"], "lastSeen": e["lastSeen"], "companies": e["companies"]})
    for w in unlinked:
        rows.append({"employer": w["company"], **watch_fields([w]), "total": 0, "open": 0,
                     "programs": [p for p in board.program_order if p in (w.get("programs") or [])], "industries": [],
                     "cycles": [], "months": [], "daysUp": None, "closedMeasured": 0, "lastSeen": "", "companies": []})
    return {"date": today.isoformat(), "rows": rows, "boards": boards,
            "counts": {"withPostings": len(employers), "watchlist": len(entries), "watchlistEmployers": len(entries) - len(boards),
                       "watchlistWithPostings": sum(1 for r in rows if r["total"] and r["onWatchlist"]),
                       "watchlistWithout": len(unlinked),
                       "offWatchlist": sum(1 for r in rows if r["total"] and not r["onWatchlist"])}}


def month(value):
    d = parse_date(value + "-01") if len(value) == 7 else parse_date(value)
    return d.strftime("%b %Y") if d else ""


def to_markdown(report):
    c, rows = report["counts"], report["rows"]
    with_posts = [r for r in rows if r["total"]]
    without = [r for r in rows if not r["total"]]
    off = [r for r in with_posts if not r["onWatchlist"]]
    lines = [f"# Employers and watchlist: {report['date']}", "",
             "A working list for the board's owner. It is kept in the repo and is **not** published on the site, "
             "whose Employers page shows only employers that have had a posting.", "",
             "| | Count |", "|---|---:|",
             f"| Employers with at least one posting | {c['withPostings']} |",
             f"| …of which are on the watchlist | {c['watchlistWithPostings']} |",
             f"| …found outside the watchlist | {c['offWatchlist']} |",
             f"| Watchlist companies with no qualifying posting yet | {c['watchlistWithout']} |",
             f"| Job boards on the watchlist | {len(report['boards'])} |", "",
             "\"Posted in\" and \"Time up\" leave out postings brought in when the board was first set up and closures "
             "made for housekeeping. The same list is in `reports/employers.csv` for a spreadsheet.", "",
             "## Employers with postings", "",
             "| Employer | On watchlist | Jobs | Programs | Industry | Hires for | Posted in | Time up | Last new job |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in with_posts:
        watch = ("yes" + ("" if r["watchlistStatus"] == "active" else f" ({md(r['watchlistStatus'])})")) if r["onWatchlist"] else "no"
        up = "" if r["daysUp"] is None else f"{r['daysUp']} days ({r['closedMeasured']} closed)"
        lines.append(f"| {md(r['employer'])} | {watch} | {r['open']} open of {r['total']} | {md(', '.join(r['programs']))} | "
                     f"{md(', '.join(r['industries']))} | {md(', '.join(r['cycles']))} | "
                     f"{md(', '.join(month(m) for m in r['months']))} | {up} | {month(r['lastSeen'][:7])} |")
    lines += ["", "## On the watchlist, no qualifying posting yet", "",
              "Companies the routine checks that have not produced a posting the board kept. Sorted by name.", "",
              "| Company | Programs | Segment | Checked by | Last checked | Careers page |", "|---|---|---|---|---|---|"]
    for r in sorted(without, key=lambda r: r["employer"].casefold()):
        status = "" if r["watchlistStatus"] == "active" else f" ({md(r['watchlistStatus'])})"
        lines.append(f"| {md(r['employer'])}{status} | {md(', '.join(r['programs']))} | {md(r['segment'])} | {md(r['checkedBy'])} | "
                     f"{md(r['lastChecked'])} | {md_link('link', r['careersUrl'])} |")
    lines += ["", "## Job boards on the watchlist", "",
              "| Board | Postings found through it | Employers reached | Last checked |", "|---|---:|---:|---|"]
    for b in report["boards"]:
        status = "" if b["status"] == "active" else f" ({md(b['status'])})"
        lines.append(f"| {md(b['name'])}{status} | {b['postings']} | {b['employers']} | {md(b['lastChecked'])} |")
    lines += ["", "## Found outside the watchlist", "",
              "Employers with two or more postings that have no watchlist entry of their own. Their jobs came through "
              "a job board or a search, so adding them to the watchlist would have the routine check them directly.", "",
              "| Employer | Jobs | Programs | Industry | Last new job |", "|---|---|---|---|---|"]
    repeat = [r for r in off if r["total"] >= 2]
    for r in repeat:
        lines.append(f"| {md(r['employer'])} | {r['open']} open of {r['total']} | {md(', '.join(r['programs']))} | "
                     f"{md(', '.join(r['industries']))} | {month(r['lastSeen'][:7])} |")
    if not repeat:
        lines.append("| None | | | | |")
    lines.append("")
    return "\n".join(lines)


def to_csv(report):
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    for r in report["rows"]:
        w.writerow([r["employer"], "yes" if r["onWatchlist"] else "no", r["watchlistStatus"], r["checkedBy"], r["lastChecked"],
                    r["careersUrl"], r["segment"], r["total"], r["open"], "; ".join(r["programs"]), "; ".join(r["industries"]),
                    "; ".join(r["cycles"]), "; ".join(r["months"]), "" if r["daysUp"] is None else r["daysUp"],
                    r["closedMeasured"], r["lastSeen"], "; ".join(r["companies"])])
    return out.getvalue()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--today", help="YYYY-MM-DD; for tests only")
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    board = Board(root)
    today = parse_date(a.today) if a.today else dt.datetime.now(board.tz).date()
    report = build_report(root, today)
    out = root / "reports"
    out.mkdir(exist_ok=True)
    (out / "employers.md").write_text(to_markdown(report) + "\n", encoding="utf-8")
    (out / "employers.csv").write_text(to_csv(report), encoding="utf-8")
    c = report["counts"]
    print(f"# {c['withPostings']} employers with postings ({c['watchlistWithPostings']} on the watchlist), "
          f"{c['watchlistWithout']} watchlist companies with none, {len(report['boards'])} job boards")
    return 0


if __name__ == "__main__":
    sys.exit(main())
