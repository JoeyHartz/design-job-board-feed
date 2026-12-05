#!/usr/bin/env python3
"""Read a watchlist entry's public job list and print the jobs, one per line.

Standard library only. Use this for watchlist entries whose method is a job
system with a public list: greenhouse, lever, ashby, bamboohr, smartrecruiters
or workday. It replaces fetching those lists with WebFetch, which can't send
the POST request Workday needs and summarizes long lists.

  python3 scripts/fetch_jobs.py <watchlist id>            # design-related jobs not yet on the board
  python3 scripts/fetch_jobs.py <watchlist id> --known    # also show design jobs already on the board
  python3 scripts/fetch_jobs.py <watchlist id> --all      # every job, on the board or not
  python3 scripts/fetch_jobs.py --method workday --url <sourceUrl> [--all]

Output is tab-separated: title, location, posted date (if given), URL.
The last line starts with "# " and gives the counts, or "# ERROR " and the
exact error. Exit code 0 on success, 1 on error.

Design-related means the title contains a word or phrase from config/board.json
"jobKeywords" (design, designer, CMF, UX, graphic, packaging, ...) and no word
from "jobExcludeWords" (engineer, engineering). Level
(intern, co-op, entry-level) is not filtered here: qualify each job with
config/criteria.md, and use --all if a list may hide design roles under other titles.

sourceUrl formats:
  greenhouse       https://boards-api.greenhouse.io/v1/boards/<board>/jobs
  lever            https://api.lever.co/v0/postings/<company>?mode=json
  ashby            https://api.ashbyhq.com/posting-api/job-board/<org>
  bamboohr         https://<company>.bamboohr.com/careers/list
  smartrecruiters  https://api.smartrecruiters.com/v1/companies/<company>/postings
  workday          https://<tenant>.<wdN>.myworkdayjobs.com/<site>   (the public careers site URL)
  justidjobs       https://justidjobs.com/jobs?level=internship%2Centry  (levels in the link are kept;
                   the URL shown is the employer apply link the board gives, or the job's
                   justidjobs.com page where that link is LinkedIn)

Jobs whose link is on a host in config/board.json "blockedUrlHosts" (LinkedIn) are
never shown, for any method.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (compatible; job-board-feed/1.0)"
TIMEOUT = 30


def http(url, data=None):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST" if body else "GET")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                # Workday's bot screen answers Python's urllib with 429 even on
                # the first request, while curl gets through from the same
                # machine. Try curl before waiting and retrying.
                result = curl_json(url, headers, body)
                if result is not None:
                    return result
            if exc.code < 500 and exc.code != 429 or attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise
        time.sleep(3 * (attempt + 1))   # temporary error: wait and retry


def curl_json(url, headers, body=None):
    """Fetch JSON with the curl command; return None if curl is missing or fails."""
    curl = shutil.which("curl")
    if not curl:
        return None
    cmd = [curl, "-sS", "--fail", "--compressed", "-m", str(TIMEOUT), url]
    for key, value in headers.items():
        cmd += ["-H", f"{key}: {value}"]
    if body is not None:
        cmd += ["--data-binary", "@-"]
    try:
        out = subprocess.run(cmd, input=body, capture_output=True, timeout=TIMEOUT + 10, check=True).stdout
        return json.loads(out.decode("utf-8", errors="replace"))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


class Row(tuple):
    """One job: (title, location, posted, url), exactly as before.

    `alias` is an earlier link for the same job, when the link shown was
    swapped (see justidjobs), so collect_candidates.py keeps its first-listed date.

    `text` carries the job's description when the job system sends it in the
    same response. It lives in memory only, for collect_candidates.py to pull
    skill ids from: it is not part of the tuple, so it is never printed, and
    it must never be written to a file or a log.
    """
    text = ""
    alias = ""


def row(title, location, posted, url, text="", alias=""):
    r = Row((title, location, posted, url))
    r.text = text if isinstance(text, str) else ""
    r.alias = alias if isinstance(alias, str) else ""
    return r


def plain_text(value):
    """Text from a description that may be HTML, or HTML that was escaped once more."""
    text = html.unescape(value if isinstance(value, str) else "")
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(html.unescape(text).split())


def greenhouse(url):
    # content=true adds each job's description ("content") to the same response.
    if "content=" not in url:
        url += ("&" if "?" in url else "?") + "content=true"
    d = http(url)
    for j in d.get("jobs", []):
        # first_published is when the job went up; updated_at changes whenever it is edited.
        yield row(j.get("title", ""), (j.get("location") or {}).get("name", ""),
                  (j.get("first_published") or j.get("updated_at") or "")[:10],
                  j.get("absolute_url", ""), plain_text(j.get("content")))


def lever(url):
    if "mode=json" not in url:
        url += ("&" if "?" in url else "?") + "mode=json"
    for j in http(url):
        cats = j.get("categories") or {}
        lists = [x for x in (j.get("lists") or []) if isinstance(x, dict)]
        text = " ".join([plain_text(j.get("descriptionPlain") or j.get("description"))]
                        + [plain_text(f"{x.get('text', '')}: {x.get('content', '')}") for x in lists])
        yield row(j.get("text", ""), cats.get("location", ""), "", j.get("hostedUrl", ""), text)


def ashby(url):
    d = http(url)
    for j in d.get("jobs", []):
        yield row(j.get("title", ""), j.get("location", ""), (j.get("publishedAt") or "")[:10], j.get("jobUrl", ""),
                  plain_text(j.get("descriptionPlain") or j.get("descriptionHtml")))


def bamboohr(url):
    d = http(url)
    base = f"{urlsplit(url).scheme}://{urlsplit(url).netloc}"
    for j in d.get("result", []):
        loc = j.get("location") or {}
        where = ", ".join(x for x in (loc.get("city"), loc.get("state")) if x)
        yield row(j.get("jobOpeningName", ""), where, "", f"{base}/careers/{j.get('id')}")


def smartrecruiters(url):
    offset = 0
    while True:
        sep = "&" if "?" in url else "?"
        d = http(f"{url}{sep}limit=100&offset={offset}")
        content = d.get("content", [])
        for j in content:
            loc = j.get("location") or {}
            where = ", ".join(x for x in (loc.get("city"), loc.get("region"), loc.get("country")) if x)
            company = (j.get("company") or {}).get("identifier", "")
            yield row(j.get("name", ""), where, (j.get("releasedDate") or "")[:10],
                      f"https://jobs.smartrecruiters.com/{company}/{j.get('id')}")
        offset += len(content)
        if not content or offset >= d.get("totalFound", 0):
            break


def workday(url, search="", cap=2000):
    """url is the public site, e.g. https://generalmotors.wd5.myworkdayjobs.com/Careers_GM"""
    parts = urlsplit(url)
    tenant = parts.netloc.split(".")[0]
    segs = [s for s in parts.path.split("/") if s]
    if segs and re.fullmatch(r"[a-z]{2}-[A-Z]{2}", segs[0]):
        segs = segs[1:]                      # drop a locale like en-US
    if not segs:
        raise ValueError("workday sourceUrl must include the site name, e.g. .../Careers_GM")
    site = segs[0]
    api = f"{parts.scheme}://{parts.netloc}/wday/cxs/{tenant}/{site}/jobs"
    offset, total = 0, None
    while True:
        d = http(api, {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": search})
        posts = d.get("jobPostings", [])
        if total is None:
            total = d.get("total", 0)
        for j in posts:
            yield row(j.get("title", ""), j.get("locationsText", ""), j.get("postedOn", ""),
                      f"{parts.scheme}://{parts.netloc}/{site}{j.get('externalPath', '')}")
        offset += len(posts)
        if not posts or offset >= total or offset >= cap:
            break


def http_text(url):
    """GET a web page as text. Retries temporary errors, including 429 (too many requests)."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            if exc.code < 500 and exc.code != 429 or attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise
        time.sleep(3 * (attempt + 1))


def justidjobs_jobs(page_html):
    """Every job object embedded in a justidjobs.com page (the site ships its data in the HTML)."""
    text = page_html.replace('\\"', '"')
    dec, jobs = json.JSONDecoder(), {}
    for m in re.finditer(r'\{"id":"[0-9a-f]{8}-[0-9a-f-]{27}","title"', text):
        try:
            obj, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(obj, dict):
            jobs[obj["id"]] = obj
    return list(jobs.values())


def justidjobs(url):
    """https://justidjobs.com/jobs?level=internship%2Centry : keeps the levels named in the link."""
    from urllib.parse import parse_qs
    levels = {x.strip() for v in parse_qs(urlsplit(url).query).get("level", []) for x in v.split(",") if x.strip()}
    base = f"{urlsplit(url).scheme}://{urlsplit(url).netloc}"
    for j in justidjobs_jobs(http_text(url)):
        if j.get("status", "live") != "live" or j.get("expired_at"):
            continue
        if levels and j.get("level") not in levels:
            continue
        own = f"{base}/jobs/{j['id']}"
        link, alias = j.get("apply_url") or own, ""
        if blocked(link):
            # A LinkedIn apply link can't be a candidate (config/criteria.md (a)): show the
            # board's own page for the job, and the routine finds the employer's posting.
            link, alias = own, link
        # The board tags each job with its own short skill names (not posting text).
        tags = [s for s in (j.get("skills") or []) if isinstance(s, str)]
        yield row(j.get("title", ""), j.get("location") or j.get("place") or "",
                  (j.get("date_posted") or j.get("created_at") or "")[:10], link, "; ".join(tags), alias)


def smartrecruiters_detail(source_url, job_url):
    """One extra call: the job's description and qualifications sections."""
    job_id = urlsplit(job_url).path.rstrip("/").rsplit("/", 1)[-1]
    d = http(f"{source_url.split('?')[0].rstrip('/')}/{job_id}")
    sections = ((d.get("jobAd") or {}).get("sections") or {})
    return " ".join(plain_text((sections.get(k) or {}).get("text")) for k in ("jobDescription", "qualifications"))


def bamboohr_detail(source_url, job_url):
    """One extra call: the job's description."""
    d = http(job_url.rstrip("/") + "/detail")
    return plain_text((((d.get("result") or {}).get("jobOpening")) or {}).get("description"))


# Job systems that send descriptions with the list (no extra call), and those
# that need one extra call per job. Workday is in neither: one call per job
# against a site that already rate-limits scripts is too many.
TEXT_IN_LIST = ("greenhouse", "lever", "ashby", "justidjobs")
DETAIL = {"smartrecruiters": smartrecruiters_detail, "bamboohr": bamboohr_detail}


METHODS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby, "bamboohr": bamboohr, "justidjobs": justidjobs,
           "smartrecruiters": smartrecruiters, "workday": workday}


def board_config(root=None):
    return json.loads(((root or ROOT) / "config" / "board.json").read_text(encoding="utf-8"))


def blocked_hosts(root=None):
    return [h.lower() for h in board_config(root).get("blockedUrlHosts", [])]


def blocked(url, hosts=None):
    """True when the URL's host is in config/board.json blockedUrlHosts (e.g. linkedin.com)."""
    hosts = blocked_hosts() if hosts is None else hosts
    try:
        host = (urlsplit(url.strip()).hostname or "").lower().removeprefix("www.")
    except (ValueError, AttributeError):
        return False
    return any(host == h or host.endswith("." + h) for h in hosts)


def keywords(root=None):
    cfg = board_config(root)
    return ([k.lower() for k in cfg.get("jobKeywords", [])],
            [k.lower() for k in cfg.get("jobExcludeWords", [])])


def matches(title, words):
    include, exclude = words
    t = " " + re.sub(r"[^a-z0-9]+", " ", title.lower()) + " "
    return any(f" {w} " in t for w in include) and not any(f" {w} " in t for w in exclude)


def known_keys(root=None):
    """Keys for every posting already in the repo (any status), to hide jobs already on the board."""
    keys = set()
    for p in ((root or ROOT) / "postings").rglob("*.json"):
        try:
            u = json.loads(p.read_text(encoding="utf-8")).get("url") or ""
        except (ValueError, UnicodeDecodeError, AttributeError):
            continue
        keys.update(job_keys(u))
    return keys


def job_keys(url):
    """A normalized URL, plus any requisition number in it (e.g. JR-202619287, R-102996).

    Requisition numbers match across a company's different career sites, so a job
    already on the board under one site is recognized on another. Short numbers
    (under 6 digits) are only matched together with the site's host, to avoid
    clashes between companies."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return set()
    host = (parts.hostname or "").lower().removeprefix("www.")
    path = parts.path.rstrip("/")
    keys = {host + path.lower()}
    for prefix, num in re.findall(r"(?<![a-z])(jr|req|r)[-_]?(\d{4,})(?!\d)", path.lower()):
        req = f"{prefix.upper()}-{num}"
        keys.add(f"req:{req}" if len(num) >= 6 else f"{host}:{req}")
    return keys


def run(method, url, show_all=False):
    """The one way to read a job list. Every source goes through here, so every source
    gets the same title filter (matches) and the same blocked-host rule (blockedUrlHosts).
    Jobs whose link is on a blocked host are dropped, even with show_all."""
    if method not in METHODS:
        raise ValueError(f"method {method!r} has no public job list; use WebFetch or search")
    words = keywords()
    if method == "workday" and not show_all:
        # Workday searches server-side; ask once per keyword group to keep calls few.
        seen, rows = set(), []
        # Each search is capped at 100 results; titles are filtered below.
        for q in ("design", "intern", "co-op"):
            for r in workday(url, q, cap=100):
                if r[3] not in seen:
                    seen.add(r[3])
                    rows.append(r)
        total = len(rows)
    else:
        rows = list(METHODS[method](url))
        total = len(rows)
    hosts = blocked_hosts()
    rows = [r for r in rows if not blocked(r[3], hosts)]
    shown = rows if show_all else [r for r in rows if matches(r[0], words)]
    return shown, total


FETCH_ERRORS = (urllib.error.URLError, urllib.error.HTTPError, ValueError, json.JSONDecodeError,
                TimeoutError, ConnectionError, OSError)


def new_jobs(method, url, known=None):
    """Design-titled jobs not already on the board. Returns (rows, total, hidden)."""
    shown, total = run(method, url)
    known = known_keys() if known is None else known
    kept = [r for r in shown if not (job_keys(r[3]) & known)]
    return kept, total, len(shown) - len(kept)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("entry", nargs="?", help="watchlist id")
    ap.add_argument("--method")
    ap.add_argument("--url")
    ap.add_argument("--all", action="store_true", help="print every job, not just design-related titles")
    ap.add_argument("--known", action="store_true", help="also print design jobs already on the board")
    a = ap.parse_args(argv)
    method, url = a.method, a.url
    if a.entry:
        hits = list((ROOT / "watchlist").rglob(f"{a.entry}.json"))
        if not hits:
            print(f"# ERROR no watchlist file for {a.entry}")
            return 1
        d = json.loads(hits[0].read_text(encoding="utf-8"))
        method, url = d.get("method"), d.get("sourceUrl")
    if not method or not url:
        print("# ERROR need a watchlist id, or --method and --url")
        return 1
    try:
        if a.all or a.known:
            shown, total = run(method, url, a.all)
            hidden = 0
        else:
            shown, total, hidden = new_jobs(method, url)
    except FETCH_ERRORS as exc:
        print(f"# ERROR {type(exc).__name__}: {exc}")
        return 1
    for title, where, posted, link in shown:
        print("\t".join(str(x).replace("\t", " ").replace("\n", " ") for x in (title, where, posted, link)))
    scope = "jobs found by design searches" if method == "workday" and not a.all else "jobs in the list"
    note = f", {hidden} already on the board hidden" if hidden else ""
    print(f"# {len(shown)} shown{note}, of {total} {scope} ({method} {url})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
