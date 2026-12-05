#!/usr/bin/env python3
"""Propose a job-system feed for watchlist entries that are still checked by web search or page.

Standard library only. Ported in spirit from career-ops `discover-ats.mjs` (MIT; see
NOTICE.md), with a stricter identity check. Run by hand, or by the "Watchlist
approvals" Action when asked to rediscover:

  python3 scripts/discover_ats.py                 # every active search and page entry
  python3 scripts/discover_ats.py --only afl,duolingo
  python3 scripts/discover_ats.py --no-probe      # links and registry only, no slug guessing

It writes PROPOSALS ONLY, and only to reports/ (guardrail G4):

  reports/watchlist-proposals.json   for scripts/watchlist_approvals.py
  reports/watchlist-proposals.md     the same, readable

It never changes a watchlist entry. A proposal reaches the watchlist only when an
approver ticks it in the "Watchlist changes to review" issue.

Where candidate boards come from, for each entry:
  1. Links already on record: the entry's careersUrl and the links of its postings
     (any status) that point at a job system this repo reads.
  2. The pinned career-ops registry in data/registry/ (scripts/refresh_registry.py):
     rows whose employer name matches the entry's (same name_key() as the employer
     report), and rows whose website is one of the entry's own domains.
  3. Only when 1 and 2 give nothing usable: the employer's own careers page (the
     entry's careersUrl, and a page entry's sourceUrl, when it is on the employer's own
     site). One read each, through fetch_jobs.get_page() (robots.txt, pacing, User-Agent).
     A job-system board it links to counts as a link (L below).
  4. Only when 1 to 3 give nothing usable: a live probe of Greenhouse, Lever, Ashby
     and SmartRecruiters with slugs built from the name.

Built In (builtin.com, builtinchicago.org and its other city sites) is never read: its
terms of use forbid bots and scrapers. A Built In link never counts as the employer's
domain. An entry whose only link is on Built In is listed for follow-up, asking for the
employer's own careers link.

Every candidate board is read through fetch_jobs.run(), the one dispatcher (G2). Then
it is checked against the entry, because names collide (the registry has "AFL" on
Phenom, and "Duolingo" on Breezy and on Greenhouse):

  J  jobs     the board answers and lists at least one job (required)
  L  link     the entry's careersUrl or one of its postings points at this board, or
              a job on the board has the same link as one of its postings
  D  domain   a domain the board gives (the registry's website, Ashby's or Lever's
              link to the company site, a site on the employer's own domain, the
              employer-domain links of its jobs) is one of the entry's domains
              (its careersUrl and its postings' links, leaving out job boards)
  N  name     the board's own name (Greenhouse's and SmartRecruiters' company name, the
              page title of the others) is the entry's name. The registry's name
              never counts as the board's own.
  X  conflict the board's own name is a different company, or both sides have
              domains and none agree. A link (L) outweighs a conflict.

  verified   J, and L or D, and no X
  name only  J and N and no X, where there is no domain on one side to compare.
             Shown in the issue, but left out of "Approve all": each needs its own tick.
  anything else is not proposed and is listed for follow-up with the reason.

When more than one board passes for an entry, the one verified board wins and the
rest are shown as "also seen"; with no single verified board, nothing is proposed
and the entry is listed as ambiguous. A board an approver rejected
(config/watchlist-rejected.json) is never proposed again.

Only job titles are kept (five design titles per board as a sanity check). No job
description is written anywhere (G6).
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import html
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_jobs  # noqa: E402
from build_feed import Board, md, md_link  # noqa: E402
from employers_report import name_key, source_label  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
REGISTRY_DIR = Path("data") / "registry"
REJECTED_FILE = Path("config") / "watchlist-rejected.json"
SCOPE_METHODS = ("search", "page")
PROBE_METHODS = ("greenhouse", "lever", "ashby", "smartrecruiters")
SAMPLE_TITLES = 5
SHARED_HOST_COMPANIES = 3       # a host the board's postings use for this many companies is a job board

# Hosts of job systems: a link there says which system, never which employer's domain.
ATS_SUFFIXES = ("greenhouse.io", "lever.co", "ashbyhq.com", "smartrecruiters.com", "myworkdayjobs.com",
                "myworkdaysite.com", "workday.com", "workable.com", "recruitee.com", "breezy.hr", "bamboohr.com",
                "rippling.com", "personio.de", "personio.com", "teamtailor.com", "applytojob.com", "jazzhr.com",
                "applicantpro.com", "icims.com", "jobvite.com", "oraclecloud.com", "eightfold.ai", "pinpointhq.com",
                "join.com", "homerun.co", "avature.net", "csod.com", "successfactors.com", "successfactors.eu",
                "sapsf.com", "sapsf.eu", "hr.cloud.sap", "paylocity.com", "ultipro.com", "ukg.com", "adp.com",
                "taleo.net", "dayforcehcm.com", "brassring.com", "paycomonline.net", "hirebridge.com",
                "linkedin.com", "indeed.com", "glassdoor.com")
# Job boards that list many employers' jobs: a link there never says which employer's domain,
# and is never read. Built In's terms of use forbid automated reading (checked Dec 5, 2026).
JOB_BOARD_DOMAINS = ("builtin.com", "builtinchicago.org", "builtinnyc.com", "builtinsf.com", "builtinseattle.com",
                     "builtinboston.com", "builtinaustin.com", "builtincolorado.com", "builtinla.com",
                     "builtinlondon.uk")
RESERVED_LABELS = {"www", "app", "api", "jobs", "careers", "help", "support", "static", "cdn", "feeds", "blog"}
# Board systems on the employer's own domain: the board's host is the employer's domain.
OWN_DOMAIN = ("successfactors", "phenom")
# Systems whose own name for the board is reliable enough that a different name is a conflict.
STRUCTURED_NAME = ("greenhouse", "smartrecruiters", "lever", "ashby")
# Extra words a board's own name may carry beyond the entry's name and still be the same company.
NAME_EXTRAS = {"technologies", "technology", "tech", "labs", "holdings", "international", "global", "worldwide",
               "brands", "enterprises", "industries", "incorporated", "limited", "plc", "ag", "sa", "nv", "bv",
               "se", "careers", "jobs", "us", "america"}
TITLE_DECOR = re.compile(r"\b(?:current |job |open )?(?:jobs?|careers?|openings?|positions?|opportunities)\b"
                         r"|\b(?:career (?:page|site)|work with us|join (?:us|our team)|home|search|at|with)\b", re.I)
VIA_RANK = {"link": 0, "careers page": 0, "registry": 1, "probe": 2}
HREF = re.compile(r"""(?:href|src|data-href|data-url)\s*=\s*["']([^"'<>\s]+)["']""", re.I)


# --------------------------------------------------------------------------------------
# URLs: which job-system board a link is on, and whose domain it is
# --------------------------------------------------------------------------------------

def _label(x):
    x = (x or "").lower()
    return x if re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x) and x not in RESERVED_LABELS else ""


def _slug(x):
    return x if re.fullmatch(r"[A-Za-z0-9._-]{2,100}", x or "") else ""


def link_board(url):
    """(method, sourceUrl) for a link on a job system fetch_jobs.py reads, else None.
    The sourceUrl is always built here, in the format fetch_jobs.py documents."""
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    segs = [s for s in parts.path.split("/") if s]
    first = segs[0] if segs else ""
    m = re.fullmatch(r"(?:job-boards|boards)(\.eu)?\.greenhouse\.io", host)
    if m:
        board = first if first not in ("embed", "v1") else (parse_qs(parts.query).get("for") or [""])[0]
        if _slug(board):
            return "greenhouse", f"https://boards-api{m.group(1) or ''}.greenhouse.io/v1/boards/{board.lower()}/jobs"
        return None
    m = re.fullmatch(r"boards-api(\.eu)?\.greenhouse\.io", host)
    if m and len(segs) >= 3 and segs[:2] == ["v1", "boards"] and _slug(segs[2]):
        return "greenhouse", f"https://boards-api{m.group(1) or ''}.greenhouse.io/v1/boards/{segs[2].lower()}/jobs"
    m = re.fullmatch(r"jobs(\.eu)?\.lever\.co", host)
    if m and _slug(first):
        return "lever", f"https://api{m.group(1) or ''}.lever.co/v0/postings/{first.lower()}?mode=json"
    if host == "jobs.ashbyhq.com" and _slug(first):
        return "ashby", f"https://api.ashbyhq.com/posting-api/job-board/{first}"
    if host in ("jobs.smartrecruiters.com", "careers.smartrecruiters.com") and _slug(first):
        return "smartrecruiters", f"https://api.smartrecruiters.com/v1/companies/{first}/postings"
    m = re.fullmatch(r"([a-z0-9-]+)\.(wd\d{1,3})\.myworkdayjobs\.com", host)
    if m:
        segs2 = segs[1:] if segs and re.fullmatch(r"[a-z]{2}-[A-Z]{2}", segs[0]) else segs
        if segs2 and re.fullmatch(r"[A-Za-z0-9_-]+", segs2[0]) and segs2[0] not in ("wday", "job"):
            return "workday", f"https://{host}/{segs2[0]}"
        return None
    if host == "apply.workable.com" and _slug(first) and first != "j":
        return "workable", f"https://apply.workable.com/{first.lower()}"
    if host == "ats.rippling.com" and _slug(first):
        return "rippling", f"https://ats.rippling.com/{first}/jobs"
    if host == "jobs.jobvite.com" and _slug(first):
        return "jobvite", f"https://jobs.jobvite.com/{first.lower()}"
    m = re.fullmatch(r"([a-z0-9-]+)\.jobs\.personio\.(de|com)", host)
    if m and _label(m.group(1)):
        return "personio", f"https://{host}"
    m = re.fullmatch(r"(?:[a-z]{2,3})?careers(?:[a-z]{2,3})?-([a-z0-9-]+)\.icims\.com", host)
    if m:
        return "icims", f"https://{host}/jobs/search?ss=1"
    m = re.fullmatch(r"[a-z0-9-]+\.fa\.(?:[a-z0-9-]+\.)?(?:ocs\.)?oraclecloud\d{0,2}\.com", host)
    if m and "CandidateExperience" in segs[:-1] and "sites" in segs[:-1]:
        i = segs.index("sites")
        lang = segs[segs.index("CandidateExperience") + 1]
        if i + 1 < len(segs):
            return "oraclecloud", f"https://{host}/hcmUI/CandidateExperience/{lang}/sites/{segs[i + 1]}"
    m = re.fullmatch(r"([a-z0-9-]+)\.eightfold\.ai", host)
    if m and _label(m.group(1)):
        domain = (parse_qs(parts.query).get("domain") or [""])[0].lower()
        if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", domain):
            return "eightfold", f"https://{host}/careers?domain={domain}"
        return None
    for suffix, method, path in ((".recruitee.com", "recruitee", ""), (".breezy.hr", "breezy", ""),
                                 (".bamboohr.com", "bamboohr", "/careers/list"),
                                 (".teamtailor.com", "teamtailor", ""), (".applytojob.com", "jazzhr", "/apply"),
                                 (".applicantpro.com", "applicantpro", "/jobs/")):
        if host.endswith(suffix) and _label(host[:-len(suffix)]) and "." not in host[:-len(suffix)]:
            return method, f"https://{host}{path}"
    return None


def board_key(method, url):
    """One key per board, to compare a candidate with links, other candidates and rejections."""
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return f"{method}:{url}"
    path = parts.path.rstrip("/")
    query = f"?{parts.query}" if method == "eightfold" and parts.query else ""
    return f"{method}:{(parts.hostname or '').lower()}{path.lower()}{query.lower()}"


def registry_source(row):
    """(method, sourceUrl) for a registry row this repo can read, else None."""
    ats, url = row.get("ats"), row.get("careers_url", "")
    if ats in OWN_DOMAIN:
        host = (urlsplit(url).hostname or "").lower()
        return (ats, url.rstrip("/")) if host and not is_ats_host(host) else None
    found = link_board(url)
    return found if found and found[0] == ats else None


def registrable(host):
    """example.com from jobs.example.com; example.co.uk from careers.example.co.uk."""
    labels = [x for x in (host or "").lower().removeprefix("www.").split(".") if x]
    if len(labels) < 2:
        return ""
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in ("co", "com", "org", "net", "ac", "gov", "edu"):
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def is_ats_host(host):
    host = (host or "").lower()
    return any(host == s or host.endswith("." + s) for s in ATS_SUFFIXES)


def is_job_board(url):
    """True for a link on a job board in JOB_BOARD_DOMAINS (Built In): never read, never the employer."""
    try:
        host = (urlsplit((url or "").strip()).hostname or "").lower()
    except ValueError:
        return False
    return registrable(host) in JOB_BOARD_DOMAINS


def domain_of(url, shared=()):
    """The employer domain a link is on, or "" for a job system, a job board or no link."""
    try:
        host = (urlsplit((url or "").strip()).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""
    if not host or is_ats_host(host):
        return ""
    dom = registrable(host)
    return "" if not dom or dom in shared or dom in JOB_BOARD_DOMAINS else dom


def careers_pages(entry, shared=()):
    """The entry's own careers pages on the employer's site: its careersUrl, and a page
    entry's sourceUrl. Never a job system, a job board or a Built In page."""
    urls = [entry.get("careersUrl", "")]
    if entry.get("method") == "page":
        urls.append(entry.get("sourceUrl", ""))
    out = []
    for u in (x.strip() for x in urls if x):
        if u.startswith("https://") and domain_of(u, shared) and not link_board(u) and u not in out:
            out.append(u)
    return out


