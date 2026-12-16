#!/usr/bin/env python3
"""Write the Trends pages' numbers as report files, for other sites to read.

Standard library only, no AI. The three files hold exactly the data the site's
Trends pages embed, built from the same repo files, so a site that reads them
shows the same figures as the Trends pages:

  reports/skills-dashboard.json   Trends > Skills  (skills_report.dashboard_data())
  reports/timing.json             Trends > Timing  (build_site.timing_data())
  reports/pay.json                Trends > Pay     (build_site.pay_data())

Each is one anonymous row per counted posting (numbers and indexes only: no
ids, titles, companies or links), with the names those indexes point to and
the pages' own caveats. The Build feed Action writes and commits them with
each feed build, the build the public site is published from.

  python3 scripts/trends_reports.py
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_site  # noqa: E402
import skills_report  # noqa: E402
from build_feed import Board, parse_date  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
FILES = ("reports/skills-dashboard.json", "reports/timing.json", "reports/pay.json")


def reports(root: Path, today: dt.date):
    """{path: data} for the three files."""
    board = Board(root)
    skills = skills_report.dashboard_data(skills_report.build_report(root, today), board)
    return dict(zip(FILES, (skills, build_site.timing_data(root, board, today), build_site.pay_data(root, board, today))))


def write(root: Path, today: dt.date):
    out = reports(root, today)
    for rel, data in out.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--today", help="YYYY-MM-DD; for tests only")
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    today = parse_date(a.today) if a.today else dt.datetime.now(Board(root).tz).date()
    out = write(root, today)
    for rel, data in out.items():
        print(f"# {rel}: {len(data['rows'])} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
