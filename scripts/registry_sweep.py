#!/usr/bin/env python3
"""Read every board in the career-ops registry once and rank the employers that hire designers (WP4).

Standard library only. Pacing and resume follow career-ops `scan-ats-full.mjs` (MIT; see
NOTICE.md). Run by hand, about monthly; never nightly:

  python3 scripts/registry_sweep.py --dry-run --limit 500   # a sample: the report only
  python3 scripts/registry_sweep.py                          # the full sweep (1.5-3 hours)
  python3 scripts/registry_sweep.py --resume                 # carry on after an interruption
  python3 scripts/registry_sweep.py --fresh                  # discard the old progress, start again

What it does:
  1. Takes every board in data/registry/ that fetch_jobs.py can read, leaving out boards
     already on the watchlist (by board, employer name or website), boards already
     proposed for an entry (reports/watchlist-proposals.json) and boards an approver
     rejected (config/watchlist-rejected.json). Boards on job systems this repo can't
     read are counted, not fetched.
  2. Reads each board once through fetch_jobs.run(), the one dispatcher (G2), and keeps
     its design-titled jobs: the same matches() title filter as every other source.
  3. Ranks the boards with at least one design title by in-scope signal: titles naming
     an entry level (intern, co-op, junior, associate, entry, new grad), then titles
     using the program words of config/criteria.md's scope lists, with region (Chicago,
     then the Midwest) as the tiebreaker. See scripts/new_entries.py.
  4. Writes reports/registry-sweep.json and .md: the ranking, counts and timing.
     Without --dry-run it also queues each board with an entry-level design title and a
     program signal as a new-employer proposal in reports/new-employer-proposals.json,
     for the "Watchlist changes to review" issue. Nothing is added to the watchlist
     without an approver's tick there (G4).

Pacing. Requests are grouped in lanes, one per job-system vendor (the registrable domain
the request goes to, e.g. greenhouse.io, myworkdayjobs.com; a board on the employer's own
domain is its own lane). A lane has at most --lane-slots boards in flight and at least
--lane-gap seconds between the starts of its requests, robots.txt included, so no vendor
sees more than about 4 requests a second. Lanes run side by side across --workers
threads. fetch_jobs.py's retries, User-Agent and robots.txt rules apply as always. A lane
whose boards answer HTTP 429 (too many requests) for SUSTAINED_429 boards in a row is
stopped for this run; its unread boards stay queued for --resume.

Resume. Progress is appended to data/cache/registry-sweep-state.jsonl (not committed),
one line per board as it finishes, after a first line recording the settings. Ctrl-C or
SIGTERM stops new boards, lets those in flight finish, and exits with code 130 without
queueing proposals. --resume reads the file and skips every board already done; it
refuses when the settings (registry snapshot, --limit, --ats, title keywords) differ.
Failures that may pass another day (HTTP 429 or 5xx, a network error) are marked
"retry": add --retry-failed to a --resume to read those boards again. If the file
exists, one of --resume or --fresh is required: a long sweep is never restarted from zero
by accident. A finished run (or one whose stopped lanes left boards queued) queues its
proposals; the next run replaces them.

Only job titles and locations are kept, never descriptions (G6).
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import signal
import sys
import threading
import time
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import discover_ats  # noqa: E402
import fetch_jobs  # noqa: E402
import new_entries  # noqa: E402
from build_feed import Board, md, md_link  # noqa: E402
from employers_report import name_key  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
STATE = Path("data") / "cache" / "registry-sweep-state.jsonl"
REPORT = Path("reports") / "registry-sweep.json"
REPORT_MD = Path("reports") / "registry-sweep.md"
VIA = "registry sweep"
STATE_VERSION = 1
WORKERS = 24
LANE_SLOTS = 3
LANE_GAP = 0.25
SUSTAINED_429 = 8
KEEP_TITLES = 25            # design titles kept per board in the state file (title and location only)
SAMPLE_TITLES = 5
UNRANKED_SHOWN = 50


class Interrupted(Exception):
    pass


# --------------------------------------------------------------------------------------
# Lanes and pacing
# --------------------------------------------------------------------------------------

def lane_of(url, method=""):
    """The vendor a request or board belongs to: the registrable domain of its host, or the
    host itself for boards on the employer's own domain."""
    host = (urlsplit(url or "").hostname or "").lower()
    if method in discover_ats.OWN_DOMAIN:
        return host
    return discover_ats.registrable(host) or host


