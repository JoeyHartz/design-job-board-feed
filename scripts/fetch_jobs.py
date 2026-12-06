#!/usr/bin/env python3
"""Read a watchlist entry's public job list and print the jobs, one per line.

Standard library only. Use this for watchlist entries whose method is a job
system with a public list (every format is listed below). It replaces fetching
those lists with WebFetch, which can't send the POST request Workday needs and
summarizes long lists.

  python3 scripts/fetch_jobs.py <watchlist id>            # design-related jobs not yet on the board
  python3 scripts/fetch_jobs.py <watchlist id> --known    # also show design jobs already on the board
  python3 scripts/fetch_jobs.py <watchlist id> --all      # every job, on the board or not
  python3 scripts/fetch_jobs.py --method workday --url <sourceUrl> [--all]

Output is tab-separated: title, location, posted date (if given), URL, and a fifth
column only when the job carries a flag: "old" (posted more than
thresholds.oldPostingDays ago) and/or "reopened:<posting id>" (a posting closed
more than thresholds.reopenAfterDays ago, listed again). Flags never hide a job.
The last line starts with "# " and gives the counts, or "# ERROR " and the
exact error. Exit code 0 on success, 1 on error.

Design-related means the title contains a word or phrase from config/board.json
"jobKeywords" (design, designer, CMF, UX, graphic, packaging, ...) and no word
from "jobExcludeWords" (engineer, engineering, brand representative). Level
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
  workable         https://apply.workable.com/<account>
  recruitee        https://<company>.recruitee.com
  breezy           https://<company>.breezy.hr
  rippling         https://ats.rippling.com/<board>/jobs
  personio         https://<company>.jobs.personio.de   (or .com; ?language=en keeps that language)
  teamtailor       https://<company>.teamtailor.com
  jazzhr           https://<company>.applytojob.com/apply
  applicantpro     https://<company>.applicantpro.com/jobs/
  icims            https://careers-<company>.icims.com/jobs/search?ss=1
  jobvite          https://jobs.jobvite.com/<company>
  successfactors   https://jobs.<company>.com   (the employer's SuccessFactors career site)
  phenom           https://careers.<company>.com/us/en   (keep the country/language part)
  oraclecloud      https://<pod>.fa.<region>.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1
  eightfold        https://<company>.eightfold.ai/careers?domain=<company>.com

The job systems from workable on were ported from career-ops (MIT; see NOTICE.md).
They read only public lists, check each host's robots.txt first (a list it
disallows is an error, never read), and treat a list that stops before its end
(a page failed, or fewer jobs than the list reports) as an error. Workday and
eightfold are searched for "design", "intern" and "co-op" unless --all is given;
every other list is read whole.

Jobs whose link is on a host in config/board.json "blockedUrlHosts" (LinkedIn) are
never shown, for any method.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import html
from http.cookiejar import CookieJar
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (compatible; job-board-feed/1.0)"
TIMEOUT = 30
# Optional pacing for long sweeps (scripts/registry_sweep.py): a callable taking the URL
# about to be requested and returning a context manager held for the request. None (the
# default, and always for the nightly run) means no pacing beyond the retries below.
PACER = None


def paced(url):
    return PACER(url) if PACER is not None else contextlib.nullcontext()


def http(url, data=None):
    if data is not None and is_workday_api(url):
        return workday_http(url, data)
    headers = {"User-Agent": UA, "Accept": "application/json"}
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST" if body else "GET")
    for attempt in range(3):
        try:
            with paced(url), urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                # Some hosts answer Python's urllib with 429 while curl gets through
                # from the same machine. Try curl before waiting and retrying.
                # (Workday has its own path: workday_http().)
                result = curl_json(url, headers, body)
                if result is not None:
                    return result
            if exc.code < 500 and exc.code != 429 or attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise
        time.sleep(3 * (attempt + 1))   # temporary error: wait and retry


# Workday's careers sites sit behind a bot screen that mostly refuses API requests made
# without a browser session: on Dec 5, 2026 the nightly run read 1 of 62 Workday lists, and
# rapid requests from one address were refused about three times in four, from urllib and
# curl alike. A session opened on the careers page (its cookies kept for every request to
# that site) and short waits after a refusal read 6 of 7 boards that had failed every night.
WORKDAY_TRIES = 6                 # a refused request is tried this many times in all
WORKDAY_SESSIONS = {}             # careers-site URL -> cookie-keeping opener, for this process
_WORKDAY_LOCK = threading.Lock()

# Some nights the bot screen refuses nearly every Workday request whatever we do (Dec 5, 2026,
# 6:41 PM run: 65 of 73 lists refused, and their retries and second pass took an hour). After
# WORKDAY_GIVE_UP requests in a row have used up all their tries, the rest of this run's
# Workday reads fail at once with WorkdayBlocked, not one by one through every retry.
# A request that gets through resets the count; so does workday_reset(), before a second pass.
WORKDAY_GIVE_UP = 4
_workday_refused = 0

# And a time limit, for nights when refusals and successes alternate (Dec 5, 2026, 9:10 PM run:
# 44 of 73 lists refused with a success every few lists, so the count above never reached 4
# and Workday took an hour). collect_candidates sets a deadline WORKDAY_BUDGET seconds after
# it starts, for both passes together; after it, Workday reads fail at once with WorkdayBlocked.
WORKDAY_BUDGET = 20 * 60
_workday_deadline = None


class WorkdayBlocked(ValueError):
    """Workday's bot screen has refused this run's last WORKDAY_GIVE_UP requests in a row."""


def workday_reset():
    global _workday_refused
    with _WORKDAY_LOCK:
        _workday_refused = 0


def workday_deadline(at):
    """Set (a time.monotonic() value) or clear (None) the time after which Workday reads stop."""
    global _workday_deadline
    with _WORKDAY_LOCK:
        _workday_deadline = at


def workday_out_of_time():
    with _WORKDAY_LOCK:
        return _workday_deadline is not None and time.monotonic() >= _workday_deadline


def _workday_note(refused):
    global _workday_refused
    with _WORKDAY_LOCK:
        _workday_refused = _workday_refused + 1 if refused else 0


def workday_blocked():
    with _WORKDAY_LOCK:
        return _workday_refused >= WORKDAY_GIVE_UP


def is_workday_api(url):
    parts = urlsplit(url or "")
    return (parts.hostname or "").lower().endswith(".myworkdayjobs.com") and parts.path.startswith("/wday/cxs/")


def workday_site(api_url):
    """https://acme.wd1.myworkdayjobs.com/Careers from .../wday/cxs/acme/Careers/jobs."""
    parts = urlsplit(api_url)
    segs = [x for x in parts.path.split("/") if x]
    return f"{parts.scheme}://{parts.netloc}/{segs[3]}" if len(segs) > 3 else f"{parts.scheme}://{parts.netloc}"