def page_boards(text, base):
    """[(method, sourceUrl)] for every job-system board a page links to, in page order."""
    out, seen = [], set()
    for raw in HREF.findall(text or ""):
        found = link_board(urljoin(base, html.unescape(raw)))
        if found and board_key(*found) not in seen:
            seen.add(board_key(*found))
            out.append(found)
    return out


# --------------------------------------------------------------------------------------
# Names
# --------------------------------------------------------------------------------------

def names_agree(board_name, entry_key):
    """True when the board's own name is the entry's company (extra words allowed only
    from NAME_EXTRAS, so "Kaleidoscope Innovation" is never "Kaleidoscope")."""
    b, e = name_key(board_name).split(), entry_key.split()
    if not b or not e:
        return False
    if b == e:
        return True
    short, long_ = (b, e) if len(b) < len(e) else (e, b)
    return long_[:len(short)] == short and all(w in NAME_EXTRAS for w in long_[len(short):])


def title_names(page_title):
    """Candidate company names in a page title: "Careers at AFL | Home" -> ["AFL"]."""
    out = []
    for part in re.split(r"\s+[-–—:|·]\s+|\s*[|·]\s*", html.unescape(page_title or "")):
        name = " ".join(TITLE_DECOR.sub(" ", part).split())
        if name and name.lower() not in ("the", "and"):
            out.append(name)
    return out


