#!/usr/bin/env python3
"""Collect new design-titled jobs from every watchlist entry with a public job list.

Standard library only. Run by the daily maintenance Action, overnight before
the routine. For every active watchlist entry whose method is a job system
fetch_jobs.py reads (fetch_jobs.METHODS: greenhouse, lever, ashby, workday,
workable, icims and the rest) it runs
fetch_jobs.py's "new jobs" check: design-titled jobs whose link or requisition
number isn't already on the board.

Every job list is read through fetch_jobs.run(), the one dispatcher (guardrail G2).

It writes:
  reports/candidates.json   machine-readable, for the routine
  reports/candidates.md     the same as a readable page

The routine still decides whether each job qualifies. A failed list is recorded
with its exact error, and the routine checks that entry itself.

Where a job system gives the job's description (in the same response for
fetch_jobs.TEXT_IN_LIST; with one extra call per new job, at most 15 per list a
day, for fetch_jobs.DETAIL), each candidate also gets "suggestedSkills": ids from config/skills.json
found in the description. The description itself is only ever held in memory:
it is never written to a file or printed. Just ID Jobs has no descriptions but
tags jobs with skill names, which are matched the same way.

Flags (WP7). These mark candidates for the routine; they never remove one:
  "old": true          the employer's posting date is more than
                       thresholds.oldPostingDays (90) ago. The routine opens these last.
  "reopened": "<id>"   the job matches a posting closed more than
                       thresholds.reopenAfterDays (30) ago, so it is shown again
                       instead of being hidden as already known. "hidden" postings
                       never come back.
  "possibleRepost"     the description nearly matches another employer's within
                       thresholds.repostWindowDays (90): often an agency repost.
                       Each job with a readable description carries its
                       "fingerprint", a 64-bit SimHash (scripts/fingerprint.py);
                       the report's "fingerprints" list keeps them for the window.
                       Only the hash is stored, never the text.

  python3 scripts/collect_candidates.py
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_jobs  # noqa: E402
import fingerprint  # noqa: E402
import skills_report  # noqa: E402
from build_feed import Board, md, md_link  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
DETAIL_CALLS_PER_ENTRY = 15     # extra calls per job list per run, for systems that need one call per job


class Tagger:
    """Turns a job description into skill ids, and nothing else."""

    def __init__(self, root: Path):
        self.matcher, self.version = None, ""
        try:
            path = root / "config" / "skills.json"
            self.version = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
            taxonomy = skills_report.load_taxonomy(root)
            self.order = [s["id"] for s in taxonomy["skills"]]
            self.matcher = skills_report.Matcher(taxonomy)
        except (OSError, ValueError, KeyError, TypeError):
            self.matcher = None      # no taxonomy: candidates are still collected, without suggestions

    def ids(self, text):
        found = self.matcher.find(text)[0]
        return [i for i in self.order if i in found]


def describe(entry, rows, tagger, carried, detail=None, carried_prints=None):
    """({job url: [skill ids]}, {job url: fingerprint}) for the rows whose description
    could be read.

    `carried` is {url: ids} and `carried_prints` {url: fingerprint} from the last
    report, used only for job systems that need a call per job, so each job is
    fetched once. A job whose description can't be read is simply left out. The
    description is held in memory only: what leaves this function is skill ids and
    a 64-bit hash (guardrail G6).
    """
    skills, prints = {}, {}
    carried, carried_prints = carried or {}, carried_prints or {}
    tagging = tagger is not None and tagger.matcher is not None
    method, calls = entry["method"], 0
    detail = fetch_jobs.DETAIL.get(method) if detail is None else detail.get(method)

    def read(url, text):
        if tagging:
            skills[url] = tagger.ids(text)
        fp = fingerprint.fingerprint(text)
        if fp:
            prints[url] = fp

    for r in rows:
        url = r[3]
        text = getattr(r, "text", "")
        if method in fetch_jobs.TEXT_IN_LIST:
            if text:
                read(url, text)
        elif detail is not None:
            if url in carried_prints:
                prints[url] = carried_prints[url]
            if tagging and url in carried:
                skills[url] = carried[url]
            # One read per job: read again only what the last report doesn't carry. A job whose
            # description was too short to fingerprint keeps its skills and isn't read again.
            need = url not in carried if tagging else url not in carried_prints
            if need and calls < DETAIL_CALLS_PER_ENTRY:
                calls += 1
                try:
                    text = detail(entry.get("sourceUrl", ""), url)
                except fetch_jobs.FETCH_ERRORS:
                    continue
                if text:
                    read(url, text)
        del text
    return skills, prints


def entries(root: Path):
    out = []
    for p in sorted((root / "watchlist").rglob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(d, dict) and d.get("status") == "active" and d.get("method") in fetch_jobs.METHODS:
            out.append(d)
    return out


def check(entry, known, fetcher=None, tagger=None, carried=None, detail=None, carried_prints=None):
    fetcher = fetcher or fetch_jobs.new_jobs
    base = {"id": entry["id"], "company": entry.get("company", ""), "method": entry["method"],
            "sourceUrl": entry.get("sourceUrl", "")}
    try:
        rows, total, hidden = fetcher(entry["method"], entry.get("sourceUrl", ""), known)
    except fetch_jobs.FETCH_ERRORS as exc:
        return {**base, "status": "failed", "error": f"{type(exc).__name__}: {exc}", "total": 0,
                "hiddenKnown": 0, "jobs": []}
    skills, prints = describe(entry, rows, tagger, carried or {}, detail, carried_prints or {})
    jobs = []
    for r in rows:
        t, loc, posted, url = r
        job = {"title": t, "location": loc, "posted": posted, "url": url}
        if getattr(r, "alias", ""):
            job["_alias"] = r.alias     # in memory only: dropped before the report is written
        if url in skills:
            job["suggestedSkills"] = skills[url]
        if url in prints:
            job["fingerprint"] = prints[url]
        jobs.append(job)
    return {**base, "status": "ok", "error": "", "total": total, "hiddenKnown": hidden, "jobs": jobs}


def previous_first_listed(root: Path):
    """entry id -> {url: date first listed}, from the last candidates.json.

    A failed entry keeps the dates it had before in "carriedFirstListed", so a
    list that fails for a day or more doesn't come back with every job counted
    as new.
    """
    try:
        old = json.loads((root / "reports" / "candidates.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    seen = {}
    for e in old.get("entries", []):
        dates = seen.setdefault(e.get("id", ""), {})
        dates.update(e.get("carriedFirstListed") or {})
        for j in e.get("jobs", []):
            if j.get("url"):
                dates[j["url"]] = j.get("firstListed", old.get("date", ""))
    return seen


def previous_suggestions(root: Path, version):
    """entry id -> {url: skill ids} from the last candidates.json, if it used the same taxonomy."""
    try:
        old = json.loads((root / "reports" / "candidates.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(old, dict) or not version or old.get("skillsTaxonomy") != version:
        return {}
    out = {}
    for e in old.get("entries", []):
        for j in e.get("jobs", []):
            if j.get("url") and isinstance(j.get("suggestedSkills"), list):
                out.setdefault(e.get("id", ""), {})[j["url"]] = j["suggestedSkills"]
    return out


def previous_report(root: Path):
    try:
        old = json.loads((root / "reports" / "candidates.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return old if isinstance(old, dict) else {}


def previous_fingerprints(root: Path):
    """(entry id -> {url: fingerprint} from the last report's jobs, and its "fingerprints" history)."""
    old = previous_report(root)
    by_entry = {}
    for e in old.get("entries", []) if isinstance(old.get("entries"), list) else []:
        for j in e.get("jobs", []) if isinstance(e, dict) else []:
            if isinstance(j, dict) and j.get("url") and fingerprint.FINGERPRINT_RE.match(j.get("fingerprint") or ""):
                by_entry.setdefault(e.get("id", ""), {})[j["url"]] = j["fingerprint"]
    history = [h for h in old.get("fingerprints", []) if isinstance(h, dict)] \
        if isinstance(old.get("fingerprints"), list) else []
    return by_entry, history


def thresholds(root: Path):
    try:
        return fetch_jobs.board_config(root).get("thresholds", {})
    except (OSError, ValueError):
        return {}


def flag_reposts(results, history, today: dt.date, t):
    """Mark candidates whose description nearly matches another employer's within the
    window ("possibleRepost"), and return the updated fingerprint history.

    The history keeps one row per job url: its fingerprint, entry, company and the last
    date it was seen, pruned to the window. It is what lets a job added to the board
    (and so gone from the candidates) still be matched against later. A flag only."""
    window = t.get("repostWindowDays", fingerprint.WINDOW_DAYS)
    threshold = t.get("repostSimilarity", fingerprint.THRESHOLD)
    stamp = today.isoformat()
    cutoff = (today - dt.timedelta(days=window)).isoformat()
    rows = {}
    for h in history:
        if fingerprint.FINGERPRINT_RE.match(h.get("fingerprint") or "") and str(h.get("date") or "") >= cutoff \
                and h.get("url"):
            rows[h["url"]] = {k: h.get(k, "") for k in ("fingerprint", "entry", "company", "url", "date")}
    offers = []
    for e in results:
        for j in e["jobs"]:
            if j.get("fingerprint"):
                offer = {"fingerprint": j["fingerprint"], "entry": e["id"], "company": e.get("company", ""),
                         "url": j["url"], "date": stamp, "job": j}
                offers.append(offer)
                rows[j["url"]] = {k: offer[k] for k in ("fingerprint", "entry", "company", "url", "date")}
    for offer, row, score in fingerprint.cross_listings(offers, list(rows.values()), today, threshold, window):
        j = offer["job"]
        if "possibleRepost" not in j:          # best match first
            j["possibleRepost"] = {"company": row.get("company", ""), "entry": row.get("entry", ""),
                                   "url": row.get("url", ""), "similarity": round(score, 3)}
    return sorted(rows.values(), key=lambda r: (r["date"], r["url"]), reverse=True)


# Lists read again, one at a time, after the main pass when they failed in it: Workday's bot
# screen refuses many requests when several lists are read at once (see fetch_jobs.workday_http).
SECOND_TRY_METHODS = ("workday",)
SECOND_TRY_PAUSE = 30             # seconds to wait before the second pass


def collect(root: Path, today: dt.date, now: dt.datetime, fetcher=None, workers=4, known=None, detail=None,
            retry_pause=None):
    t = thresholds(root)
    reopen = fetch_jobs.reopenable(root, today, t.get("reopenAfterDays", 30))
    known = fetch_jobs.known_keys(root, skip=reopen) if known is None else known
    seen = previous_first_listed(root)
    tagger = Tagger(root)
    carried = previous_suggestions(root, tagger.version)
    carried_prints, history = previous_fingerprints(root)
    todo = entries(root)
    fetch_jobs.workday_reset()
    fetch_jobs.workday_deadline(time.monotonic() + fetch_jobs.WORKDAY_BUDGET)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda e: check(e, known, fetcher, tagger, carried.get(e["id"]), detail,
                                                carried_prints.get(e["id"])), todo))
    again = [i for i, r in enumerate(results) if r["status"] == "failed" and r["method"] in SECOND_TRY_METHODS]
    pause = SECOND_TRY_PAUSE if retry_pause is None else retry_pause
    if again and pause:
        time.sleep(pause)
    fetch_jobs.workday_reset()          # the second pass gets its own WORKDAY_GIVE_UP refusals
    for i in again:
        e = todo[i]
        results[i] = check(e, known, fetcher, tagger, carried.get(e["id"]), detail, carried_prints.get(e["id"]))
        results[i]["secondTry"] = True
    fetch_jobs.workday_deadline(None)
    old_days = t.get("oldPostingDays", 90)
    for e in results:
        dates = seen.get(e["id"], {})
        for j in e["jobs"]:
            alias = j.pop("_alias", "")
            j["firstListed"] = dates.get(j["url"]) or dates.get(alias) or today.isoformat()
            j.update(fetch_jobs.flags(j["posted"], j["url"], reopen, today, old_days))
        if e["status"] == "failed" and dates:
            e["carriedFirstListed"] = dates
    history = flag_reposts(results, history, today, t)
    return {"date": today.isoformat(), "generated": now.isoformat(timespec="minutes"),
            "skillsTaxonomy": tagger.version, "oldPostingDays": old_days, "entries": results,
            "fingerprints": history}