def workday_session(site):
    """The cookie session for one careers site, opened on its careers page the first time.
    A careers page that can't be read (or that robots.txt disallows) still leaves a session:
    the read goes on, and the retries in workday_http() decide."""
    with _WORKDAY_LOCK:
        opener = WORKDAY_SESSIONS.get(site)
        if opener is None:
            opener = WORKDAY_SESSIONS[site] = urllib.request.build_opener(
                urllib.request.HTTPCookieProcessor(CookieJar()))
            fresh = True
        else:
            fresh = False
    if fresh:
        try:
            allowed = robots_allowed(site)
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, ValueError):
            allowed = False
        if allowed:
            req = urllib.request.Request(site, headers={"User-Agent": UA, "Accept": "text/html"})
            for attempt in range(4):
                try:
                    with paced(site), opener.open(req, timeout=TIMEOUT) as resp:
                        resp.read()
                    break
                except urllib.error.HTTPError as exc:
                    if exc.code != 429:
                        break
                except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
                    break
                time.sleep(2 * (attempt + 1))
    return opener


def workday_http(url, data):
    """POST to a Workday job-search API in the careers site's cookie session, with the
    headers its own page sends. A refusal (429) or a server error is retried after 2, 4,
    6... seconds, WORKDAY_TRIES times in all; any other error is raised at once. Once
    Workday has refused WORKDAY_GIVE_UP requests in a row this run, raises WorkdayBlocked
    without sending anything."""
    if workday_blocked():
        raise WorkdayBlocked(f"skipped: Workday refused the last {WORKDAY_GIVE_UP} requests in a row "
                             "this run (its bot screen), so the rest of its lists wait for the next run")
    if workday_out_of_time():
        raise WorkdayBlocked(f"skipped: Workday time limit ({WORKDAY_BUDGET // 60} minutes) reached this run, "
                             "so the rest of its lists wait for the next run")
    site = workday_site(url)
    opener = workday_session(site)
    host = urlsplit(url).netloc
    req = urllib.request.Request(url, data=json.dumps(data).encode("utf-8"), method="POST", headers={
        "User-Agent": UA, "Accept": "application/json", "Content-Type": "application/json",
        "Origin": f"{urlsplit(url).scheme}://{host}", "Referer": site})
    for attempt in range(WORKDAY_TRIES):
        last = attempt == WORKDAY_TRIES - 1
        try:
            with paced(url), opener.open(req, timeout=TIMEOUT) as resp:
                body = resp.read()
            _workday_note(refused=False)
            return json.loads(body.decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            if (exc.code != 429 and exc.code < 500) or last:
                if exc.code == 429:
                    _workday_note(refused=True)
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if last:
                raise
        time.sleep(2 * (attempt + 1))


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
        with paced(url):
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
    return http_page(url)[0]


def http_page(url):
    """GET a web page: (text, the URL it ended on after any redirects). Retries as http_text."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
    for attempt in range(3):
        try:
            with paced(url), urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                final = resp.geturl() if hasattr(resp, "geturl") else url
                return resp.read().decode("utf-8", errors="replace"), final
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


# --------------------------------------------------------------------------------------
# Job systems added for the discovery upgrade (docs/briefs/discovery-upgrade.md, WP1).
# Each is ported from the matching career-ops provider (providers/<ats>.mjs, MIT, commit
# dab4bd1; see NOTICE.md). They read only public, no-login job lists, check each host's
# robots.txt first, and treat a list that stops before its end as a failed read.
# --------------------------------------------------------------------------------------

ROBOTS_AGENT = "job-board-feed"
ROBOTS = {}                     # "scheme://host" -> [(allow, pattern)], read once per run
PAGE_LIMIT = 50                 # most pages read from one list before it counts as partial
FULL_CAP = 2000                 # most jobs read from one list with --all


class PartialRead(ValueError):
    """The list stopped before its end (a page failed, or fewer jobs came back than the
    list says it has). A partial list is a failed read, so the routine checks the entry."""


class RobotsDisallowed(ValueError):
    """The host's robots.txt doesn't allow this page to be read by a script."""


def robots_rules(txt, agent=ROBOTS_AGENT):
    """The Allow/Disallow rules that apply to `agent` in a robots.txt (RFC 9309): the
    groups naming the agent, else the "*" groups."""
    groups, current, in_rules = [], None, False
    for raw in (txt or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (x.strip() for x in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if current is None or in_rules:
                current = ([], [])
                groups.append(current)
                in_rules = False
            current[0].append(value.lower())
        elif key in ("allow", "disallow") and current is not None:
            in_rules = True
            if value:
                current[1].append((key == "allow", value))
    mine = [r for agents, rules in groups if any(a != "*" and a in agent.lower() for a in agents) for r in rules]
    if mine:
        return mine
    return [r for agents, rules in groups if "*" in agents for r in rules]


def robots_match(pattern, path):
    """True when a robots.txt path pattern (with * and $) matches the path."""
    regex = "".join(".*" if c == "*" else re.escape(c) for c in pattern.rstrip("$"))
    return re.match(regex + ("$" if pattern.endswith("$") else ""), path) is not None


def robots_allowed(url):
    """True when the host's robots.txt lets a script read this URL. The longest matching
    rule wins, and Allow wins a tie (RFC 9309).

    A missing robots.txt (any 4xx) allows everything. A server error or a network
    error on robots.txt is raised, so the entry counts as a failed read that day."""
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    rules = ROBOTS.get(origin)
    if rules is None:
        try:
            txt = http_text(origin + "/robots.txt")
        except urllib.error.HTTPError as exc:
            if not 400 <= exc.code < 500:
                raise
            txt = ""
        rules = ROBOTS[origin] = robots_rules(txt)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    best = None
    for allow, pattern in rules:
        if robots_match(pattern, path):
            key = (len(pattern), allow)
            if best is None or key > best[0]:
                best = (key, allow)
    return True if best is None else best[1]


def polite(url):
    if not robots_allowed(url):
        raise RobotsDisallowed(f"robots.txt on {urlsplit(url).netloc} disallows {url}")


def get_json(url, data=None):
    """http(), after the host's robots.txt says yes."""
    polite(url)
    return http(url, data)


def get_text(url):
    """http_text(), after the host's robots.txt says yes."""
    polite(url)
    return http_text(url)


def get_page(url):
    """http_page(), after the host's robots.txt says yes. Raises if a redirect left the host:
    a closed board often redirects to the job system's own home page."""
    polite(url)
    text, final = http_page(url)
    if (urlsplit(final).hostname or "").lower() != (urlsplit(url).hostname or "").lower():
        raise ValueError(f"{url} redirected to {final}: the board may have closed")
    return text, final


def host_of(url, pattern, method):
    """The URL's host, checked against the job system's own host pattern."""
    parts = urlsplit((url or "").strip())
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not re.fullmatch(pattern, host):
        raise ValueError(f"{method} sourceUrl must be https on {pattern.replace(chr(92), '')}: {url!r}")
    return host


def path_segments(url):
    return [x for x in urlsplit(url).path.split("/") if x]


def joined(*parts, sep=", "):
    out = []
    for x in parts:
        x = (x or "").strip() if isinstance(x, str) else ""
        if x and x not in out:
            out.append(x)
    return sep.join(out)


def complete(method, got, total, url):
    """Raise PartialRead when fewer jobs were read than the list says it has."""
    if isinstance(total, int) and got < total:
        raise PartialRead(f"{method}: read {got} of {total} jobs from {url}")


def iso_date(value):
    """YYYY-MM-DD from an ISO date, an RFC 822 date (RSS) or epoch seconds/milliseconds."""
    if isinstance(value, (int, float)) and value > 0:
        seconds = value / 1000 if value > 1e11 else value
        return time.strftime("%Y-%m-%d", time.gmtime(seconds))
    if not isinstance(value, str) or not value.strip():
        return ""
    value = value.strip()
    if re.match(r"\d{4}-\d{2}-\d{2}", value):
        return value[:10]
    from email.utils import parsedate_to_datetime
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError, IndexError):
        return ""