class Pacer:
    """fetch_jobs.PACER: at least `gap` seconds between the starts of requests in one lane."""

    def __init__(self, gap, clock=time.monotonic, sleep=time.sleep):
        self.gap, self.clock, self.sleep = gap, clock, sleep
        self.lock = threading.Lock()
        self.next = {}
        self.requests = {}

    def reserve(self, url):
        lane = lane_of(url)
        with self.lock:
            now = self.clock()
            start = max(now, self.next.get(lane, now))
            self.next[lane] = start + self.gap
            self.requests[lane] = self.requests.get(lane, 0) + 1
        return start - now

    def __call__(self, url):
        wait = self.reserve(url)
        if wait > 0:
            self.sleep(wait)
        return _Null()


class _Null:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# --------------------------------------------------------------------------------------
# Inputs
# --------------------------------------------------------------------------------------

def load_registry(root: Path):
    """(rows, metadata) from the pinned snapshot; ([], None) without one."""
    folder = root / discover_ats.REGISTRY_DIR
    try:
        meta = json.loads((folder / "SOURCE.json").read_text(encoding="utf-8"))
        raw = gzip.decompress((folder / "boards.ndjson.gz").read_bytes())
    except (OSError, ValueError):
        return [], None
    rows = []
    for line in raw.decode("utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            rows.append(r)
    meta = {k: meta.get(k) for k in ("source", "commit", "committed", "rows")}
    meta["sha256"] = hashlib.sha256(raw).hexdigest()
    return rows, meta


def watchlist_index(root: Path):
    """What is already on the watchlist, in any status: board keys, name keys, domains and ids."""
    boards, names, domains, ids = set(), set(), set(), set()
    for p in sorted((root / "watchlist").rglob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if not isinstance(d, dict):
            continue
        ids.add(d.get("id"))
        if d.get("company"):
            names.add(name_key(d["company"]))
        if d.get("method") in fetch_jobs.METHODS and d.get("sourceUrl"):
            boards.add(discover_ats.board_key(d["method"], d["sourceUrl"]))
        for u in (d.get("sourceUrl"), d.get("careersUrl")):
            found = discover_ats.link_board(u or "")
            if found:
                boards.add(discover_ats.board_key(*found))
            dom = discover_ats.domain_of(u or "")
            if dom:
                domains.add(dom)
    return {"boards": boards, "names": names, "domains": domains, "ids": ids}


def taken_boards(root: Path):
    """Boards already proposed for an entry, rejected, or proposed by another source."""
    out = set()
    try:
        report = json.loads((root / "reports" / "watchlist-proposals.json").read_text(encoding="utf-8"))
        out |= {p.get("board") for p in report.get("proposals", []) if isinstance(p, dict)}
    except (OSError, ValueError, AttributeError):
        pass
    out |= {k[1] for k in discover_ats.load_rejected(root)}
    out |= {p.get("board") for p in new_entries.read(root)["proposals"] if p.get("via") != VIA}
    out.discard(None)
    return out


def why_excluded(r, found, index, taken):
    key = discover_ats.board_key(*found)
    if key in index["boards"]:
        return "on the watchlist"
    if name_key(r.get("name", "")) in index["names"]:
        return "on the watchlist"
    if r.get("website") and r["website"].lower() in index["domains"]:
        return "on the watchlist"
    if key in taken:
        return "proposed or rejected already"
    return ""


def plan(rows, root: Path, ats=None):
    """(boards to read, in round-robin order across job systems; counts of everything else)."""
    index, taken = watchlist_index(root), taken_boards(root)
    by_method, seen = {}, set()
    counts = {"registry": len(rows), "unreadable": 0, "excluded": 0, "duplicate": 0, "otherAts": 0}
    for r in rows:
        if ats and r.get("ats") not in ats:
            counts["otherAts"] += 1
            continue
        found = discover_ats.registry_source(r)
        if not found or found[0] not in fetch_jobs.METHODS:
            counts["unreadable"] += 1
            continue
        key = discover_ats.board_key(*found)
        if key in seen:
            counts["duplicate"] += 1
            continue
        seen.add(key)
        if why_excluded(r, found, index, taken):
            counts["excluded"] += 1
            continue
        by_method.setdefault(found[0], []).append({"key": key, "method": found[0], "sourceUrl": found[1],
                                                   "name": r.get("name", ""), "website": r.get("website", ""),
                                                   "careersUrl": r.get("careers_url", ""), "region": r.get("region")})
    for items in by_method.values():
        items.sort(key=lambda b: b["key"])
    order, queues = [], [deque(v) for _, v in sorted(by_method.items())]
    while queues:
        for q in list(queues):
            order.append(q.popleft())
            if not q:
                queues.remove(q)
    return order, counts


def settings_of(meta, limit, ats):
    return {"type": "settings", "version": STATE_VERSION, "registry": (meta or {}).get("sha256"),
            "limit": limit, "ats": sorted(ats) if ats else None,
            "keywords": hashlib.sha256(json.dumps(fetch_jobs.keywords(), sort_keys=True).encode()).hexdigest()[:16]}


# --------------------------------------------------------------------------------------
# State file
# --------------------------------------------------------------------------------------

def read_state(path: Path):
    """(settings line or None, {board key: result}, [session lines]). A torn last line is ignored."""
    settings, done, sessions = None, {}, []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None, {}, []
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        if d.get("type") == "settings" and settings is None:
            settings = d
        elif d.get("type") == "board" and d.get("key"):
            done[d["key"]] = d
        elif d.get("type") == "session":
            sessions.append(d)
    return settings, done, sessions


class StateWriter:
    def __init__(self, path: Path, settings, fresh):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        if fresh:
            path.write_text(json.dumps(settings) + "\n", encoding="utf-8")
        self.f = path.open("a", encoding="utf-8")

    def add(self, d):
        with self.lock:
            self.f.write(json.dumps(d, ensure_ascii=False) + "\n")
            self.f.flush()

    def close(self):
        self.f.close()


# --------------------------------------------------------------------------------------
# Reading one board
# --------------------------------------------------------------------------------------

def light_url(method, url):
    """The same list without descriptions, where the job system allows it (they are never kept)."""
    if method == "greenhouse" and "content=" not in url:
        return url + ("&" if "?" in url else "?") + "content=false"
    return url


def read_board(b, words):
    """One board -> a state line. `words` is new_entries.scope_words(): the title filter
    itself is fetch_jobs.run()'s, the same for every source (G2). Never raises: a failure
    is a line with its error, marked "retry" when it may pass another day (HTTP 429 or 5xx,
    a network error), and "rateLimited" for a 429."""
    out = {"type": "board", "key": b["key"], "method": b["method"], "sourceUrl": b["sourceUrl"], "name": b["name"],
           "website": b["website"], "careersUrl": b["careersUrl"]}
    try:
        rows, total = fetch_jobs.run(b["method"], light_url(b["method"], b["sourceUrl"]))
    except fetch_jobs.FETCH_ERRORS as exc:
        code = getattr(exc, "code", None)
        out.update(status="error", error=f"{type(exc).__name__}: {exc}"[:300])
        if code == 429:
            out.update(retry=True, rateLimited=True)
        elif not isinstance(exc, fetch_jobs.urllib.error.HTTPError) and isinstance(
                exc, (fetch_jobs.urllib.error.URLError, TimeoutError, ConnectionError)) or (code or 0) >= 500:
            out["retry"] = True
        return out
    jobs = [(r[0], r[1]) for r in rows]
    out.update(status="ok", total=total, design=len(jobs), titles=[list(j) for j in jobs[:KEEP_TITLES]])
    if jobs:
        sig = new_entries.signals(jobs, words)
        out.update({k: sig[k] for k in ("levelJobs", "programHits", "programs", "region")})
        if qualifies(out):
            out["identity"] = discover_ats.identity(b["method"], b["sourceUrl"])
    return out


def qualifies(d):
    """A new-employer proposal needs an entry-level design title and a program signal."""
    return d.get("status") == "ok" and d.get("levelJobs", 0) > 0 and bool(d.get("programs"))


# --------------------------------------------------------------------------------------
# The sweep
# --------------------------------------------------------------------------------------

class Sweep:
    def __init__(self, boards, words, writer, workers=WORKERS, slots=LANE_SLOTS, reader=read_board,
                 sustained=None, log=None):
        self.words, self.writer, self.reader = words, writer, reader
        self.workers, self.slots = max(1, workers), max(1, slots)
        self.sustained = SUSTAINED_429 if sustained is None else sustained
        self.lanes = {}
        for b in boards:
            self.lanes.setdefault(lane_of(b["sourceUrl"], b["method"]), deque()).append(b)
        self.order = list(self.lanes)
        self.busy = {lane: 0 for lane in self.lanes}
        self.streak = {lane: 0 for lane in self.lanes}
        self.stopped = {}
        self.stats = {lane: {"boards": 0, "first": None, "last": None, "rateLimited": 0} for lane in self.lanes}
        self.cond = threading.Condition()
        self.stop = threading.Event()
        self.done_count, self.total = 0, len(boards)
        self.log = log or (lambda msg: None)
        self.turn = 0

    def take(self):
        """The next board from a lane with a free slot, or None when nothing is left."""
        with self.cond:
            while True:
                if self.stop.is_set():
                    return None
                waiting = False
                n = len(self.order)
                for i in range(n):
                    lane = self.order[(self.turn + i) % n]
                    q = self.lanes[lane]
                    if not q or lane in self.stopped:
                        continue
                    waiting = True
                    if self.busy[lane] < self.slots:
                        self.turn = (self.turn + i + 1) % n
                        self.busy[lane] += 1
                        return lane, q.popleft()
                if not waiting:
                    return None
                self.cond.wait(0.5)

    def finish(self, lane, b, result, started):
        with self.cond:
            self.busy[lane] -= 1
            st = self.stats[lane]
            st["first"] = started if st["first"] is None else min(st["first"], started)
            st["last"] = time.monotonic()
            if result.get("rateLimited"):
                st["rateLimited"] += 1
                self.streak[lane] += 1
                if self.streak[lane] >= self.sustained and lane not in self.stopped:
                    self.stopped[lane] = f"HTTP 429 on {self.streak[lane]} boards in a row"
                    self.log(f"# lane {lane} stopped: {self.stopped[lane]}; its other boards stay queued for --resume")
            else:
                self.streak[lane] = 0
            st["boards"] += 1
            self.done_count += 1
            self.writer.add(result)
            self.cond.notify_all()

    def work(self):
        while True:
            got = self.take()
            if got is None:
                return
            lane, b = got
            started = time.monotonic()
            try:
                result = self.reader(b, self.words)
            except Exception as exc:            # never lose the sweep to one board
                result = {"type": "board", "key": b["key"], "method": b["method"], "sourceUrl": b["sourceUrl"],
                          "name": b["name"], "website": b.get("website", ""), "careersUrl": b.get("careersUrl", ""),
                          "status": "error", "error": f"{type(exc).__name__}: {exc}"[:300]}
            self.finish(lane, b, result, started)

    def run(self, progress_every=50):
        threads = [threading.Thread(target=self.work, daemon=True) for _ in range(self.workers)]
        last = 0
        try:
            for t in threads:
                t.start()
            while any(t.is_alive() for t in threads):
                for t in threads:
                    t.join(0.2)
                if self.done_count - last >= progress_every:
                    last = self.done_count
                    self.log(f"# {self.done_count} of {self.total} boards read")
        except KeyboardInterrupt:
            self.stop.set()
            with self.cond:
                self.cond.notify_all()
            self.log("# interrupted: finishing the boards in flight (Ctrl-C again to quit now; progress is saved)")
            for t in threads:
                if t.is_alive():
                    t.join()
            raise Interrupted()

    def remaining(self):
        return sum(len(q) for q in self.lanes.values())

    def lane_stats(self):
        out = {}
        for lane, st in self.stats.items():
            if st["boards"] or st["rateLimited"]:
                span = (st["last"] - st["first"]) if st["first"] is not None else 0
                out[lane] = {"boards": st["boards"], "seconds": round(span, 1), "rateLimited": st["rateLimited"],
                             "stopped": self.stopped.get(lane, "")}
        return out


# --------------------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------------------

def sample_titles(d):
    titles = [t for t, _ in d.get("titles", [])]
    level = [t for t in titles if new_entries.is_level(t)]
    return list(dict.fromkeys(level + titles))[:SAMPLE_TITLES]


def estimate(sessions, lane_totals, workers):
    """Seconds a full sweep should take: the slowest lane at its measured rate (lanes run side
    by side), using every session's measurements. None until a lane has been timed."""
    per = {}
    for s in sessions:
        for lane, st in (s.get("lanes") or {}).items():
            agg = per.setdefault(lane, [0, 0.0])
            agg[0] += st.get("boards", 0)
            agg[1] += st.get("seconds", 0.0)
    rates = {lane: b / sec for lane, (b, sec) in per.items() if b >= 5 and sec > 0}
    if not rates:
        return None, {}
    fallback = sorted(rates.values())[len(rates) // 2]
    times = {}
    for lane, n in lane_totals.items():
        times[lane] = n / rates.get(lane, fallback)
    return max(times.values()) if times else None, {k: round(v) for k, v in times.items()}


def build_report(root, rows_done, settings, counts, meta, sessions, lane_totals, now, dry_run, remaining):
    index, taken = watchlist_index(root), taken_boards(root)
    words = new_entries.scope_words(root)
    industries = new_entries.load_industries(root)
    ok = [d for d in rows_done.values() if d.get("status") == "ok"]
    errors = [d for d in rows_done.values() if d.get("status") != "ok"]
    survivors = [d for d in ok if d.get("design", 0) > 0]
    ranked, unranked, ids = [], [], set(index["ids"])
    for d in survivors:
        found = (d["method"], d["sourceUrl"])
        if why_excluded({"name": d.get("name", ""), "website": d.get("website", "")}, found, index, taken):
            continue            # added to the watchlist or proposed since this board was read
        sig = new_entries.signals([tuple(t) for t in d.get("titles", [])], words)
        item = {"company": d.get("name") or d["key"], "method": d["method"], "sourceUrl": d["sourceUrl"],
                "board": d["key"], "careersUrl": d.get("careersUrl", ""), "jobCount": d.get("total", 0),
                "designJobs": d.get("design", 0), "levelJobs": d.get("levelJobs", sig["levelJobs"]),
                "programHits": d.get("programHits", sig["programHits"]), "programs": d.get("programs", sig["programs"]),
                "region": d.get("region", sig["region"]), "sampleTitles": sample_titles(d)}
        (ranked if qualifies(dict(d, status="ok")) else unranked).append((item, d))
    ranked.sort(key=lambda x: new_entries.rank_key(x[0]))
    unranked.sort(key=lambda x: (-x[0]["designJobs"], x[0]["company"].casefold()))
    proposals = []
    for rank, (item, d) in enumerate(ranked, 1):
        idn = d.get("identity") or {}
        evidence = [f"registry: career-ops lists \"{d.get('name')}\" on this board"
                    + (f" (website {d['website']})" if d.get("website") else ""),
                    f"jobs: the board lists {item['jobCount']} jobs, {item['designJobs']} with a design title, "
                    f"{item['levelJobs']} of those at an entry level"]
        verdict = "new"
        if idn.get("name"):
            parts = [p.strip() for p in idn["name"].split(" / ")]
            if any(discover_ats.names_agree(p, name_key(item["company"])) for p in parts):
                evidence.append(f"name: {idn.get('nameFrom')} is \"{idn['name']}\"")
            else:
                evidence.append(f"check the name: {idn.get('nameFrom')} is \"{idn['name']}\", not "
                                f"\"{item['company']}\"")
                verdict = "new-check-name"
        if idn.get("websites"):
            evidence.append("the board links to " + ", ".join(idn["websites"]))
        segment = new_entries.suggest_segment(item["company"], [t for t, _ in d.get("titles", [])], item["programs"],
                                              industries)
        proposals.append(dict(item, kind="new", id=new_entries.unique_id(item["company"], ids), rank=rank, via=VIA,
                              verdict=verdict, segment=segment, evidence=evidence))
    by_error = {}
    for d in errors:
        k = f"{d['method']}: {d.get('error', '').split(':')[0]}"
        by_error[k] = by_error.get(k, 0) + 1
    est, lane_times = estimate(sessions, lane_totals, settings.get("workers"))
    return {"generated": now.isoformat(timespec="minutes"), "dryRun": dry_run, "registry": meta,
            "settings": {k: settings.get(k) for k in ("limit", "ats", "keywords")},
            "counts": dict(counts, planned=counts.get("planned", 0), read=len(rows_done), ok=len(ok),
                           errors=len(errors), designBoards=len(survivors), ranked=len(ranked),
                           unranked=len(unranked), remaining=remaining),
            "estimatedFullSweepSeconds": round(est) if est else None, "laneEstimates": lane_times,
            "sessions": sessions, "errorsByKind": dict(sorted(by_error.items(), key=lambda x: -x[1])),
            "proposals": proposals,
            "unranked": [dict(item, why="no entry-level title" if not item["levelJobs"] else "no program signal")
                         for item, _ in unranked[:UNRANKED_SHOWN]]}


def hours(sec):
    return "unknown" if not sec else (f"{sec / 3600:.1f} hours" if sec >= 3600 else f"{sec / 60:.0f} minutes")


def to_markdown(rep):
    c = rep["counts"]
    reg = rep.get("registry") or {}
    lines = ["# Registry sweep" + (" (dry run)" if rep["dryRun"] else ""), "",
             f"Generated {rep['generated']} by `scripts/registry_sweep.py`. "
             + ("Dry run: nothing was queued for the \"Watchlist changes to review\" issue. " if rep["dryRun"] else
                "The proposals below are queued for the \"Watchlist changes to review\" issue; nothing is added to "
                "the watchlist without an approver's tick. ")
             + f"Registry: career-ops commit `{(reg.get('commit') or '')[:7]}`, {reg.get('rows')} boards.", "",
             "| | Boards |", "|---|---:|",
             f"| In the registry | {c['registry']} |",
             f"| On job systems this repo can't read (not fetched) | {c['unreadable']} |",
             f"| Already on the watchlist, proposed or rejected (not fetched) | {c['excluded']} |",
             f"| Listed twice in the registry | {c['duplicate']} |"]
    if c.get("otherAts"):
        lines.append(f"| Left out by --ats | {c['otherAts']} |")
    if rep["settings"].get("limit"):
        lines.append(f"| Left out by --limit {rep['settings']['limit']} | {c.get('overLimit', 0)} |")
    lines += [f"| **Read** | **{c['read']}** |",
              f"| …answered | {c['ok']} |", f"| …failed (see below) | {c['errors']} |",
              f"| …with at least one design title | {c['designBoards']} |",
              f"| …ranked: an entry-level design title and a program signal | **{c['ranked']}** |",
              f"| Still queued (a lane was stopped or the run was interrupted) | {c['remaining']} |", ""]
    lines += ["## Timing", "",
              f"Estimated full sweep at the measured rates: **{hours(rep.get('estimatedFullSweepSeconds'))}** "
              "(the slowest lane; lanes run side by side).", "",
              "| Session | Started | Ended | Boards | Outcome |", "|---:|---|---|---:|---|"]
    for i, s in enumerate(rep["sessions"], 1):
        lines.append(f"| {i} | {s.get('started', '')} | {s.get('ended', '')} | {s.get('boards', 0)} | "
                     f"{md(s.get('outcome', ''))} |")
    stopped = sorted({lane for s in rep["sessions"] for lane, st in (s.get("lanes") or {}).items() if st.get("stopped")})
    if stopped:
        lines += ["", "Lanes stopped after sustained HTTP 429 (their boards stay queued for `--resume`): "
                  + ", ".join(stopped) + "."]
    lines += ["", "## Ranked", "",
              "In-scope signal first: titles naming an entry level, then titles using a program word from the scope "
              "lists in `config/criteria.md`; region (Chicago, then the Midwest) breaks ties. Programs and segment are "
              "suggestions for the approver to check.", "",
              "| # | Employer | Board | Level / design / all jobs | Programs | Segment | Region | Sample design titles | "
              "Check |", "|---:|---|---|---|---|---|---|---|---|"]
    for p in rep["proposals"]:
        region = {2: "Chicago", 1: "Midwest"}.get(p["region"], "")
        check = "name differs" if p["verdict"] == "new-check-name" else ""
        lines.append(f"| {p['rank']} | `{p['id']}` {md(p['company'])} | {p['method']}: {md_link('board', p['sourceUrl'])} "
                     f"| {p['levelJobs']} / {p['designJobs']} / {p['jobCount']} | {md(', '.join(p['programs']))} | "
                     f"{md(p['segment']) or '—'} | {region} | {md('; '.join(p['sampleTitles']))} | {check} |")
    if not rep["proposals"]:
        lines.append("| — | | | | | | | | |")
    lines += ["", f"## Design titles, not ranked (top {UNRANKED_SHOWN} by design titles)", "",
              "Boards with a design title but no entry-level title or no program word. Not proposed; listed so "
              "nothing is dropped silently.", "",
              "| Employer | Board | Design / all jobs | Why | Sample design titles |", "|---|---|---|---|---|"]
    for u in rep["unranked"]:
        lines.append(f"| {md(u['company'])} | {u['method']}: {md_link('board', u['sourceUrl'])} | "
                     f"{u['designJobs']} / {u['jobCount']} | {u['why']} | {md('; '.join(u['sampleTitles']))} |")
    if not rep["unranked"]:
        lines.append("| — | | | | |")
    lines += ["", "## Failed reads", "", "| Job system: error | Boards |", "|---|---:|"]
    for k, n in rep["errorsByKind"].items():
        lines.append(f"| {md(k)} | {n} |")
    if not rep["errorsByKind"]:
        lines.append("| — | |")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------------------
# Command
# --------------------------------------------------------------------------------------

def sweep(root: Path, now_fn, limit=None, ats=None, resume=False, fresh=False, dry_run=False, workers=WORKERS,
          slots=LANE_SLOTS, gap=LANE_GAP, reader=read_board, state_path=None, log=print, retry_failed=False):
    """Returns (exit code, report or None)."""
    state_path = state_path or (root / STATE)
    rows, meta = load_registry(root)
    if not rows:
        log("# no registry snapshot in data/registry/: nothing to sweep (see scripts/refresh_registry.py)")
        return 0, None
    settings = settings_of(meta, limit, ats)
    old, done, sessions = read_state(state_path)
    if state_path.exists() and not (resume or fresh):
        log(f"# {state_path} holds an earlier sweep ({len(done)} boards read). Run with --resume to carry on, "
            "or --fresh to start again.")
        return 2, None
    if resume and old is not None:
        mismatch = [k for k in ("version", "registry", "limit", "ats", "keywords") if old.get(k) != settings.get(k)]
        if mismatch:
            log(f"# can't resume: the settings differ ({', '.join(mismatch)}). Use the same options, or --fresh.")
            return 2, None
    start_fresh = fresh or old is None
    if start_fresh:
        done, sessions = {}, []
    elif retry_failed:
        done = {k: v for k, v in done.items() if not v.get("retry")}
    order, counts = plan(rows, root, set(ats) if ats else None)
    if limit:
        counts["overLimit"] = max(0, len(order) - limit)
        order = order[:limit]
    counts["planned"] = len(order)
    todo = [b for b in order if b["key"] not in done]
    log(f"# {len(order)} boards to read, {len(order) - len(todo)} already done, {len(todo)} left "
        f"({counts['unreadable']} unreadable and {counts['excluded']} on the watchlist or proposed, not fetched)")
    writer = StateWriter(state_path, settings, start_fresh)
    words = new_entries.scope_words(root)
    pacer = Pacer(gap)
    previous = fetch_jobs.PACER
    fetch_jobs.PACER = pacer
    started = now_fn()
    run = Sweep(todo, words, writer, workers, slots, reader, log=log)
    code, outcome = 0, "finished"
    old_term = signal.getsignal(signal.SIGTERM) if threading.current_thread() is threading.main_thread() else None
    if old_term is not None:
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        run.run()
    except Interrupted:
        code, outcome = 130, "interrupted"
    finally:
        fetch_jobs.PACER = previous
        if old_term is not None:
            signal.signal(signal.SIGTERM, old_term)
    if outcome == "finished" and run.stopped:
        outcome = "lanes stopped after sustained 429: " + ", ".join(sorted(run.stopped))
    session = {"type": "session", "started": started.isoformat(timespec="seconds"),
               "ended": now_fn().isoformat(timespec="seconds"), "boards": run.done_count, "outcome": outcome,
               "workers": workers, "laneSlots": slots, "laneGap": gap, "lanes": run.lane_stats(),
               "requests": dict(sorted(pacer.requests.items()))}
    writer.add(session)
    writer.close()
    _, done, sessions = read_state(state_path)       # the last line for a board wins
    planned_keys = {b["key"] for b in order}
    done = {k: v for k, v in done.items() if k in planned_keys}
    lane_totals = {}
    for r in rows:
        found = discover_ats.registry_source(r)
        if found and found[0] in fetch_jobs.METHODS and (not ats or r.get("ats") in ats):
            lane = lane_of(found[1], found[0])
            lane_totals[lane] = lane_totals.get(lane, 0) + 1
    remaining = len(order) - len(done)
    report = build_report(root, done, dict(settings, workers=workers), counts, meta, sessions, lane_totals, now_fn(),
                          dry_run, remaining)
    out = root / "reports"
    out.mkdir(exist_ok=True)
    (root / REPORT).write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (root / REPORT_MD).write_text(to_markdown(report), encoding="utf-8")
    if not dry_run and code == 0:
        note = f"ranked from {len(done)} registry boards read" + (f"; {remaining} still queued" if remaining else "")
        new_entries.write(root, VIA, report["proposals"], {"note": note, "registry": meta}, report["generated"])
    elif not dry_run:
        log("# proposals not queued: the sweep was interrupted (run --resume)")
    c = report["counts"]
    log(f"# {outcome}: {c['read']} of {len(order)} boards read ({c['errors']} failed), {c['designBoards']} with "
        f"design titles, {c['ranked']} ranked; full sweep estimate {hours(report['estimatedFullSweepSeconds'])}")
    return code, report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=None, help="read at most this many boards (a sample)")
    ap.add_argument("--ats", default="", help="comma-separated job systems to read (default: all readable)")
    ap.add_argument("--dry-run", action="store_true", help="write the report only; queue no proposals")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--resume", action="store_true", help="carry on from the progress file")
    g.add_argument("--fresh", action="store_true", help="discard the progress file and start again")
    ap.add_argument("--retry-failed", action="store_true",
                    help="with --resume: read again the boards that failed with a 429, a 5xx or a network error")
    ap.add_argument("--workers", type=int, default=WORKERS)
    ap.add_argument("--lane-slots", type=int, default=LANE_SLOTS)
    ap.add_argument("--lane-gap", type=float, default=LANE_GAP)
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    board = Board(root)
    ats = {x.strip() for x in a.ats.split(",") if x.strip()} or None
    code, _ = sweep(root, lambda: dt.datetime.now(board.tz), a.limit, ats, a.resume, a.fresh, a.dry_run, a.workers,
                    a.lane_slots, a.lane_gap, log=lambda m: print(m, flush=True),
                    retry_failed=a.retry_failed)
    return code


if __name__ == "__main__":
    sys.exit(main())