def slugs(company):
    """Slugs to probe, from the name: hyphenated and joined, of the full name and of its
    name_key. Never a single word cut from a longer name."""
    base = re.sub(r"\s*\([^)]*\)\s*$", "", company or "")
    out = []
    for text in (base, name_key(base)):
        hyph = re.sub(r"[^a-z0-9]+", "-", text.lower().replace("&", " and ")).strip("-")
        for s in (hyph, hyph.replace("-", "")):
            if len(s) >= 3 and s not in out:
                out.append(s)
    return out[:4]


# --------------------------------------------------------------------------------------
# Inputs
# --------------------------------------------------------------------------------------

def load_registry(root: Path):
    """({name_key: [rows]}, {website: [rows]}, source metadata) from the pinned snapshot, or empty."""
    folder = root / REGISTRY_DIR
    by_name, by_site = {}, {}
    try:
        meta = json.loads((folder / "SOURCE.json").read_text(encoding="utf-8"))
        raw = gzip.decompress((folder / "boards.ndjson.gz").read_bytes()).decode("utf-8")
    except (OSError, ValueError):
        return by_name, by_site, None
    for line in raw.splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        key = name_key(r.get("name", ""))
        if key:
            by_name.setdefault(key, []).append(r)
        if r.get("website"):
            by_site.setdefault(r["website"].lower(), []).append(r)
    return by_name, by_site, {k: meta.get(k) for k in ("source", "commit", "committed", "rows")}