def workable(url):
    """https://apply.workable.com/<account> : the public widget API, every job in one call.

    The widget repeats a job once per location; those repeats are folded into one row."""
    host_of(url, r"apply\.workable\.com", "workable")
    segs = path_segments(url)
    if segs[:1] == ["api"]:
        m = re.search(r"/accounts/([^/?#]+)", urlsplit(url).path)
        slug = m.group(1) if m else ""
    else:
        slug = segs[0] if segs else ""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", slug or "") or slug == "j":
        raise ValueError(f"workable sourceUrl must name the account, e.g. https://apply.workable.com/acme: {url!r}")
    d = get_json(f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true")
    jobs = d.get("jobs") if isinstance(d, dict) else None
    if not isinstance(jobs, list):
        raise ValueError(f"workable: no job list for account {slug!r}")
    folded = {}
    for j in jobs:
        if not isinstance(j, dict):
            continue
        link = j.get("shortlink") or j.get("url") or ""
        if not link:
            continue
        where = joined(j.get("city") or j.get("state"), j.get("country")) or ("Remote" if j.get("telecommuting") else "")
        if link in folded:
            folded[link][1].append(where)
            continue
        folded[link] = (j, [where])
    for link, (j, places) in folded.items():
        yield row(j.get("title", ""), joined(*places, sep=" · "), iso_date(j.get("published_on") or j.get("created_at")),
                  link, plain_text(j.get("description")))


def recruitee(url):
    """https://<company>.recruitee.com : the public offers API, every job in one call."""
    host = host_of(url, r"[a-z0-9][a-z0-9-]*\.recruitee\.com", "recruitee")
    d = get_json(f"https://{host}/api/offers/")
    offers = d.get("offers") if isinstance(d, dict) else None
    if not isinstance(offers, list):
        raise ValueError(f"recruitee: no offers list from {host}")
    for j in offers:
        if not isinstance(j, dict) or (j.get("status") or "published") != "published":
            continue
        where = j.get("location") or joined(j.get("city"), j.get("country"))
        if j.get("remote") and "remote" not in where.lower():
            where = joined(where, "Remote", sep=" · ")
        yield row(j.get("title", ""), where, iso_date(j.get("published_at") or j.get("created_at")),
                  j.get("careers_url") or j.get("url") or "",
                  plain_text(" ".join(x for x in (j.get("description"), j.get("requirements")) if isinstance(x, str))))


def breezy(url):
    """https://<company>.breezy.hr : the public board feed (<company>.breezy.hr/json), one call."""
    host = host_of(url, r"[a-z0-9][a-z0-9-]*\.breezy\.hr", "breezy")
    jobs = get_json(f"https://{host}/json")
    if not isinstance(jobs, list):
        raise ValueError(f"breezy: no job list from {host}")
    for j in jobs:
        if not isinstance(j, dict):
            continue
        loc = j.get("location") or {}
        where = loc.get("name", "") if isinstance(loc, dict) else ""
        if isinstance(loc, dict) and loc.get("is_remote") and "remote" not in where.lower():
            where = joined(where, "Remote", sep=" · ")
        yield row(j.get("name", ""), where, iso_date(j.get("published_date")), j.get("url", ""))


def jsonld_postings(page_html):
    """Every schema.org JobPosting object in a page's JSON-LD blocks."""
    out = []
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page_html or "", re.S | re.I):
        try:
            data = json.loads(html.unescape(m.group(1)) if "&quot;" in m.group(1) else m.group(1))
        except ValueError:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                if x.get("@type") == "JobPosting" or (isinstance(x.get("@type"), list) and "JobPosting" in x["@type"]):
                    out.append(x)
                stack.extend(x.get("@graph") or [])
            elif isinstance(x, list):
                stack.extend(x)
    return out


def jsonld_detail(source_url, job_url):
    """One extra call: the job page's own JSON-LD description (breezy, jazzhr, applicantpro, icims, ...)."""
    for posting in jsonld_postings(get_text(job_url)):
        text = plain_text(posting.get("description"))
        if text:
            return text
    return ""


