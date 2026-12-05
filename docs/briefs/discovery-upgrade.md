# Claude Code brief: Design Job Board discovery upgrade

Dec 5, 2026 · Joey Hartz

## Goal and context

Move most job discovery for the Design Job Board (`JoeyHartz/design-job-board-feed`) from Claude web searches to nightly scripts that read employers' public job feeds, and grow the watchlist using the Career-ops employer registry. **Do not change how jobs are vetted.** Every job must still pass `config/criteria.md`, be written up by the routine as `pending`, and be approved by Joey before it is published.

**Where things stand (Dec 5, 2026).** The watchlist has 471 active entries:

| Method | Entries | Who checks it |
| --- | --- | --- |
| ATS feeds (Workday 68, Greenhouse 35, Lever 13, BambooHR 5, SmartRecruiters 5, Ashby 3) | 129 | `collect_candidates.py`, every night |
| `page`, `board`, `justidjobs` | 43 | The Claude routine, every run |
| `search` | 299 | The Claude routine, 24 a day, so each one about every 12–13 weekdays |

**Reference project.** [career-ops](https://github.com/career-ops-hq/career-ops), commit `dab4bd1` (Dec 5, 2026). Its code is MIT-licensed. Its employer registry (`employers/boards/**/*.ndjson`, about 49,000 employer → ATS → board rows) is CC BY 4.0, and some rows come from third-party CC BY lists named in `employers/THIRD_PARTY_NOTICES.md`. Port its logic to Python using the standard library only, as the rest of this repo does. Never run its Node code inside this repo. Add a `NOTICE.md` that credits the MIT code and the CC BY data sources.

**Read before you start:** `README.md`, `ROUTINE.md`, `config/criteria.md`, `config/board.json`, `scripts/fetch_jobs.py` and `scripts/collect_candidates.py`, and `.github/scripts/approval_issue.js` (the pattern for approval issues).

## Vetting guardrails

All of this work changes where candidate jobs come from. None of it may change how a job is judged. Today every job passes five gates in this order:

1. **Title pre-filter** (`fetch_jobs.py` `matches()`): the title must contain a `jobKeywords` word and no `jobExcludeWords` word. This is the only gate that drops jobs automatically.
2. **Already-known check** (`known_keys()`): a job whose URL or requisition number matches any posting file, in any status (open, closed, hidden, rejected), is never shown again.
3. **Routine qualification:** Claude opens each job and applies `config/criteria.md` rules (a)–(f), then writes it with `status: "pending"`.
4. **Build validation:** schema checks, `blockedUrlHosts`, duplicate merge, `scopeFlags` warnings and the safety stop.
5. **Joey's approval:** ticks in the "Jobs waiting for approval" issue.

### Invariants

Each invariant below must hold after every work package. Each gets a test in `tests/test_guardrails.py`, written before any feature code.

| # | Invariant | How to enforce it |
| --- | --- | --- |
| G1 | `config/criteria.md`, steps 4–5 of `ROUTINE.md`, `approval`, `scopeFlags`, `jobKeywords`, `jobExcludeWords` and `blockedUrlHosts` in `config/board.json` are unchanged. | Test pins their SHA-256. Any change needs Joey's explicit sign-off in the PR. |
| G2 | Every source, old or new, sends its titles through the same `matches()` and the same `known_keys()`. No source gets its own looser or stricter title rule. | All providers return `row(...)` and are called only through one `run(method, url)` dispatcher. Test: each provider fixture runs through the dispatcher and is filtered identically. |
| G3 | No script creates or edits a posting file. Only the routine writes postings, and only as `pending`. | Test: running every script against the fixture repo leaves `postings/` unchanged. |
| G4 | No script changes a watchlist entry's `method`, `sourceUrl` or `status` except the approvals Action, and only from ticks by people in `approval.approvers`. | New scripts write proposals to `reports/` only. Test as G3 for `watchlist/`. |
| G5 | Every candidate carries the job's own URL, never an aggregator search page or a LinkedIn link. | Dispatcher drops rows whose URL host is in `blockedUrlHosts`. Built In rows carry the employer URL when the page gives one, else the Built In single-job page, per criteria (a). |
| G6 | No job description text is written to disk. | Unchanged rule. Fingerprints (WP7) store a 64-bit hash only. |
| G7 | Every candidate first listed since the last run is accounted for: added, or in `skipped` with a reason. | New routine check in `build_feed.py`, reported in section 4 of the log. This stops a bigger candidate list from being skimmed. |

### Two points that need care

- **Posting-age filter.** `criteria.md` has no age rule, and an old posting with a rolling deadline can still be open. A filter would drop jobs before vetting. Build it as a flag on the candidate (`"old": true` past N days), never as a filter, unless Joey first adds an age rule to `criteria.md`.
- **Candidate volume.** Converting hundreds of search entries at once would put every currently listed design job on the next day's report. Convert in approved batches (default 25 entries) so the routine's review stays within `maxNewPerRun` (30) and its time budget. G7 catches any shortfall.

## Work packages

### WP1. More ATS types

Add fetchers to `fetch_jobs.py` for the ATSes the registry covers that this repo can't read yet. Start with the largest in the registry: Workable, Recruitee, Teamtailor, Personio, JazzHR, Breezy, Pinpoint, Rippling, Phenom, SuccessFactors, iCIMS, Jobvite, Eightfold, Oracle Cloud. Port each from the matching career-ops `providers/<ats>.mjs`, including its paging and its "a partial read is a failed read" rules.

- Each new method goes into `watchlistMethods`, the `method` enum in `schema/watchlist.schema.json` and `routineChecks.fetchedMethods`.
- Where a list response carries descriptions, feed them to `suggest_skills` as now. Otherwise allow at most 15 detail calls per list per day, as for SmartRecruiters.
- Keep the existing pacing, retries and User-Agent. Respect each host's robots.txt.
- **Done when:** every fetcher has a recorded fixture test, passes G2 and G5, and `python3 scripts/fetch_jobs.py --method <ats> --url <board>` works for one live board per ATS.

### WP2. ATS discovery probe

New `scripts/discover_ats.py`, ported from career-ops `discover-ats.mjs`. For each active `search` and `page` entry it proposes a feed method.

1. **Registry lookup first.** Load a pinned snapshot of the career-ops registry (`data/registry/`, refreshed by hand with a script that records the commit). Match on normalized company name, and on `website` against the entry's `careersUrl` domain when both exist. An exact-name check on Dec 5 matched 77 of the 339 search and page entries.
2. **Live probe second.** For entries the registry doesn't match, try Greenhouse, Lever, Ashby and SmartRecruiters slugs built from the name, and Workday from any `myworkdayjobs.com` link in `careersUrl`.
3. **Verify every proposal.** The board must answer and list at least one job. The board's own company name or domain must agree with the entry. Name collisions are real: the registry has "AFL" on Phenom, and Duolingo on both Breezy and Greenhouse.
4. **Write proposals only:** `reports/watchlist-proposals.json` and `.md`, with entry id, proposed method and `sourceUrl`, match evidence, job count, and up to 5 design-titled jobs as a sanity check. Entries that don't resolve are listed for follow-up, never dropped.

**Done when:** a run against the real watchlist produces a proposals report and changes no file outside `reports/` (G4).

### WP3. "Watchlist changes to review" approval issue

Copy the pattern of the jobs and skills approval issues. One tick box per proposal (Approve, Reject, Decide later), plus "Approve all in this batch". Show at most 25 proposals at a time.

- On approval, the Action sets `method` and `sourceUrl`, keeps `careersUrl`, and adds a `statusHistory` line naming the approver and the evidence. Rejections go to `config/watchlist-rejected.json` so they aren't proposed again.
- Only `approval.approvers` can tick (G4). The next batch opens after the routine has run once on the last one.
- The rule in `ROUTINE.md` that the routine never changes a watchlist entry stays true.

### WP4. Import employers from the Career-ops registry

The registry holds about 49,000 boards, most of them not design employers. Importing them all would flood the candidate report and make the nightly run take hours. Import only employers that actually hire designers.

1. New `scripts/registry_sweep.py`, run by hand or monthly, never nightly. It reads every registry board once, with pacing and resume support (see career-ops `scan-ats-full.mjs`), and keeps boards with at least one title that passes `matches()`.
2. Rank the survivors by in-scope signal: titles with intern, co-op, junior, associate, entry or new grad, plus the program words in `criteria.md` scope lists. Use region as a tiebreaker, Chicago and the Midwest first.
3. Employers not already on the watchlist become **new-entry proposals** in the WP3 issue, with `programs` and `segment` suggested and a few sample titles. Nothing is added without a tick.

**Done when:** a sweep produces ranked proposals with sample titles, and a dry run against 500 boards finishes and resumes cleanly after an interruption.

### WP5. Feed new employers back in

`reports/employers.md` already lists "Found outside the watchlist" (2+ postings, no entry). Port career-ops `discover-new-companies.mjs`: send those employers through WP2 and put the results in the WP3 issue as new-entry proposals. Run it weekly in the maintenance Action.

### WP6. Built In Chicago as a feed

Port career-ops `providers/builtin.mjs` as method `builtin`, scoped to `builtinchicago.org` and its design/UX listings, plus an entry-level or internship filter if the site supports one in its URL.

- **Check first:** Built In's terms of use and robots.txt must allow this. If they don't, stop and report back; the routine keeps using web search for Built In.
- Candidates go through `matches()` like every other source. The routine still finds the employer's own posting and uses the Built In single-job page only when the employer page can't be read (criteria (a)).
- `source` is "Watchlist · Built In Chicago".

**Outcome (Dec 5, 2026): not built.** Built In's [Community Terms of Use](https://builtin.com/legal/community-terms-of-use) (May 23, 2025), which cover every Built In site including builtinchicago.org, forbid accessing or copying the site "through the use of bots, spiders, scrapers, web crawlers, indexing agents, or other automated devices or mechanisms" (section 3(f)). robots.txt also blocks the filtered listings (`/jobs*?f*`) and pages past 3 on builtinchicago.org, and `/jobs*chicago` on builtin.com. There is no `builtin` method; the routine keeps using web search for Built In. Instead, `discover_ats.py` now finds the employers' own job systems: it reads an entry's own careers page for links to a job system, never reads Built In, never takes a Built In link for the employer's site, and lists entries whose only link is on Built In for follow-up.

### WP7. Smaller improvements

- **Old-posting flag.** Add `"old": true` to candidates whose employer posting date is more than `thresholds.oldPostingDays` (default 90) ago. The routine opens these last. A flag only; see the guardrails.
- **Reopened roles.** A job whose URL matches a `closed` posting more than `thresholds.reopenAfterDays` (default 30) after `closedAt` shows up again, marked `"reopened": "<id>"`. The routine re-vets it and reopens that same file as `pending` instead of making a new one. Jobs in `hidden` status (rejected or hidden by Joey) never come back.
- **Agency reposts.** Port the 64-bit SimHash from career-ops `fingerprint-core.mjs`. Store only the hash, in `reports/candidates.json`. Flag a candidate whose description nearly matches another employer's within 90 days. A flag only.

### Routine and config updates (part of every package)

- `ROUTINE.md` step 2: add each new method, the `old` and `reopened` flags, and the G7 accounting rule.
- `routineChecks`: keep `searchEntriesPerRun` at 24. As search entries move to feeds, each remaining one comes round sooner.
- `README.md`: document each new method, script, report and the approval issue.

## Order of work and definition of done

Work on a branch and open one PR per step. Each PR must pass `tests/` and the guardrail tests, and must leave the live board's output unchanged until Joey merges it.

1. Guardrail tests G1–G7, plus the single `run()` dispatcher if `fetch_jobs.py` needs it. No behavior change.
2. WP1, new ATS types, so WP2 can propose them.
3. WP2 probe and WP3 approval issue together. First batch: the 77 exact registry matches, 25 at a time.
4. WP7 flags, before the candidate count grows.
5. WP4 registry sweep, then WP5 weekly loop.
6. WP6 Built In Chicago, after the terms check.

**Done means:**

- [ ] All guardrail tests pass, and `config/criteria.md` is byte-for-byte unchanged.
- [ ] Every new method has a fixture test and one live check recorded in the PR.
- [ ] Proposals reach the board only through ticks in the approval issue.
- [ ] The first three routine runs after each batch show G7 passing in the log.
- [ ] `README.md`, `ROUTINE.md` and `NOTICE.md` are updated.

**Stop and ask Joey** before changing anything in G1, before importing more than 25 watchlist entries in one batch, or if Built In's terms don't allow automated reading.