def flag_text(job):
    out = []
    if job.get("old"):
        out.append("old")
    if job.get("reopened"):
        out.append(f"reopened: {md(job['reopened'])}")
    rp = job.get("possibleRepost")
    if isinstance(rp, dict):
        out.append(f"possible repost of {md(rp.get('company', ''))} ({md_link('link', rp.get('url', ''))})")
    return "; ".join(out)


def to_markdown(report, tz_label="CT"):
    entries_ = report["entries"]
    n_jobs = sum(len(e["jobs"]) for e in entries_)
    n_new = sum(1 for e in entries_ for j in e["jobs"] if j.get("firstListed") == report["date"])
    failed = [e for e in entries_ if e["status"] != "ok"]
    lines = [f"# Candidate jobs: {report['date']}", "",
             f"Generated {report['generated']} by the daily maintenance Action. "
             f"{len(entries_)} job lists checked, {len(failed)} failed, {n_jobs} design-titled jobs "
             f"not yet on the board, **{n_new} first listed today**. Titles are only a first filter: the routine "
             "qualifies each one, starting with jobs first listed since its last run. Suggested skills are "
             "keyword matches from the job's description, for the routine to check, not a final list. "
             "Flags never remove a job: **old** means the employer posted it more than "
             f"{report.get('oldPostingDays', 90)} days ago (open these last), **reopened** names a closed posting "
             "listed again (re-vet it and reopen that file), and **possible repost** means its description "
             "nearly matches another employer's (often an agency).", "",
             "| Entry | Company | Result | New jobs | Already on board |", "|---|---|---|---:|---:|"]
    for e in entries_:
        result = "ok" if e["status"] == "ok" else f"failed: {e['error']}"
        lines.append(f"| {md(e['id'])} | {md(e['company'])} | {md(result)} | {len(e['jobs'])} | {e['hiddenKnown']} |")
    lines.append("")
    for e in entries_:
        if not e["jobs"]:
            continue
        lines += [f"## {md(e['company'])} ({md(e['id'])})", "",
                  "| Title | Location | Posted | First listed | Link | Flags | Suggested skills |",
                  "|---|---|---|---|---|---|---|"]
        for j in sorted(e["jobs"], key=lambda j: j.get("firstListed", ""), reverse=True):
            fl = j.get("firstListed", "")
            lines.append(f"| {md(j['title'])} | {md(j['location'])} | {md(j['posted'])} | "
                         f"{'**' + fl + '**' if fl == report['date'] else md(fl)} | {md_link('link', j['url'])} | "
                         f"{flag_text(j)} | {md(', '.join(j.get('suggestedSkills', [])))} |")
        lines.append("")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    board = Board(root)
    now = dt.datetime.now(board.tz)
    report = collect(root, now.date(), now)
    out = root / "reports"
    out.mkdir(exist_ok=True)
    (out / "candidates.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "candidates.md").write_text(to_markdown(report, board.tz_label) + "\n", encoding="utf-8")
    failed = [e["id"] for e in report["entries"] if e["status"] != "ok"]
    print(f"# {len(report['entries'])} job lists, {sum(len(e['jobs']) for e in report['entries'])} new jobs, "
          f"{len(failed)} failed{': ' + ', '.join(failed) if failed else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
