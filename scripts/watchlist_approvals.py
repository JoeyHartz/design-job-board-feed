#!/usr/bin/env python3
"""The "Watchlist changes to review" issue: approve or reject watchlist proposals in batches.

Standard library only. Used by the Watchlist approvals workflow. Two kinds of proposal:

  feed changes    reports/watchlist-proposals.json (scripts/discover_ats.py): switch an
                  entry checked by search or page to its job system's list
  new employers   reports/new-employer-proposals.json (scripts/registry_sweep.py and
                  scripts/discover_new_employers.py, via scripts/new_entries.py): add an
                  employer that isn't on the watchlist yet

Feed changes come first in the queue, then new employers in their ranked order. This is
the only script that changes a watchlist entry's method or sourceUrl, or adds an entry,
and only for a proposal an approver ticked (guardrail G4).

  python3 scripts/watchlist_approvals.py render
      Writes reports/watchlist-approvals.md, the issue body: the next batch of at most
      25 proposals (BATCH), each with
      Approve, Reject and Decide later boxes, plus "Approve all verified" and
      "Apply my choices". Prints the number shown.

  python3 scripts/watchlist_approvals.py apply <issue-body-file> --approver <login>
      Applies the ticked boxes, only when "Apply my choices" is ticked:
      Approve      -> the entry's method and sourceUrl become the proposal's; careersUrl
                      is kept; a statusHistory line names the approver and the evidence.
                      For a new employer: a new active entry is written, with the
                      proposal's method, sourceUrl, careersUrl, programs and segment
                      (suggestions: edit the file afterwards if they're wrong) and a
                      statusHistory line naming the approver and the evidence
      Reject       -> the entry and board go into config/watchlist-rejected.json and
                      are never proposed again
      Decide later -> the proposal moves to the back of the queue
                      (config/watchlist-deferred.json)
      "Approve all verified" approves every verified proposal in the batch that isn't
      ticked otherwise. Name-only proposals, proposals that share a board with another
      entry (brands on one employer's site) and new employers are approved only by their
      own tick.
      Prints a JSON summary.

Safety:
  - Only an entry id and a board key are read from the issue. The method and sourceUrl
    always come from the committed proposals file, and the board key ticked must still
    be the one proposed, so editing the issue text can't point an entry anywhere else.
  - Only proposals in the current batch count; ticks on anything else are reported
    and ignored.
  - Only active entries still checked by search or page are changed. A new employer is
    added only while no entry has its id or its board.
  - The next batch opens only after the routine has run once on the last one: after an
    approval, the issue shows no boxes until a collection log timed later than that
    approval exists in logs/. Approvals carry their time ("at"); one recorded with a
    date only counts as the end of that day, so it waits for a run on a later day.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_feed import Board, dump_json, md, md_link, parse_date  # noqa: E402
from discover_ats import board_key  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
BATCH = 25
PROPOSALS = Path("reports") / "watchlist-proposals.json"
NEW_PROPOSALS = Path("reports") / "new-employer-proposals.json"
REJECTED = Path("config") / "watchlist-rejected.json"
DEFERRED = Path("config") / "watchlist-deferred.json"
SCOPE_METHODS = ("search", "page")
APPROVED_PREFIX = "feed method approved"
NEW_PREFIX = "new entry approved"
MARKER = "<!-- watchlist-approvals:v1 -->"
ID = r"[A-Za-z0-9_\-.~:@+]+"
ITEM_RE = re.compile(rf"^\s*[-*]\s+\[([ xX])\]\s+(Approve|Reject|Decide later)\s+`({ID})`\s+→\s+`([^`\s]+)`", re.M)
ALL_RE = re.compile(r"^\s*[-*]\s+\[[xX]\]\s+\*\*Approve all verified\*\*", re.M)
APPLY_RE = re.compile(r"^\s*[-*]\s+\[[xX]\]\s+\*\*Apply my choices\*\*", re.M)
LOG_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(?:(\d{2})(\d{2})-CT)?.*_collection\.md$")


def read_list(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def write_list(path: Path, items):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def watchlist(root: Path):
    """{id: (path, entry)} for every readable entry outside _errors."""
    out = {}
    for p in sorted((root / "watchlist").rglob("*.json")):
        if "_errors" in p.parts:
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(d, dict) and d.get("id"):
            out[d["id"]] = (p, d)
    return out


def approval_time(h, tz):
    """When a statusHistory line was written: its "at" time, or the end of its date when it
    has none (approvals before Dec 5, 2026 carry a date only), or None."""
    try:
        at = dt.datetime.fromisoformat(h.get("at") or "")
        return at if at.tzinfo else at.replace(tzinfo=tz)
    except (TypeError, ValueError):
        day = parse_date(h.get("date"))
        return dt.datetime.combine(day, dt.time(23, 59, 59), tz) if day else None


def last_approval(entries, tz):
    """The latest time a proposal was approved, from the entries' statusHistory."""
    times = [approval_time(h, tz) for _, d in entries.values() for h in d.get("statusHistory") or []
             if isinstance(h, dict) and str(h.get("reason", "")).startswith((APPROVED_PREFIX, NEW_PREFIX))]
    times = [x for x in times if x]
    return max(times) if times else None


