#!/usr/bin/env python3
"""Feed employers found outside the watchlist back in as new-employer proposals (WP5).

Standard library only. Ported in spirit from career-ops `discover-new-companies.mjs`
(MIT; see NOTICE.md), which closes the loop from "companies the scanners touched" to the
ATS discovery probe. Run weekly by the maintenance Action (Mondays, after
employers_report.py), or by hand:

  python3 scripts/discover_new_employers.py
  python3 scripts/discover_new_employers.py --min-postings 3 --limit 10

1. Takes the employers in "Found outside the watchlist" of reports/employers.md: two or
   more postings on the board (any status) and no watchlist entry
   (employers_report.build_report(), the same rule).
2. Sends each through scripts/discover_ats.py's resolve(), the WP2 probe: links already
   on record, the pinned registry, then a live probe, with the same identity check
   (link, domain, name; name collisions held back). Every board is read through
   fetch_jobs.run(), the one dispatcher (G2).
3. Queues each as a new-employer proposal in reports/new-employer-proposals.json
   (scripts/new_entries.py), replacing this script's proposals from last week:
     - on the job list WP2 found, when it is verified or name only
     - otherwise as a "search" entry, so the routine checks it by web search
   with programs and segment taken from its postings. The "Watchlist changes to review"
   issue shows them; each needs its own tick. Nothing is added to the watchlist here (G4).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import discover_ats  # noqa: E402
import employers_report  # noqa: E402
import new_entries  # noqa: E402
from build_feed import Board, parse_date  # noqa: E402
from employers_report import name_key  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
VIA = "employers report"
MIN_POSTINGS = 2
LIMIT = 40


def candidates(root: Path, today: dt.date, min_postings=MIN_POSTINGS):
    """Employers with min_postings or more postings and no watchlist entry, most postings first."""
    report = employers_report.build_report(root, today)
    rows = [r for r in report["rows"] if r["total"] >= min_postings and not r["onWatchlist"]]
    return sorted(rows, key=lambda r: (-r["total"], -r["open"], r["employer"].casefold()))


def propose(root: Path, today: dt.date, now: dt.datetime, min_postings=MIN_POSTINGS, limit=LIMIT, probe=True):
    rows = candidates(root, today, min_postings)[:limit]
    env, meta = discover_ats.environment(root)
    taken = employer_ids(root)
    words = new_entries.scope_words(root)
    props, rejected_boards = [], {k[1] for k in env["rejected"]}
    for r in rows:
        pid = new_entries.unique_id(r["employer"], taken)
        entry = {"id": pid, "company": r["employer"], "method": "search", "careersUrl": "", "programs": r["programs"]}
        result = discover_ats.resolve("", entry, env, probe)
        evidence = [f"postings: {r['total']} on the board ({r['open']} open), found through a job board or search"
                    + (f"; also listed as {', '.join(c for c in r['companies'] if c != r['employer'])}"
                       if len(r["companies"]) > 1 else "")]
        base = {"kind": "new", "id": pid, "company": r["employer"], "via": VIA, "programs": r["programs"],
                "segment": r["industries"][0] if r["industries"] else "", "postings": r["total"],
                "region": 0, "careersUrl": ""}
        if "proposal" in result:
            p = result["proposal"]
            sig = new_entries.signals([(t, "") for t in p.get("sampleTitles", [])], words)
            listed = [m for e in p["evidence"] for m in re.findall(r'career-ops lists "([^"]+)"', e)]
            other_name = [n for n in listed if not discover_ats.names_agree(n, name_key(r["employer"]))]
            ok = p["verdict"] == "verified" and not other_name
            if other_name:
                evidence.append(f"check the name: the registry calls this board \"{other_name[0]}\"")
            props.append(dict(base, method=p["method"], sourceUrl=p["sourceUrl"], board=p["board"],
                              verdict="new" if ok else "new-check-name",
                              jobCount=p["jobCount"], designJobs=p["designJobs"], levelJobs=sig["levelJobs"],
                              sampleTitles=p["sampleTitles"],
                              evidence=evidence + [f"job list ({p['verdict']}, via {p['via']}): " + e
                                                   for e in p["evidence"]]))
        else:
            f = result["followUp"]
            board = f"search:{pid}"
            if board in rejected_boards:
                continue
            props.append(dict(base, method="search", sourceUrl="", board=board, verdict="new", jobCount=0,
                              designJobs=0, levelJobs=0, sampleTitles=[],
                              evidence=evidence + [f"no job list proposed: {f['reason']}; checked by web search"]))
    return props, meta, len(rows)


def employer_ids(root: Path):
    """Every watchlist id, in any status, so a proposal never takes one."""
    out = set()
    for p in (root / "watchlist").rglob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(d, dict) and d.get("id"):
            out.add(d["id"])
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-postings", type=int, default=MIN_POSTINGS)
    ap.add_argument("--limit", type=int, default=LIMIT)
    ap.add_argument("--no-probe", action="store_true", help="links and registry only, no slug guessing")
    ap.add_argument("--today", help="YYYY-MM-DD; for tests only")
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    board = Board(root)
    now = dt.datetime.now(board.tz)
    today = parse_date(a.today) if a.today else now.date()
    props, meta, n = propose(root, today, now, a.min_postings, a.limit, not a.no_probe)
    new_entries.write(root, VIA, props, {"note": f"{n} employers with {a.min_postings}+ postings and no watchlist "
                                                 "entry, sent through the discovery probe", "registry": meta},
                      now.isoformat(timespec="minutes"))
    feeds = sum(1 for p in props if p["method"] != "search")
    print(f"# {n} employers outside the watchlist: {len(props)} proposed ({feeds} with a job list, "
          f"{len(props) - feeds} by web search)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