def rippling(url):
    """https://ats.rippling.com/<board>/jobs : the public v2 board API, paged, 1,000 jobs a page.

    A job open in several places comes back once per place; those repeats are folded."""
    host_of(url, r"ats\.rippling\.com", "rippling")
    segs = path_segments(url)
    if segs[:3] == ["api", "v2", "board"]:
        segs = segs[3:]
    while segs and (re.fullmatch(r"[a-z]{2}(-[A-Za-z]{2})?", segs[0]) or segs[0] == "embed"):
        segs = segs[1:]                      # a locale or /embed/ in front of the board name
    slug = segs[0] if segs else ""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", slug):
        raise ValueError(f"rippling sourceUrl must name the board, e.g. https://ats.rippling.com/acme/jobs: {url!r}")
    folded, total, raw, page = {}, None, 0, 0
    while True:
        api = f"https://ats.rippling.com/api/v2/board/{slug}/jobs?page={page}&pageSize=1000"
        try:
            d = get_json(api)
        except FETCH_ERRORS as exc:
            if page == 0:
                raise
            raise PartialRead(f"rippling: page {page + 1} failed after {raw} jobs: {exc}") from exc
        items = d.get("items") if isinstance(d, dict) else None
        if not isinstance(items, list):
            raise ValueError(f"rippling: no items list from board {slug!r}")
        if total is None:
            total = d.get("totalItems")
        raw += len(items)
        for j in items:
            if not isinstance(j, dict) or not j.get("url"):
                continue
            places = [x.get("name", "") for x in (j.get("locations") or []) if isinstance(x, dict)]
            if j["url"] in folded:
                folded[j["url"]][1].extend(places)
            else:
                folded[j["url"]] = (j, places)
        page += 1
        pages = d.get("totalPages") if isinstance(d.get("totalPages"), int) else 1
        if not items or page >= pages:
            break
        if page >= PAGE_LIMIT:
            raise PartialRead(f"rippling: stopped at {PAGE_LIMIT} pages ({raw} of {total} jobs)")
    complete("rippling", raw, total, url)
    for link, (j, places) in folded.items():
        yield row(j.get("name", ""), joined(*places, sep=" · "), "", link)


def xml_root(text, what):
    """Parse an XML feed. A cut-off or non-XML page is a failed read (ValueError)."""
    import xml.etree.ElementTree as ET
    try:
        return ET.fromstring((text or "").strip().encode("utf-8"))
    except ET.ParseError as exc:
        raise ValueError(f"{what} is not a complete XML feed: {exc}") from exc


def xml_text(el, path, ns=None):
    found = el.find(path, ns or {})
    return (found.text or "").strip() if found is not None and found.text else ""


def personio(url):
    """https://<company>.jobs.personio.de (or .com) : the public XML feed (/xml), one call."""
    host = host_of(url, r"[a-z0-9][a-z0-9-]*\.jobs\.personio\.(de|com)", "personio")
    from urllib.parse import parse_qs
    lang = (parse_qs(urlsplit(url).query).get("language") or [""])[0]
    query = f"?language={lang}" if re.fullmatch(r"[a-z]{2}", lang) else ""
    root = xml_root(get_text(f"https://{host}/xml{query}"), f"personio {host}/xml")
    if root.tag != "workzag-jobs":
        raise ValueError(f"personio: {host}/xml is not a Personio job feed (<{root.tag}>)")
    for pos in root.findall("position"):
        pid = xml_text(pos, "id")
        if not pid.isdigit():
            continue
        offices = [xml_text(pos, "office")] + [(o.text or "").strip() for o in pos.findall("additionalOffices/office")]
        text = " ".join(plain_text(xml_text(d, "name") + ": " + xml_text(d, "value"))
                        for d in pos.findall("jobDescriptions/jobDescription"))
        yield row(xml_text(pos, "name"), joined(*offices, sep=" · "), iso_date(xml_text(pos, "createdAt")),
                  f"https://{host}/job/{pid}{query}", text)


TEAMTAILOR_NS = {"tt": "https://teamtailor.com/locations"}


def teamtailor(url):
    """https://<company>.teamtailor.com : the public RSS feed (/jobs.rss), 100 jobs a page, paged by ?offset=.

    A page that isn't a whole feed is a failed read; a later page failing, or a page that
    only repeats jobs already read (the feed ignored ?offset=), is a partial read."""
    host = host_of(url, r"[a-z0-9][a-z0-9-]*\.teamtailor\.com", "teamtailor")
    seen, rows, page = set(), [], 0
    while True:
        feed = f"https://{host}/jobs.rss" + (f"?offset={page * 100}" if page else "")
        try:
            channel = xml_root(get_text(feed), f"teamtailor {feed}").find("channel")
            if channel is None:
                raise ValueError(f"teamtailor: {feed} has no <channel>")
        except FETCH_ERRORS as exc:
            if page == 0:
                raise
            raise PartialRead(f"teamtailor: page {page + 1} failed after {len(rows)} jobs: {exc}") from exc
        items = channel.findall("item")
        added = 0
        for it in items:
            link = xml_text(it, "link") or xml_text(it, "guid")
            if not link or link in seen:
                continue
            seen.add(link)
            added += 1
            places = [joined(xml_text(loc, "tt:city", TEAMTAILOR_NS), xml_text(loc, "tt:country", TEAMTAILOR_NS))
                      for loc in it.findall("tt:locations/tt:location", TEAMTAILOR_NS)]
            if xml_text(it, "remoteStatus").lower() in ("fully", "temporary") and not any("remote" in x.lower() for x in places):
                places.append("Remote")
            rows.append(row(xml_text(it, "title"), joined(*places, sep=" · "), iso_date(xml_text(it, "pubDate")),
                            link, plain_text(xml_text(it, "description"))))
        page += 1
        if len(items) < 100:
            break
        if not added:
            raise PartialRead(f"teamtailor: {host} ignored ?offset= (page {page} repeated earlier jobs)")
        if page >= PAGE_LIMIT:
            raise PartialRead(f"teamtailor: stopped at {PAGE_LIMIT} pages ({len(rows)} jobs)")
    yield from rows


def jazzhr(url):
    """https://<company>.applytojob.com/apply : the public job page, every job on one page."""
    host = host_of(url, r"[a-z0-9][a-z0-9-]*\.applytojob\.com", "jazzhr")
    page, _ = get_page(f"https://{host}/apply")
    seen = {}
    link_re = r'<a\b[^>]*href=["\']([^"\']*/apply/[^"\'/?#][^"\']*)["\'][^>]*>(.*?)</a>'
    for m in re.finditer(r'<li\b[^>]*class=["\'][^"\']*list-group-item[^"\']*["\'][^>]*>(.*?)</li>', page, re.S | re.I):
        a = re.search(link_re, m.group(1), re.S | re.I)
        if not a:
            continue
        link = jazzhr_link(a.group(1), host)
        where = re.search(r'fa-map-marker[^<]*</i>\s*([^<]+)', m.group(1), re.I)
        if link and link not in seen:
            seen[link] = (plain_text(a.group(2)), plain_text(where.group(1)) if where else "")
    for a in re.finditer(link_re, page, re.S | re.I):
        link = jazzhr_link(a.group(1), host)       # cards whose wrapper markup changed still count
        if link and link not in seen and plain_text(a.group(2)):
            seen[link] = (plain_text(a.group(2)), "")
    if not seen and re.search(r'href=["\'][^"\']*/apply/[^"\'/?#]', page):
        raise ValueError(f"jazzhr: {host} lists jobs but none could be read (page markup changed?)")
    for link, (title, where) in seen.items():
        if title:
            yield row(title, where, "", link)