def load_rejected(root: Path):
    try:
        data = json.loads((root / REJECTED_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {(d.get("id"), d.get("board")): d for d in data if isinstance(d, dict)} if isinstance(data, list) else {}


def scope_entries(root: Path, only=None):
    out = []
    for p in sorted((root / "watchlist").rglob("*.json")):
        if "_inactive" in p.parts or "_errors" in p.parts:
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(d, dict) and d.get("status") == "active" and d.get("method") in SCOPE_METHODS:
            if not only or d.get("id") in only:
                out.append((p.relative_to(root).as_posix(), d))
    return out


def postings(root: Path):
    out = []
    for p in sorted((root / "postings").rglob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(d, dict) and d.get("url"):
            out.append(d)
    return out


def shared_domains(posts):
    """Domains the board's postings use for SHARED_HOST_COMPANIES or more companies: job boards."""
    seen = {}
    for d in posts:
        dom = domain_of(d.get("url"))
        if dom:
            seen.setdefault(dom, set()).add(name_key(d.get("company", "")))
    return {dom for dom, cos in seen.items() if len(cos) >= SHARED_HOST_COMPANIES}


def entry_postings(entry, posts):
    key, label = name_key(entry.get("company", "")), source_label(entry)
    return [d for d in posts if d.get("source") == label or name_key(d.get("company", "")) == key
            or (d.get("employer") and name_key(d["employer"]) == key)]


# --------------------------------------------------------------------------------------
# Reading a board and what it says about itself
# --------------------------------------------------------------------------------------

def read_board(method, url):
    """(jobs listed, design-titled jobs, sample titles, job links) through fetch_jobs.run()."""
    if method in fetch_jobs.SEARCHED:
        rows, total = fetch_jobs.run(method, url)          # searched: titles already filtered
        design = rows
    else:
        rows, total = fetch_jobs.run(method, url, show_all=True)
        words = fetch_jobs.keywords()
        design = [r for r in rows if fetch_jobs.matches(r[0], words)]
    titles = sorted({r[0] for r in design})[:SAMPLE_TITLES]
    return total, len(design), titles, [r[3] for r in rows]


def page_title(text):
    m = re.search(r"<title[^>]*>(.*?)</title>", text or "", re.I | re.S)
    t = html.unescape(" ".join(m.group(1).split())) if m else ""
    m = re.search(r'<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']+)', text or "", re.I)
    return t, (html.unescape(m.group(1).strip()) if m else "")


def identity(method, source_url):
    """{"name": the board's own name or "", "nameFrom": where, "websites": [domains the board gives]}."""
    out = {"name": "", "nameFrom": "", "websites": []}
    try:
        if method == "greenhouse":
            api = re.sub(r"/jobs/?$", "", source_url.split("?")[0])
            d = fetch_jobs.get_json(api)
            out["name"], out["nameFrom"] = (d.get("name") or "").strip(), "Greenhouse's name for the board"
        elif method == "smartrecruiters":
            d = fetch_jobs.get_json(source_url.split("?")[0] + "?limit=1")
            content = d.get("content") or []
            name = ((content[0] or {}).get("company") or {}).get("name", "") if content else ""
            out["name"], out["nameFrom"] = name.strip(), "SmartRecruiters' company name"
        elif method in ("lever", "ashby"):
            slug = [s for s in urlsplit(source_url).path.split("/") if s][-1]
            host = "jobs.ashbyhq.com" if method == "ashby" else urlsplit(source_url).hostname.replace("api", "jobs", 1)
            text, _ = fetch_jobs.get_page(f"https://{host}/{slug}")
            title, site = page_title(text)
            names = title_names(site or title)
            out["name"], out["nameFrom"] = (names[0] if names else ""), f"the {method.title()} page title"
            if method == "ashby":
                m = re.search(r'"publicWebsite"\s*:\s*"([^"]+)"', text)
            else:
                m = (re.search(r'<a[^>]+class="main-header-logo"[^>]+href="([^"]+)"', text)
                     or re.search(r'<a[^>]+href="([^"]+)"[^>]+class="main-header-logo"', text))
            if m and domain_of(m.group(1)):
                out["websites"].append(domain_of(m.group(1)))
        elif method not in ("workday", "oraclecloud"):
            text, _ = fetch_jobs.get_page(source_url)
            title, site = page_title(text)
            names = title_names(site) + title_names(title)
            out["name"], out["nameFrom"] = (" / ".join(names[:3]), "the board's page title") if names else ("", "")
    except fetch_jobs.FETCH_ERRORS + (AttributeError, IndexError, KeyError, TypeError):
        pass
    if method in OWN_DOMAIN:
        dom = domain_of(source_url)
        if dom:
            out["websites"].append(dom)
    return out


# --------------------------------------------------------------------------------------
# Judging a candidate
# --------------------------------------------------------------------------------------

def judge(cand, ctx):
    """Fill in cand's evidence and verdict from what the board said and what the entry has."""
    entry_key, entry_domains, entry_boards, entry_links = ctx["key"], ctx["domains"], ctx["boards"], ctx["jobKeys"]
    ev, conflicts = [], []
    link = cand["board"] in entry_boards
    if link:
        ev.append("link: " + entry_boards[cand["board"]])
    shared = set()
    for u in cand.pop("_jobLinks", []):
        shared |= fetch_jobs.job_keys(u) & entry_links
    if shared and not link:
        link = True
        ev.append("link: a job on this board has the same link as one of the entry's postings")
    idn = cand.pop("_identity", {"name": "", "nameFrom": "", "websites": []})
    board_domains = set(idn["websites"]) | set(cand.pop("_jobDomains", []))
    if cand.get("registryWebsite"):
        board_domains.add(cand["registryWebsite"].lower())
    agree = sorted(board_domains & entry_domains)
    domain = bool(agree)
    if domain:
        ev.append(f"domain: the board gives {', '.join(agree)}, which is also the entry's")
    elif board_domains and entry_domains:
        conflicts.append(f"the board gives {', '.join(sorted(board_domains))} but the entry's links are on "
                         f"{', '.join(sorted(entry_domains))}")
    name = False
    if idn["name"]:
        parts = [p.strip() for p in idn["name"].split(" / ")]
        name = any(names_agree(p, entry_key) for p in parts)
        if name:
            ev.append(f"name: {idn['nameFrom']} is \"{idn['name']}\"")
        elif cand["method"] in STRUCTURED_NAME:
            conflicts.append(f"{idn['nameFrom']} is \"{idn['name']}\", a different name")
    if cand.get("registryName"):
        ev.append(f"registry: career-ops lists \"{cand['registryName']}\" on this board (not counted as proof)")
    cand["evidence"] = ev
    cand["checks"] = {"jobs": cand["jobCount"] > 0, "link": link, "domain": domain, "name": name}
    if cand.get("error"):
        cand["verdict"], cand["why"] = "error", cand["error"]
    elif cand["jobCount"] == 0:
        cand["verdict"], cand["why"] = "empty", "the board answered but lists no jobs"
    elif link:
        cand["verdict"] = "verified"
        if conflicts:
            cand["evidence"].append("note: " + "; ".join(conflicts) + " (the link outweighs this)")
    elif conflicts:
        cand["verdict"], cand["why"] = "conflict", "; ".join(conflicts)
    elif domain:
        cand["verdict"] = "verified"
    elif name:
        cand["verdict"] = "name-only"
    else:
        cand["verdict"], cand["why"] = "unconfirmed", ("nothing on the board names this company or its site; "
                                                       "only the registry or a guessed slug ties them")
    return cand


def check_candidate(cand, ctx):
    try:
        total, n_design, titles, links = read_board(cand["method"], cand["sourceUrl"])
    except fetch_jobs.FETCH_ERRORS as exc:
        cand.update(jobCount=0, designJobs=0, sampleTitles=[], error=f"{type(exc).__name__}: {exc}")
        return judge(cand, ctx)
    cand.update(jobCount=total, designJobs=n_design, sampleTitles=titles)
    cand["_jobLinks"] = links
    cand["_jobDomains"] = sorted({d for d in (domain_of(u, ctx["shared"]) for u in links) if d})
    if total:
        cand["_identity"] = identity(cand["method"], cand["sourceUrl"])
    return judge(cand, ctx)


def candidate(method, url, via, **extra):
    return {"method": method, "sourceUrl": url, "board": board_key(method, url), "via": via, **extra}


def resolve(path, entry, env, probe=True):
    """One entry -> {"proposal": ...} or {"followUp": ...}."""
    key = name_key(entry.get("company", ""))
    posts = entry_postings(entry, env["postings"])
    links = [("the entry's careers link", entry.get("careersUrl", ""))] + \
            [(f"posting {d.get('id')} links to it", d.get("url", "")) for d in posts]
    domains = {d for d in (domain_of(u, env["shared"]) for _, u in links) if d}
    boards = {}
    for why, u in links:
        found = link_board(u)
        if found:
            boards.setdefault(board_key(*found), why)
    job_keys = set()
    for d in posts:
        if not fetch_jobs.blocked(d.get("url", ""), env["blocked"]):
            job_keys |= fetch_jobs.job_keys(d.get("url", ""))
    ctx = {"key": key, "domains": domains, "boards": boards, "jobKeys": job_keys, "shared": env["shared"]}

    cands = {}
    for why, u in links:
        found = link_board(u)
        if found and board_key(*found) not in cands:
            cands[board_key(*found)] = candidate(*found, "link")
    unreadable = []
    rows = list(env["byName"].get(key, [])) + [r for dom in sorted(domains) for r in env["bySite"].get(dom, [])]
    for r in rows:
        found = registry_source(r)
        if not found:
            unreadable.append(f"{r.get('ats')}: {r.get('careers_url')} (\"{r.get('name')}\")")
            continue
        k = board_key(*found)
        if k in cands:
            cands[k].setdefault("registryName", r.get("name", ""))
            cands[k].setdefault("registryWebsite", r.get("website", ""))
        else:
            cands[k] = candidate(*found, "registry", registryName=r.get("name", ""),
                                 registryWebsite=r.get("website", ""))
    checked = [check_candidate(c, ctx) for c in cands.values() if (entry["id"], c["board"]) not in env["rejected"]]
    rejected = [c for c in cands.values() if (entry["id"], c["board"]) in env["rejected"]]
    pages = careers_pages(entry, env["shared"])
    page_errors = {}
    if not any(c["verdict"] in ("verified", "name-only") for c in checked):
        for page in pages:
            try:
                text, _ = fetch_jobs.get_page(page)
            except fetch_jobs.FETCH_ERRORS as exc:
                page_errors[page] = f"{type(exc).__name__}: {exc}"     # named in the follow-up reason
                continue
            for found in page_boards(text, page):
                k = board_key(*found)
                if (entry["id"], k) in env["rejected"]:
                    if k not in cands:
                        cands[k] = candidate(*found, "careers page")
                        rejected.append(cands[k])
                    continue
                boards.setdefault(k, f"the employer's careers page {page} links to it")
                c = check_candidate(candidate(*found, "careers page"), ctx)
                cands[k] = c
                checked = [x for x in checked if x["board"] != k] + [c]
    probed = 0
    if probe and not any(c["verdict"] in ("verified", "name-only") for c in checked):
        for slug in slugs(entry.get("company", "")):
            for method in PROBE_METHODS:
                found = link_board({"greenhouse": f"https://job-boards.greenhouse.io/{slug}",
                                    "lever": f"https://jobs.lever.co/{slug}",
                                    "ashby": f"https://jobs.ashbyhq.com/{slug}",
                                    "smartrecruiters": f"https://jobs.smartrecruiters.com/{slug}"}[method])
                k = board_key(*found)
                if k in cands or (entry["id"], k) in env["rejected"]:
                    continue
                probed += 1
                c = check_candidate(candidate(*found, "probe", slug=slug), ctx)
                cands[k] = c
                if c["jobCount"] > 0:          # a guessed slug that doesn't answer is not worth listing
                    checked.append(c)

    base = {"id": entry["id"], "company": entry.get("company", ""), "file": path,
            "currentMethod": entry.get("method"), "careersUrl": entry.get("careersUrl", ""),
            "programs": entry.get("programs", [])}
    good = [c for c in checked if c["verdict"] == "verified"]
    named = [c for c in checked if c["verdict"] == "name-only"]
    pick = None
    if len({c["board"] for c in good}) == 1:
        pick = good[0]
    elif not good and len({c["board"] for c in named}) == 1:
        pick = named[0]
    clean = [{k: v for k, v in c.items() if not k.startswith("_")} for c in checked]
    if pick:
        others = [summary(c) for c in clean if c["board"] != pick["board"]]
        prop = dict(base, **{k: pick[k] for k in ("method", "sourceUrl", "board", "via", "verdict", "jobCount",
                                                    "designJobs", "sampleTitles", "evidence")})
        prop["alsoSeen"] = others
        if rejected:
            prop["rejectedEarlier"] = [c["sourceUrl"] for c in rejected]
        return {"proposal": prop}
    if len(good) > 1 or (not good and len(named) > 1):
        reason = ("ambiguous: more than one board passes the identity check, so none is proposed; "
                  "pick one by hand")
    elif any(c["verdict"] == "conflict" for c in clean):
        reason = "a board was found under this name, but it looks like a different company (name collision)"
    elif any(c["verdict"] == "unconfirmed" for c in clean):
        reason = "a board was found, but nothing on it confirms it is this company"
    elif any(c["verdict"] == "empty" for c in clean):
        reason = "a board was found, but it lists no jobs right now"
    elif any(c["verdict"] == "error" for c in clean):
        reason = "a board couldn't be read (see the error); try again later"
    elif rejected:
        reason = "the only board found was rejected earlier"
    elif unreadable:
        reason = "the registry lists a board on a job system this repo doesn't read"
    elif page_errors:
        reason = ("the employer's careers page couldn't be read, so its links to a job system weren't checked "
                  "(see pageErrors); try again later or look at it by hand")
    elif not pages and any(is_job_board(u) for u in (entry.get("careersUrl"), entry.get("sourceUrl"))):
        reason = ("the entry's only link is a Built In page, which no script may read (Built In's terms of use): "
                  "add the employer's own careers link so its job system can be found")
    else:
        reason = "no job system found: keep it as a web search or careers-page entry"
    follow = dict(base, reason=reason, candidates=[summary(c) for c in clean], probed=probed)
    if unreadable:
        follow["unreadableBoards"] = unreadable
    if page_errors:
        follow["pageErrors"] = page_errors
    return {"followUp": follow}


def summary(c):
    out = {k: c.get(k) for k in ("method", "sourceUrl", "via", "verdict", "jobCount", "designJobs", "sampleTitles")}
    out["why"] = c.get("why") or "; ".join(c.get("evidence", []))
    return out


def mark_shared(props):
    """Note proposals that point more than one entry at the same board (brands of one employer
    sharing a careers site). Approving more than one would read the same list twice, so each
    needs its own tick: watchlist_approvals.py leaves them out of "Approve all verified"."""
    by_board = {}
    for p in props:
        by_board.setdefault(p["board"], []).append(p["id"])
    for p in props:
        others = [i for i in by_board[p["board"]] if i != p["id"]]
        if others:
            p["sameBoardAs"] = others
        else:
            p.pop("sameBoardAs", None)


def environment(root: Path):
    """(what resolve() needs: registry, postings, shared job-board domains, rejections; registry metadata)."""
    by_name, by_site, meta = load_registry(root)
    posts = postings(root)
    env = {"byName": by_name, "bySite": by_site, "postings": posts, "shared": shared_domains(posts),
           "rejected": load_rejected(root), "blocked": fetch_jobs.blocked_hosts(root)}
    return env, meta


def discover(root: Path, now: dt.datetime, only=None, probe=True, workers=4):
    env, meta = environment(root)
    by_name = env["byName"]
    todo = scope_entries(root, only)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        results = list(pool.map(lambda pe: resolve(pe[0], pe[1], env, probe), todo))
    props = [r["proposal"] for r in results if "proposal" in r]
    props.sort(key=lambda p: (p["verdict"] != "verified", VIA_RANK.get(p["via"], 9), p["id"]))
    mark_shared(props)
    follow = sorted((r["followUp"] for r in results if "followUp" in r), key=lambda f: (f["reason"], f["id"]))
    counts = {"entries": len(todo), "proposed": len(props),
              "verified": sum(p["verdict"] == "verified" for p in props),
              "nameOnly": sum(p["verdict"] == "name-only" for p in props), "followUp": len(follow),
              "registryNameMatches": sum(1 for _, e in todo if name_key(e.get("company", "")) in by_name)}
    return {"generated": now.isoformat(timespec="minutes"), "registry": meta, "probe": probe,
            "counts": counts, "proposals": props, "followUp": follow}


# --------------------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------------------

def to_markdown(report):
    c = report["counts"]
    reg = report.get("registry") or {}
    lines = ["# Watchlist proposals", "",
             f"Generated {report['generated']} by `scripts/discover_ats.py`. Proposals only: nothing here changes "
             "the watchlist until an approver ticks it in the \"Watchlist changes to review\" issue.", "",
             f"- {c['entries']} active search and page entries checked; {c['registryNameMatches']} have an exact "
             f"name match in the career-ops registry"
             + (f" (commit `{(reg.get('commit') or '')[:7]}`, {reg.get('rows')} boards)." if reg else
                " (no registry snapshot found)."),
             f"- **{c['proposed']} proposed:** {c['verified']} verified (a link or the company's own domain ties "
             f"the board to the entry) and {c['nameOnly']} name only (the board's own name matches, nothing else "
             "to compare; each needs its own tick).",
             f"- {c['followUp']} listed for follow-up, none dropped.", "",
             "Every board was read live and lists at least one job. Titles are a sanity check only.", "",
             "## Proposed", "",
             "| Entry | Now | Proposed | Check | Jobs (design) | Sample design titles | Evidence |",
             "|---|---|---|---|---:|---|---|"]
    for p in report["proposals"]:
        evidence = list(p["evidence"])
        if p.get("sameBoardAs"):
            evidence.append("same board as " + ", ".join(p["sameBoardAs"]) + ": approve only one")
        if p.get("alsoSeen"):
            evidence.append("also seen: " + "; ".join(f"{o['method']} ({o['verdict']})" for o in p["alsoSeen"]))
        lines.append(f"| `{p['id']}` {md(p['company'])} | {p['currentMethod']} | {p['method']}: "
                     f"{md_link('board', p['sourceUrl'])} | {p['verdict']} ({p['via']}) | {p['jobCount']} "
                     f"({p['designJobs']}) | {md('; '.join(p['sampleTitles'])) or '—'} | "
                     f"{md(' · '.join(evidence))} |")
    if not report["proposals"]:
        lines.append("| — | | | | | | |")
    lines += ["", "## For follow-up", "",
              "Not proposed. Each stays as it is (web search or careers page) unless you change it by hand.", "",
              "| Entry | Now | Reason | Boards looked at |", "|---|---|---|---|"]
    for f in report["followUp"]:
        boards = "; ".join(f"{x['method']} {x['verdict']}: {x['why']}" for x in f["candidates"])
        if f.get("unreadableBoards"):
            boards = (boards + "; " if boards else "") + "not readable here: " + "; ".join(f["unreadableBoards"])
        if f.get("pageErrors"):
            boards = (boards + "; " if boards else "") + "careers page not read: " + "; ".join(
                f"{u} ({e})" for u, e in f["pageErrors"].items())
        lines.append(f"| `{f['id']}` {md(f['company'])} | {f['currentMethod']} | {md(f['reason'])} | "
                     f"{md(boards) or '—'} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="", help="comma-separated watchlist ids")
    ap.add_argument("--no-probe", action="store_true", help="don't guess slugs on Greenhouse, Lever, Ashby, SmartRecruiters")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    board = Board(root)
    only = {x.strip() for x in a.only.split(",") if x.strip()} or None
    report = discover(root, dt.datetime.now(board.tz), only, not a.no_probe, a.workers)
    out = root / "reports"
    out.mkdir(exist_ok=True)
    (out / "watchlist-proposals.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n",
                                                  encoding="utf-8")
    (out / "watchlist-proposals.md").write_text(to_markdown(report), encoding="utf-8")
    c = report["counts"]
    print(f"# {c['entries']} entries: {c['proposed']} proposed ({c['verified']} verified, {c['nameOnly']} name only), "
          f"{c['followUp']} for follow-up")
    return 0


if __name__ == "__main__":
    sys.exit(main())