def log_time(name, tz):
    """The time in a collection log's name (2026-12-05_1629-CT_collection.md, Chicago time),
    or the start of its day when the name has no time; None for any other file."""
    m = LOG_RE.match(name)
    day = parse_date(m.group(1)) if m else None
    if not day:
        return None
    hh, mm = (int(m.group(2)), int(m.group(3))) if m.group(2) else (0, 0)
    return dt.datetime.combine(day, dt.time(hh, mm), tz)


def routine_ran_after(root: Path, when, tz):
    """True when a collection log timed after `when` exists."""
    logs = root / "logs"
    if not logs.is_dir():
        return False
    return any((t := log_time(p.name, tz)) and t > when for p in logs.rglob("*_collection.md"))


def entry_boards(entries):
    """Board keys of every entry's job list, so a new employer is never added twice."""
    return {board_key(d.get("method"), d["sourceUrl"]) for _, d in entries.values() if d.get("sourceUrl")}


def state(root: Path):
    """(batch, queue length, waiting-since date or None). The batch is what the issue shows."""
    try:
        report = json.loads((root / PROPOSALS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = {}
    entries = watchlist(root)
    rejected = {(d.get("id"), d.get("board")) for d in read_list(root / REJECTED)}
    deferred = {d.get("id"): (d.get("date", ""), d.get("board")) for d in read_list(root / DEFERRED)}
    queue = []
    for i, p in enumerate(report.get("proposals") or []):
        if not isinstance(p, dict) or (p.get("id"), p.get("board")) in rejected:
            continue
        found = entries.get(p.get("id"))
        if not found:
            continue
        _, d = found
        if d.get("status") != "active" or d.get("method") not in SCOPE_METHODS:
            continue
        later = deferred.get(p["id"])
        rank = (1, later[0], i) if later and later[1] == p.get("board") else (0, "", i)
        queue.append((rank, p))
    taken = entry_boards(entries)
    try:
        new = json.loads((root / NEW_PROPOSALS).read_text(encoding="utf-8")).get("proposals") or []
    except (OSError, ValueError, AttributeError):
        new = []
    rejected_boards = {b for _, b in rejected}
    for i, p in enumerate(new):
        if not isinstance(p, dict) or not p.get("id") or not p.get("board") or p["id"] in entries:
            continue
        if p["board"] in rejected_boards or p["board"] in taken:
            continue
        p = dict(p, kind="new")
        later = deferred.get(p["id"])
        rank = (3, later[0], i) if later and later[1] == p["board"] else (2, "", i)
        queue.append((rank, p))
    queue = [p for _, p in sorted(queue, key=lambda x: x[0])]
    tz = Board(root).tz
    last = last_approval(entries, tz)
    if last and not routine_ran_after(root, last, tz):
        return [], len(queue), last
    return queue[:BATCH], len(queue), None


def render(root: Path, repo_url: str = ""):
    batch, total, waiting = state(root)
    lines = [MARKER, ""]
    if waiting:
        when = (f"{waiting:%Y-%m-%d}" if (waiting.hour, waiting.minute) == (23, 59)
                else f"{waiting:%Y-%m-%d} at {waiting:%H:%M} CT")
        lines += [f"**Waiting for the routine.** A batch was approved on {when}. The next batch opens after the "
                  "daily routine has run once on it, so its new job lists are reviewed before more are added. "
                  f"{total} proposal{'s' if total != 1 else ''} waiting.", ""]
        return "\n".join(lines), 0
    if not batch:
        lines += ["Nothing to review right now. Run `scripts/discover_ats.py` (or the Watchlist approvals Action "
                  "with *rediscover*) to look for more.", ""]
        return "\n".join(lines), 0
    n_new = sum(1 for p in batch if p.get("kind") == "new")
    lines += [f"**{len(batch)} of {total} proposed watchlist changes.** A feed change switches a company from a web "
              "search or careers page to its job system's public list, read every night by the maintenance Action. "
              "A new employer adds a company that isn't on the watchlist yet. "
              "Nothing changes until you tick **Apply my choices**.", ""]
    if n_new:
        jobs = sum(p.get("designJobs", 0) for p in batch if p.get("kind") == "new")
        lines += [f"This batch has {n_new} new employer{'s' if n_new != 1 else ''}, with {jobs} design-titled jobs "
                  "between them: approving them all would put those jobs on the routine's candidate list the next "
                  "night (it reviews at most 30 new postings a run).", ""]
    lines += ["- **Approve** switches the entry to the job list shown (its careers link is kept), or for a new "
              "employer adds it to the watchlist with the programs and segment shown (edit the file afterwards if "
              "they're wrong).",
              "- **Reject** keeps it as it is and never proposes this board for it again.",
              "- **Decide later** moves it to the back of the queue. Leaving it unticked keeps it in the next list.",
              "- **Verified** means a link on record or the company's own domain ties the board to the company. "
              "**Name only** means only the board's own name matches: check the sample titles, and tick it "
              "yourself; \"Approve all verified\" skips it. **New employers** also need their own tick.", "",
              "After an approval, the next batch opens once the daily routine has run on the new job lists.", "",
              "- [ ] **Apply my choices**",
              "- [ ] **Approve all verified** in this batch (except any you tick Reject or Decide later)", ""]
    for p in batch:
        if p.get("kind") == "new":
            lines += render_new(p)
            continue
        label = "verified" if p.get("verdict") == "verified" else "name only: check before approving"
        file_link = f"{repo_url}/blob/main/{p.get('file')}" if repo_url else p.get("file", "")
        titles = "; ".join(p.get("sampleTitles") or []) or "none with a design title right now"
        lines += [f"### {md(p.get('company'))} ({label})", "",
                  f"Now: {md(p.get('currentMethod'))} · proposed: **{md(p.get('method'))}** "
                  f"{md_link(p.get('sourceUrl'), p.get('sourceUrl'))} · [entry]({file_link})", "",
                  f"{p.get('jobCount', 0)} jobs listed, {p.get('designJobs', 0)} with a design title: {md(titles)}", ""]
        for ev in p.get("evidence") or []:
            lines.append(f"> {md(ev)}  ")
        if p.get("sameBoardAs"):
            lines.append(f"> ⚠️ same job list as {md(', '.join(p['sameBoardAs']))}: approve only one of them "
                         "(\"Approve all verified\" skips these)  ")
        if p.get("designJobs", 0) > 30:
            lines.append(f"> ⚠️ {p['designJobs']} design-titled jobs: all of them reach the routine's candidate "
                         "list the night after approval  ")
        for o in p.get("alsoSeen") or []:
            lines.append(f"> also seen, not proposed: {md(o.get('method'))} {md(o.get('sourceUrl'))} "
                         f"({md(o.get('verdict'))})  ")
        lines += ["", f"- [ ] Approve `{p['id']}` → `{p['board']}`",
                  f"- [ ] Reject `{p['id']}` → `{p['board']}`",
                  f"- [ ] Decide later `{p['id']}` → `{p['board']}`", ""]
    lines += ["- [ ] **Apply my choices**", ""]
    return "\n".join(lines), len(batch)


def render_new(p):
    """The block for one new-employer proposal."""
    check = " — check the name" if p.get("verdict") == "new-check-name" else ""
    region = {2: ", Chicago", 1: ", Midwest"}.get(p.get("region", 0), "")
    if p.get("sourceUrl"):
        target = f"**{md(p.get('method'))}** {md_link(p.get('sourceUrl'), p.get('sourceUrl'))}"
    else:
        target = f"**{md(p.get('method'))}**" + (f" (careers page {md_link(p.get('careersUrl'), p.get('careersUrl'))})"
                                                  if p.get("careersUrl") else "")
    titles = "; ".join(p.get("sampleTitles") or []) or "none with a design title right now"
    out = [f"### New employer: {md(p.get('company'))} ({md(p.get('via', ''))}{region}{check})", "",
           f"Proposed: {target} · programs **{md(', '.join(p.get('programs') or []))}** · segment "
           f"**{md(p.get('segment') or 'to fill in')}** · id `{p['id']}`", "",
           f"{p.get('jobCount', 0)} jobs listed, {p.get('designJobs', 0)} with a design title, "
           f"{p.get('levelJobs', 0)} of those at an entry level: {md(titles)}", ""]
    for ev in p.get("evidence") or []:
        out.append(f"> {md(ev)}  ")
    if p.get("designJobs", 0) > 30:
        out.append(f"> ⚠️ {p['designJobs']} design-titled jobs: all of them reach the routine's candidate list the "
                   "night after approval  ")
    out += ["", f"- [ ] Approve `{p['id']}` → `{p['board']}`", f"- [ ] Reject `{p['id']}` → `{p['board']}`",
            f"- [ ] Decide later `{p['id']}` → `{p['board']}`", ""]
    return out


def new_entry(p, approver, stamp, timed=None):
    """The watchlist entry an approved new-employer proposal becomes."""
    progs = [x for x in ("ID", "GD", "UX") if x in (p.get("programs") or [])] or ["ID", "GD", "UX"]
    where = f"{p['method']} ({p['sourceUrl']})" if p.get("sourceUrl") else p.get("method", "search")
    return {"schemaVersion": 1, "id": p["id"], "company": p.get("company") or p["id"], "programs": progs,
            "status": "active", "method": p.get("method") or "search", "sourceUrl": p.get("sourceUrl", ""),
            "careersUrl": p.get("careersUrl", ""), "segment": p.get("segment", ""), "lastChecked": "", "found": 0,
            "statusHistory": [{"date": stamp, **(timed or {}), "status": "active",
                               "reason": f"{NEW_PREFIX} by {approver} in the watchlist review: found by "
                                         f"{p.get('via', 'discovery')}, checked by {where}; {evidence_note(p)}"}]}


def parse(body: str):
    """({id: {action, ...}}, {id: board}, approve_all, apply)."""
    ticks, boards = {}, {}
    for mark, action, pid, board in ITEM_RE.findall(body or ""):
        boards.setdefault(pid, board)
        if mark.lower() == "x":
            ticks.setdefault(pid, set()).add((action, board))
    return ticks, boards, bool(ALL_RE.search(body or "")), bool(APPLY_RE.search(body or ""))


def evidence_note(p):
    if p.get("kind") == "new":
        return (f"{p.get('jobCount', 0)} jobs listed, {p.get('designJobs', 0)} design-titled, "
                f"{p.get('levelJobs', 0)} entry-level when proposed")
    checks = [k for k in ("link", "domain", "name") if any(e.startswith(k + ":") for e in p.get("evidence") or [])]
    return f"{p.get('verdict')} by {', '.join(checks) or 'nothing'} (found via {p.get('via')})"


def apply(root: Path, body: str, today: dt.date, approver: str = "a person", at=None):
    done = {"approved": [], "added": [], "rejected": [], "deferred": [], "conflicts": [], "notInBatch": [],
            "skipped": []}
    ticks, _, approve_all, go = parse(body)
    if not go:
        done["skipped"].append("Apply my choices was not ticked")
        return done
    batch, _, _ = state(root)
    in_batch = {p["id"]: p for p in batch}
    choice = {}
    for pid, acts in sorted(ticks.items()):
        p = in_batch.get(pid)
        if not p or any(board != p["board"] for _, board in acts):
            done["notInBatch"].append(pid)
            continue
        kinds = {a for a, _ in acts}
        if len(kinds) > 1:
            done["conflicts"].append(pid)
            continue
        choice[pid] = kinds.pop()
    if approve_all:
        for pid, p in in_batch.items():
            if pid not in choice and pid not in done["conflicts"] and p.get("verdict") == "verified" \
                    and not p.get("sameBoardAs") and p.get("kind") != "new":
                choice[pid] = "Approve"
    entries = watchlist(root)
    stamp = today.isoformat()
    timed = {"at": at.isoformat(timespec="minutes")} if at else {}
    rejected, deferred = read_list(root / REJECTED), read_list(root / DEFERRED)
    for pid in sorted(choice):
        p, action = in_batch[pid], choice[pid]
        if p.get("kind") == "new" and action == "Approve":
            if pid in entries or p["board"] in entry_boards(entries):
                done["skipped"].append(pid)
                continue
            d = new_entry(p, approver, stamp, timed)
            path = root / Board(root).target_dir("watchlist", d) / f"{pid}.json"
            if path.exists():
                done["skipped"].append(pid)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(dump_json(d), encoding="utf-8")
            entries[pid] = (path, d)
            deferred = [x for x in deferred if x.get("id") != pid]
            done["added"].append(pid)
            continue
        if action == "Approve":
            path, d = entries[pid]
            if d.get("status") != "active" or d.get("method") not in SCOPE_METHODS:
                done["skipped"].append(pid)
                continue
            old = d.get("method")
            d["method"], d["sourceUrl"] = p["method"], p["sourceUrl"]
            d.setdefault("statusHistory", []).append({
                "date": stamp, **timed, "status": d.get("status", "active"),
                "reason": f"{APPROVED_PREFIX} by {approver} in the watchlist review: method changed from {old} "
                          f"to {p['method']} ({p['sourceUrl']}); {evidence_note(p)}"})
            path.write_text(dump_json(d), encoding="utf-8")
            deferred = [x for x in deferred if x.get("id") != pid]
            done["approved"].append(pid)
        elif action == "Reject":
            rejected.append({"id": pid, "company": p.get("company", ""), "board": p["board"],
                             "sourceUrl": p.get("sourceUrl", ""), "date": stamp, "by": approver})
            deferred = [x for x in deferred if x.get("id") != pid]
            done["rejected"].append(pid)
        else:
            deferred = [x for x in deferred if x.get("id") != pid]
            deferred.append({"id": pid, "board": p["board"], "date": stamp, "by": approver})
            done["deferred"].append(pid)
    if done["rejected"]:
        write_list(root / REJECTED, sorted(rejected, key=lambda x: (x.get("id", ""), x.get("board", ""))))
    if done["deferred"] or (root / DEFERRED).exists():
        write_list(root / DEFERRED, sorted(deferred, key=lambda x: (x.get("date", ""), x.get("id", ""))))
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render")
    r.add_argument("--repo-url", default="")
    a_ = sub.add_parser("apply")
    a_.add_argument("body_file")
    a_.add_argument("--approver", default="a person")
    a_.add_argument("--today", help="YYYY-MM-DD; for tests only")
    for s in (r, a_):
        s.add_argument("--root", default=str(DEFAULT_ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    if a.cmd == "render":
        text, n = render(root, a.repo_url)
        (root / "reports").mkdir(exist_ok=True)
        (root / "reports" / "watchlist-approvals.md").write_text(text, encoding="utf-8")
        print(n)
    else:
        board = Board(root)
        now = dt.datetime.now(board.tz)
        today = parse_date(a.today) if a.today else now.date()
        body = Path(a.body_file).read_text(encoding="utf-8")
        print(json.dumps(apply(root, body, today, a.approver, at=None if a.today else now)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