def jazzhr_link(href, host):
    from urllib.parse import urljoin
    u = urlsplit(urljoin(f"https://{host}/apply", html.unescape(href)))
    if (u.hostname or "").lower() != host or not re.match(r"/apply/[^/]", u.path):
        return ""
    return f"https://{host}{u.path}"


def applicantpro(url):
    """https://<company>.applicantpro.com/jobs/ : the JSON list the jobs page loads, every job in one call.

    Two calls: the jobs page, for the site's numeric id, then the list itself."""
    host = host_of(url, r"[a-z0-9][a-z0-9-]*\.applicantpro\.com", "applicantpro")
    if host.split(".")[0] in ("www", "feeds", "admin", "api"):
        raise ValueError(f"applicantpro sourceUrl must be the employer's own site, e.g. https://acme.applicantpro.com/jobs/: {url!r}")
    page, _ = get_page(f"https://{host}/jobs/")
    m = re.search(r'(?<![A-Za-z0-9_])domainId["\']?\s*[:=]\s*["\']?(\d+)', page)
    if not m:
        raise ValueError(f"applicantpro: no site id on https://{host}/jobs/")
    d = get_json(f"https://{host}/core/jobs/{m.group(1)}?getParams=%7B%7D")
    data = d.get("data") if isinstance(d, dict) else None
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        raise ValueError(f"applicantpro: no job list from {host}")
    count = data.get("jobCount")
    complete("applicantpro", len(jobs), int(count) if str(count).isdigit() else None, url)
    for j in jobs:
        if not isinstance(j, dict) or not str(j.get("id", "")).isdigit():
            continue
        posted = ""
        try:
            posted = dt_parse(j.get("startDateRef"), "%b %d, %Y")
        except ValueError:
            pass
        yield row(" ".join(str(j.get("title") or "").split()),
                  j.get("jobLocation") or joined(j.get("city"), j.get("abbreviation") or j.get("stateName")),
                  posted, f"https://{host}/jobs/{j['id']}")


def dt_parse(value, fmt):
    import datetime as _dt
    return _dt.datetime.strptime(str(value or "").strip(), fmt).date().isoformat()


ICIMS_PAGES = 30                # about 20 jobs a page: 600 jobs


def icims(url):
    """https://careers-<company>.icims.com : the public job search pages, about 20 jobs a page.

    Reading stops at an empty page, or when a page repeats the last one (some sites
    answer a page past the end with the last real page). Running out of pages first is
    a partial read."""
    host = host_of(url, r"[a-z0-9][a-z0-9-]*\.icims\.com", "icims")
    rows, prev_first = [], None
    for page in range(ICIMS_PAGES):
        try:
            text, _ = get_page(f"https://{host}/jobs/search?ss=1&pr={page}&in_iframe=1")
        except FETCH_ERRORS as exc:
            if page == 0:
                raise
            raise PartialRead(f"icims: page {page + 1} failed after {len(rows)} jobs: {exc}") from exc
        found = icims_cards(text, host)
        if not found or found[0][3] == prev_first:
            break
        prev_first = found[0][3]
        rows.extend(found)
    else:
        raise PartialRead(f"icims: stopped at {ICIMS_PAGES} pages ({len(rows)} jobs) on {host}")
    seen = set()
    for r in rows:
        if r[3] not in seen:
            seen.add(r[3])
            yield r


def icims_cards(page, host):
    out = []
    for card in page.split("iCIMS_JobCardItem")[1:]:
        href = re.search(r'href="([^"]*/jobs/\d+/[^"/]+/job[^"]*)"', card)
        title = re.search(r'<h3\b[^>]*>\s*(.*?)</h3>', card, re.S)
        if not href or not title or not plain_text(title.group(1)):
            continue
        from urllib.parse import urljoin
        u = urlsplit(urljoin(f"https://{host}/", html.unescape(href.group(1))))
        if (u.hostname or "").lower() != host:
            continue
        where = re.search(r'<span\b[^>]*class=["\'][^"\']*(?<![\w-])field-label(?![\w-])[^"\']*["\'][^>]*>\s*(?:Job\s+)?Locations?\b'
                          r'[^<]*</span>\s*<span\b[^>]*>\s*(.*?)</span>', card, re.S)
        out.append(row(plain_text(title.group(1)), plain_text(where.group(1)) if where else "", "",
                       f"https://{host}{u.path}"))
    return out


def icims_detail(source_url, job_url):
    """One extra call: the job page's JSON-LD description."""
    return jsonld_detail(source_url, job_url + ("&" if "?" in job_url else "?") + "in_iframe=1")


def jobvite(url):
    """https://jobs.jobvite.com/<company> : the public XML job feed, every job in one call.

    The feed is keyed by the company's id (companyEId), read from the board page, or given
    directly as https://app.jobvite.com/CompanyJobs/Xml.aspx?c=<id>."""
    from urllib.parse import parse_qs
    host = host_of(url, r"(jobs|app)\.jobvite\.com", "jobvite")
    slug = ""
    if host == "app.jobvite.com":
        eid = (parse_qs(urlsplit(url).query).get("c") or [""])[0]
    else:
        segs = path_segments(url)
        slug = segs[0] if segs else ""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", slug):
            raise ValueError(f"jobvite sourceUrl must name the company, e.g. https://jobs.jobvite.com/acme: {url!r}")
        board, _ = get_page(f"https://jobs.jobvite.com/{slug}")
        m = re.search(r'companyEId\s*[:=]\s*[\'"]([A-Za-z0-9_-]{4,40})[\'"]', board)
        eid = m.group(1) if m else ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,40}", eid or ""):
        raise ValueError(f"jobvite: no company id (companyEId) for {url!r}")
    feed = f"https://app.jobvite.com/CompanyJobs/Xml.aspx?c={eid}"
    polite(feed)
    text, final = http_page(feed)
    if urlsplit(final).path.lower().endswith("/nojobs.htm"):
        return                                   # Jobvite's own "no open jobs" page
    root = xml_root(text, f"jobvite feed {eid}")
    if root.tag != "result":
        raise ValueError(f"jobvite: {feed} is not a Jobvite job feed (<{root.tag}>)")
    for j in root.findall("job"):
        jid = xml_text(j, "id")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", jid):
            continue
        link = f"https://jobs.jobvite.com/{slug}/job/{jid}" if slug else \
            xml_text(j, "detail-url").replace("http://", "https://", 1)
        posted = ""
        try:
            posted = dt_parse(xml_text(j, "date"), "%m/%d/%Y")
        except ValueError:
            pass
        yield row(xml_text(j, "title"), xml_text(j, "location"), posted, link, plain_text(xml_text(j, "description")))


