#!/usr/bin/env python3
"""Refresh the pinned snapshot of the career-ops employer registry in data/registry/.

Standard library only. Run by hand, never on a schedule. It reads a local
checkout of career-ops (https://github.com/career-ops-hq/career-ops) and runs
none of its code:

  git clone https://github.com/career-ops-hq/career-ops /tmp/career-ops
  git -C /tmp/career-ops checkout <commit>
  python3 scripts/refresh_registry.py --source /tmp/career-ops

It writes:
  data/registry/boards.ndjson.gz    one row per board, sorted by careers_url, only the
                                    fields discover_ats.py uses (retired rows left out)
  data/registry/SOURCE.json         the commit, its date, the row count and the file's SHA-256
  data/registry/LICENSE             the registry's licence (CC BY 4.0), copied as is
  data/registry/THIRD_PARTY_NOTICES.md   the notices for rows from third-party lists, copied as is

The same checkout always gives the same files (the gzip header carries no time),
so a refresh shows in a pull request only when the registry really changed.
It changes nothing outside data/registry/.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
REPO_URL = "https://github.com/career-ops-hq/career-ops"
FIELDS = ("ats", "region", "board", "workday_host", "careers_url", "name", "website")
COPIED = ("LICENSE", "THIRD_PARTY_NOTICES.md")


def git(source: Path, *args):
    try:
        out = subprocess.run(["git", "-C", str(source), *args], capture_output=True, text=True, timeout=30, check=True)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def read_rows(source: Path):
    """Every live row of employers/boards/**/*.ndjson, reduced to FIELDS."""
    rows = {}
    for path in sorted((source / "employers" / "boards").rglob("*.ndjson")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except ValueError as exc:
                raise ValueError(f"{path}:{n}: {exc}") from exc
            if not isinstance(d, dict) or d.get("retired") or not d.get("careers_url") or not d.get("name"):
                continue
            rows[d["careers_url"]] = {k: d[k] for k in FIELDS if d.get(k)}
    return [rows[k] for k in sorted(rows)]


def snapshot_bytes(rows):
    text = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0, compresslevel=9) as gz:
        gz.write(text.encode("utf-8"))
    return buf.getvalue()


def refresh(source: Path, root: Path, commit: str = "", committed: str = ""):
    if not (source / "employers" / "boards").is_dir():
        raise SystemExit(f"{source} is not a career-ops checkout: no employers/boards/")
    commit = commit or git(source, "rev-parse", "HEAD")
    committed = committed or git(source, "log", "-1", "--format=%cs", commit or "HEAD")
    if not commit:
        raise SystemExit("can't tell the commit: pass --commit <sha>")
    rows = read_rows(source)
    data = snapshot_bytes(rows)
    out = root / "data" / "registry"
    out.mkdir(parents=True, exist_ok=True)
    (out / "boards.ndjson.gz").write_bytes(data)
    for name in COPIED:
        src = source / "employers" / name
        if src.exists():
            (out / name).write_bytes(src.read_bytes())
    by_ats = {}
    for r in rows:
        by_ats[r["ats"]] = by_ats.get(r["ats"], 0) + 1
    meta = {"source": REPO_URL, "path": "employers/boards/", "commit": commit, "committed": committed,
            "licence": "CC BY 4.0 (see LICENSE and THIRD_PARTY_NOTICES.md)", "rows": len(rows),
            "rowsByAts": dict(sorted(by_ats.items())), "fields": list(FIELDS),
            "file": "boards.ndjson.gz", "sha256": hashlib.sha256(data).hexdigest()}
    (out / "SOURCE.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, help="path to a career-ops checkout at the commit to pin")
    ap.add_argument("--commit", default="", help="the commit, when --source is not a git checkout")
    ap.add_argument("--committed", default="", help="the commit's date (YYYY-MM-DD), when not a git checkout")
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    meta = refresh(Path(a.source), Path(a.root), a.commit, a.committed)
    print(f"# {meta['rows']} registry rows from {meta['commit'][:7]} ({meta['committed']}) -> data/registry/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