def public_host(url, method):
    """For job systems on the employer's own domain (successfactors, phenom): any public
    https host name, never an address or a non-standard port."""
    parts = urlsplit((url or "").strip())
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.port or parts.username or not host or "." not in host \
            or re.fullmatch(r"[\d.]+|\[.*\]|.*\.(local|internal|localhost)", host) or not re.fullmatch(r"[a-z0-9.-]+", host):
        raise ValueError(f"{method} sourceUrl must be the employer's public https careers site: {url!r}")
    return host


SF_PAGES = 80                   # tiles come 25 (sometimes 100) a page: about 2,000 jobs


def successfactors(url):
    """https://jobs.<company>.com : a SuccessFactors (Recruiting Marketing) career site's job tiles,
    {site}/tile-search-results/?startrow=N, paged by row.

    Newer "Career Site Builder" sites load jobs from /services/recruiting/, which their
    robots.txt disallows, so those sites can't be read here and fail with that reason."""
    host = public_host(url, "successfactors")
    path = re.sub(r"/go/[^/]+/\d+(?:/\d+)?/?$", "", urlsplit(url).path, flags=re.I)
    path = re.sub(r"/(?:search|tile-search-results|services/recruiting/v1/jobs)/?$", "", path, flags=re.I).rstrip("/")
    base = f"https://{host}{path}"
    seen, rows, start = set(), [], 0
    for page in range(SF_PAGES):
        try:
            text = get_text(f"{base}/tile-search-results/?startrow={start}")
        except FETCH_ERRORS as exc:
            if page == 0:
                raise
            raise PartialRead(f"successfactors: page {page + 1} failed after {len(rows)} jobs: {exc}") from exc
        tiles = re.findall(r'<li class="job-tile job-id-(\d+)\b.*?</li>', text, re.S)
        blocks = re.findall(r'(<li class="job-tile job-id-\d+\b.*?</li>)', text, re.S)
        if not tiles:
            if page == 0 and len(text.strip()) < 200:
                csb = f"https://{host}/services/recruiting/v1/jobs"
                why = "which robots.txt disallows" if not robots_allowed(csb) else "which this script doesn't read yet"
                raise ValueError(f"successfactors: {host} is a Career Site Builder site; its jobs load from {csb}, {why}")
            break
        fresh = 0
        for jid, block in zip(tiles, blocks):
            if jid in seen:
                continue
            m = re.search(r'data-url="([^"]+)"', block)
            title = re.search(r'class="jobTitle-link[^"]*"[^>]*>(.*?)</a>', block, re.S)
            if not m or not title or not plain_text(title.group(1)):
                continue
            seen.add(jid)
            fresh += 1
            link = html.unescape(m.group(1))
            link = link if link.startswith("http") else f"https://{host}" + ("" if link.startswith("/") else "/") + link
            city = re.search(r'id="[^"]*-section-city-value">(.*?)</div>', block, re.S)
            name = plain_text(title.group(1))
            rows.append(row(name, plain_text(city.group(1)) if city else city_from_slug(link, name), "", link))
        if not fresh:
            break                                # the site ignored startrow, or the list ended
        start += len(tiles)
    else:
        raise PartialRead(f"successfactors: stopped at {SF_PAGES} pages ({len(rows)} jobs) on {host}")
    yield from rows


def city_from_slug(link, title):
    """The city a SuccessFactors job link puts before the title: /job/Oxford-Project-Manager/123/ -> Oxford."""
    from urllib.parse import unquote
    m = re.search(r"/job/([^/]+)/", unquote(link))
    words = re.findall(r"\w+", title.lower())[:2]
    if not m or not words:
        return ""
    slug = m.group(1).lower()
    hit = re.search(r"[^\w]+".join(re.escape(w) for w in words), slug)
    if not hit or hit.start() == 0:
        return ""
    return " ".join(w.capitalize() for w in re.findall(r"\w+", slug[:hit.start()]))


def successfactors_detail(source_url, job_url):
    """One extra call: the job page's description block (these pages carry no JSON-LD)."""
    page = get_text(job_url)
    m = re.search(r'class="jobdescription"[^>]*>(.*?)</div>', page, re.S)
    return plain_text(m.group(1)) if m else ""


PHENOM_BODY = {"lang": "en_global", "deviceType": "desktop", "country": "global", "pageName": "search-results",
               "ddoKey": "refineSearch", "sortBy": "", "subsearch": "", "jobs": True, "counts": True,
               "all_fields": ["category", "country", "city"], "clearAll": False, "jdsource": "facets",
               "isSliderEnable": False, "pageId": "page10", "siteType": "external", "keywords": "", "global": True,
               "selected_fields": {}, "locationData": {}}


PHENOM_PAGE = 500               # the widget serves at most 500 jobs a page


def phenom(url):
    """https://careers.<company>.com/us/en : a Phenom career site's public search widget
    (POST {site}/widgets), up to 500 jobs a page.

    The widget's order isn't stable between pages, so a board over one page is read
    twice, and any job seen in either pass counts; fewer jobs than the reported total
    after that is a partial read. Job links are {site}/<country>/<lang>/job/<id>/<title>;
    the country/lang pair comes from the sourceUrl (default global/en), since a wrong one
    sends the link to the home page."""
    host = public_host(url, "phenom")
    segs = path_segments(url)
    prefix = "/".join(segs[:2]) if len(segs) >= 2 and re.fullmatch(r"[a-z]{2,6}", segs[0]) \
        and re.fullmatch(r"[a-z]{2}(?:[_-][a-z]{2})?", segs[1]) else "global/en"
    found, total, calls = {}, None, 0
    for sweep in range(2):
        offset = 0
        while True:
            try:
                d = get_json(f"https://{host}/widgets", dict(PHENOM_BODY, size=PHENOM_PAGE, **{"from": offset}))
            except FETCH_ERRORS as exc:
                if not calls:
                    raise
                raise PartialRead(f"phenom: a page failed after {len(found)} jobs: {exc}") from exc
            calls += 1
            rs = d.get("refineSearch") if isinstance(d, dict) else None
            jobs = ((rs or {}).get("data") or {}).get("jobs") if isinstance(rs, dict) else None
            if not isinstance(jobs, list):
                raise ValueError(f"phenom: no job list from https://{host}/widgets")
            if total is None and isinstance(rs.get("totalHits"), int):
                total = rs["totalHits"]
            for j in jobs:
                jid = str(j.get("jobId") or "") if isinstance(j, dict) else ""
                title = plain_text(j.get("title")) if jid else ""
                if title and jid not in found and re.fullmatch(r"[A-Za-z0-9_.-]+", jid):
                    found[jid] = (title, j)
            offset += len(jobs)
            if not jobs or (total is not None and offset >= total):
                break
            if calls >= PAGE_LIMIT:
                raise PartialRead(f"phenom: stopped at {PAGE_LIMIT} pages ({len(found)} of {total} jobs)")
        if total is None or len(found) >= total or calls == 1:
            break
    complete("phenom", len(found), total, url)
    for jid, (title, j) in found.items():
        slug = re.sub(r"[^A-Za-z0-9]+", "-", unicodedata_ascii(title)).strip("-") or "job"
        where = plain_text(j.get("location") or j.get("cityStateCountry") or j.get("cityState")) or \
            joined(j.get("city"), j.get("state"), j.get("country"))
        yield row(title, where, iso_date(j.get("postedDate") or j.get("dateCreated")),
                  f"https://{host}/{prefix}/job/{jid}/{slug}")


def unicodedata_ascii(text):
    import unicodedata
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


ORACLE_HOST = r"[a-z0-9-]+\.fa\.(?:[a-z0-9-]+\.)?(?:ocs\.)?oraclecloud(?:[1-9][0-9]?)?\.com"
ORACLE_FACETS = "LOCATIONS%3BWORK_LOCATIONS%3BWORKPLACE_TYPES%3BTITLES%3BCATEGORIES%3BORGANIZATIONS%3BPOSTING_DATES%3BFLEX_FIELDS"
ORACLE_PAGES = 25               # 200 jobs a page: 5,000 jobs


def oraclecloud(url):
    """https://<pod>.fa.<region>.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1 :
    Oracle Recruiting Cloud's public requisitions API, 200 jobs a page.

    A page can come back a row short mid-list (the site filters one out), so a short page
    doesn't end the read; the reported total does. A page that fails, or running out of
    pages before the total, is a partial read."""
    host = host_of(url, ORACLE_HOST, "oraclecloud")
    segs = path_segments(url)
    lang = segs[segs.index("CandidateExperience") + 1] if "CandidateExperience" in segs[:-1] else "en"
    site = segs[segs.index("sites") + 1] if "sites" in segs[:-1] else "CX_1"
    if not re.fullmatch(r"[A-Za-z0-9_]+", site) or not re.fullmatch(r"[a-zA-Z-]{2,8}", lang):
        raise ValueError(f"oraclecloud sourceUrl must include .../CandidateExperience/<lang>/sites/<site>: {url!r}")
    seen, rows, total, offset = set(), [], None, 0
    for page in range(ORACLE_PAGES):
        api = (f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true"
               f"&expand=requisitionList.workLocation,requisitionList.secondaryLocations"
               f"&finder=findReqs;siteNumber={site},facetsList={ORACLE_FACETS},limit=200,sortBy=POSTING_DATES_DESC,"
               f"offset={offset}&limit=200&offset={offset}")
        try:
            d = get_json(api)
        except FETCH_ERRORS as exc:
            if page == 0:
                raise
            raise PartialRead(f"oraclecloud: page {page + 1} failed after {len(rows)} jobs: {exc}") from exc
        items = d.get("items") if isinstance(d, dict) else None
        item = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else {}
        reqs = item.get("requisitionList")
        if not isinstance(reqs, list):
            if page == 0 and not items:
                raise ValueError(f"oraclecloud: no requisitions from site {site} on {host}")
            reqs = []
        if total is None and isinstance(item.get("TotalJobsCount"), int):
            total = item["TotalJobsCount"]
        for r in reqs:
            rid = str(r.get("Id") or "") if isinstance(r, dict) else ""
            if not re.fullmatch(r"[A-Za-z0-9_-]+", rid) or rid in seen:
                continue
            seen.add(rid)
            places = [r.get("PrimaryLocation") or ""] + [x.get("Name", "") for x in (r.get("secondaryLocations") or [])
                                                         if isinstance(x, dict)]
            ext = (r.get("ExternalURL") or "").strip()
            link = ext if ext.startswith("https://") else \
                f"https://{host}/hcmUI/CandidateExperience/{lang}/sites/{site}/job/{rid}"
            rows.append(row(" ".join(str(r.get("Title") or "").split()), joined(*places, sep=" · "),
                            iso_date(r.get("PostedDate")), link))
        offset += 200
        if not reqs or (total is not None and offset >= total) or (total is None and len(reqs) < 200):
            break
    else:
        raise PartialRead(f"oraclecloud: stopped at {ORACLE_PAGES} pages ({len(rows)} of {total} jobs) on {host}")
    yield from rows


EIGHTFOLD_PAGES = 200           # 10 jobs a page, fixed by the site: 2,000 jobs


def eightfold(url, search="", cap=FULL_CAP):
    """https://<company>.eightfold.ai/careers?domain=<company>.com : Eightfold's public jobs API,
    10 jobs a page. Sites moved to Eightfold's newer API answer the old one with 403; the
    newer one (/api/pcsx/search) is used then. Searched like Workday (see SEARCHED)."""
    from urllib.parse import parse_qs, urlencode
    host = host_of(url, r"[a-z0-9][a-z0-9-]*\.eightfold\.ai", "eightfold")
    domain = (parse_qs(urlsplit(url).query).get("domain") or [""])[0].strip()
    if domain and not re.fullmatch(r"[a-z0-9.-]+", domain.lower()):
        raise ValueError(f"eightfold: bad domain in {url!r}")
    pcsx, rows, seen, total, start = False, [], set(), None, 0
    for page in range(EIGHTFOLD_PAGES):
        params = {"start": start}
        if domain:
            params["domain"] = domain
        if search:
            params["query"] = search
        try:
            if not pcsx:
                try:
                    d = get_json(f"https://{host}/api/apply/v2/jobs?" + urlencode(dict(params, num=10)))
                except urllib.error.HTTPError as exc:
                    if exc.code != 403 or page:
                        raise
                    pcsx = True                       # the site moved to the newer API
            if pcsx:
                d = get_json(f"https://{host}/api/pcsx/search?" + urlencode(params))
                d = d.get("data") if isinstance(d, dict) else None
        except FETCH_ERRORS as exc:
            if page == 0:
                raise
            raise PartialRead(f"eightfold: page {page + 1} failed after {len(rows)} jobs: {exc}") from exc
        positions = d.get("positions") if isinstance(d, dict) else None
        if not isinstance(positions, list):
            raise ValueError(f"eightfold: no positions list from {host}")
        if total is None and isinstance(d.get("count"), int):
            total = d["count"]
        for j in positions:
            jid = str(j.get("id") or "") if isinstance(j, dict) else ""
            if not jid.isdigit() or jid in seen:
                continue
            seen.add(jid)
            link = j.get("canonicalPositionUrl") or j.get("positionUrl") or f"/careers/job/{jid}"
            if link.startswith("/"):
                link = f"https://{host}{link}"
            places = j.get("locations") if isinstance(j.get("locations"), list) else [j.get("location")]
            rows.append(row(" ".join(str(j.get("name") or j.get("posting_name") or "").split()),
                            joined(*[x for x in places if isinstance(x, str)], sep=" · "),
                            iso_date(j.get("t_create") or j.get("postedTs") or j.get("creationTs")), link))
        start += len(positions)
        if not positions or len(rows) >= cap or (total is not None and start >= total):
            break
    else:
        raise PartialRead(f"eightfold: stopped at {EIGHTFOLD_PAGES} pages ({len(rows)} of {total} jobs) on {host}")
    if not search:
        if total is not None and total > cap:
            raise PartialRead(f"eightfold: {host} lists {total} jobs, more than the {cap} read at most")
        complete("eightfold", len(rows), total, url)
    yield from rows[:cap]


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
TEXT_IN_LIST = ("greenhouse", "lever", "ashby", "justidjobs", "workable", "recruitee", "personio", "teamtailor",
                "jobvite")
DETAIL = {"smartrecruiters": smartrecruiters_detail, "bamboohr": bamboohr_detail,
          "breezy": jsonld_detail, "jazzhr": jsonld_detail, "applicantpro": jsonld_detail, "icims": icims_detail,
          "phenom": jsonld_detail, "eightfold": jsonld_detail, "successfactors": successfactors_detail}


METHODS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby, "bamboohr": bamboohr, "justidjobs": justidjobs,
           "smartrecruiters": smartrecruiters, "workday": workday,
           "workable": workable, "recruitee": recruitee, "breezy": breezy, "rippling": rippling,
           "personio": personio, "teamtailor": teamtailor, "jazzhr": jazzhr, "applicantpro": applicantpro,
           "icims": icims, "jobvite": jobvite, "successfactors": successfactors, "phenom": phenom,
           "oraclecloud": oraclecloud, "eightfold": eightfold}

# Job systems that search server-side. Without --all, run() asks each once per term in
# SEARCH_TERMS, up to SEARCH_CAP results each, instead of reading the whole list.
SEARCHED = ("workday", "eightfold")
SEARCH_TERMS = ("design", "intern", "co-op")
SEARCH_CAP = 100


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


def posting_files(root=None):
    """(id, data) for every readable posting file, in any status."""
    for p in sorted(((root or ROOT) / "postings").rglob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(d, dict):
            yield str(d.get("id") or p.stem), d


def known_keys(root=None, skip=()):
    """Keys for every posting already in the repo (any status), to hide jobs already on the board.

    `skip` names postings left out: only the closed postings reopenable() returns,
    so a closed job listed again comes back as a reopened candidate."""
    keys = set()
    for pid, d in posting_files(root):
        if pid not in skip:
            keys.update(job_keys(str(d.get("url") or "")))
    return keys


def reopenable(root=None, today=None, after_days=None):
    """{posting id: its job keys} for closed postings whose closedAt is more than
    thresholds.reopenAfterDays (default 30) before today.

    A job listed again under one of these keys is shown with "reopened": <id> (a flag:
    the routine re-vets it and reopens that same file as pending). Postings in any other
    status never come back: "hidden" is a job a person rejected or hid."""
    if after_days is None:
        after_days = board_config(root).get("thresholds", {}).get("reopenAfterDays", 30)
    today = today or dt.date.today()
    out = {}
    for pid, d in posting_files(root):
        if d.get("status") != "closed" or not d.get("url"):
            continue
        try:
            closed = dt.date.fromisoformat(str(d.get("closedAt") or "")[:10])
        except ValueError:
            continue                    # no closing date: can't tell, so it stays hidden
        if (today - closed).days > after_days:
            out[pid] = job_keys(str(d["url"]))
    return out


def flags(posted, url, reopen, today, old_days):
    """The flags a candidate job carries. Flags only: they never hide or drop a job.

      "old": true          the employer's posting date is more than old_days ago
      "reopened": "<id>"   the job is a closed posting from reopenable(), listed again"""
    out = {}
    days = posted_days_ago(posted, today)
    if days is not None and days > old_days:
        out["old"] = True
    keys = job_keys(url)
    for pid, pkeys in sorted(reopen.items()):
        if keys & pkeys:
            out["reopened"] = pid
            break
    return out


def posted_days_ago(posted, today):
    """Days since the employer's posting date, or None when the job gives no real date
    ("Posted 30+ Days Ago" and the like are not dates, and are never guessed from)."""
    try:
        return (today - dt.date.fromisoformat(str(posted or "")[:10])).days
    except ValueError:
        return None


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
    fetch = METHODS[method]
    if method in SEARCHED and not show_all:
        # Large job systems search server-side; ask once per keyword group to keep calls few.
        seen, rows = set(), []
        # Each search is capped at SEARCH_CAP results; titles are filtered below.
        for q in SEARCH_TERMS:
            for r in fetch(url, q, cap=SEARCH_CAP):
                if r[3] not in seen:
                    seen.add(r[3])
                    rows.append(r)
        total = len(rows)
    else:
        rows = list(fetch(url))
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
    today = dt.date.today()
    reopen = reopenable(today=today)
    old_days = board_config().get("thresholds", {}).get("oldPostingDays", 90)
    try:
        if a.all or a.known:
            shown, total = run(method, url, a.all)
            hidden = 0
        else:
            shown, total, hidden = new_jobs(method, url, known_keys(skip=reopen))
    except FETCH_ERRORS as exc:
        print(f"# ERROR {type(exc).__name__}: {exc}")
        return 1
    for title, where, posted, link in shown:
        f = flags(posted, link, reopen, today, old_days)
        note = " ".join((["old"] if f.get("old") else []) + ([f"reopened:{f['reopened']}"] if "reopened" in f else []))
        cols = (title, where, posted, link) + ((note,) if note else ())
        print("\t".join(str(x).replace("\t", " ").replace("\n", " ") for x in cols))
    scope = "jobs found by design searches" if method == "workday" and not a.all else "jobs in the list"
    note = f", {hidden} already on the board hidden" if hidden else ""
    print(f"# {len(shown)} shown{note}, of {total} {scope} ({method} {url})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
