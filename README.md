# Design Job Board

Open internships, co-ops and entry-level roles for industrial design, graphic design and UI/UX students. Updated each weekday.

The board, its process and its data are maintained by Joey Hartz. It is not an official publication of any institution.

**The site: [joeyhartz.github.io/design-job-board-feed](https://joeyhartz.github.io/design-job-board-feed/)**

- **Jobs** (the home page): every open job, with search, filters for program, type, industry, region and skill, and a link you can copy to share any filtered view.
- **Employers:** every employer the board has listed, with what and when they hire.
- **Trends → Skills:** which skills and tools employers ask for, by program and industry.
- **Trends → Timing:** when jobs are posted for each hiring cycle, and how long they stay up.
- **Trends → Pay:** what internships, co-ops and entry-level jobs say they pay, by program, industry and type.

**The published feed:**

- **[Browse the open jobs →](postings.md)** `postings.md` is the readable page: jobs closing soon, new this week, then every job by program and region, with a table of contents.
- **[Copy-and-paste list →](postings-copy.md)** `postings-copy.md` has every job as four lines (company, role title, location, link) in boxes with a copy button: new this week, one box per program, and all jobs.
- `postings.csv` and `postings.json` list the same open postings as data. Columns: Program, Title, Company, Type, Term, Location, Region, Pay, Apply by, Found, Note, Link.
- Listings are gathered automatically and can close without notice. Confirm details on the employer's site before applying.

This repo is the only source of data. Every posting and every watchlist entry is one small JSON file. A GitHub Action rebuilds the feed whenever a file changes, and once a day.

## The site

`scripts/build_site.py` builds the public site, and the **Publish site** Action (`.github/workflows/pages.yml`) publishes it with GitHub Pages after every feed build, daily maintenance run and skill approval. The pages are built fresh each time and are not saved in the repo. Only the built pages are published, nothing else from the repo.

- **Filters on Jobs** include the hiring cycle, who the job is open to (first-year students through graduates) and a box to hide jobs that say they don't sponsor work visas. A job that doesn't state a class year stays in the list, marked "Class year not stated".
- **Jobs** lists exactly the postings in `postings.json`, the published feed. Each job also shows its industry, its skills, and the board's own write-up of what the job involves and asks for, with a note that the employer's page is the authority. Pending, hidden and closed postings never appear.
- **Sharing a view.** The page address changes as you search and filter, so "Copy link to this view" gives a link that opens the same list, for example industrial design internships in the Chicago area that ask for Rhino.
- **Employers** has one entry per employer the board has listed a job for (open or closed): how many jobs, which programs and industries, which cycles they hire for, the months they posted in, how long their jobs stayed up, and the list of jobs. Divisions and brands are grouped under their parent through the `employer` field. It names only employers that have had a posting; the watchlist is not published.
- **Paging.** Jobs and Employers show 10 entries at a time, with page buttons at the bottom. The page number travels in the address like the filters, and changing a filter, the search or the sort goes back to page 1. The number per page is `site.pageSize` in `config/board.json`.
- **Trends** holds the charts, in tabs that share one Program and Industry choice. **Skills** is the first tab. **Timing** shows when each hiring cycle's jobs are posted, how long jobs stay up (by type, program and industry), what's open now, and a month-by-month grid for employers with three or more dated jobs.
- **Pay**, the third Trends tab, shows what postings say they pay: internships and co-ops per hour, entry-level jobs per year, each with a spread, a typical (median) figure by type, program and industry, and how often pay is stated at all. It uses `payDetail`. A figure is only converted within its own kind (a monthly stipend becomes an hourly rate at 40 hours a week; an hourly full-time wage becomes a yearly figure at 2,080 hours). Pay in other currencies and one-off stipends are left out of the comparisons, a typical figure needs at least 5 jobs, and nothing is ever shown by employer.
- **What timing figures leave out.** Jobs first seen on the days the board was imported (Oct 22–23, 2026) have no usable date, and closures made for housekeeping (LinkedIn links removed by rule, import clean-up) aren't jobs ending, so both are left out. The dates and reasons are in `site.timing` in `config/board.json`, along with the minimum counts: a typical time up needs 5 closed jobs, and an employer needs 3 dated jobs to appear in the grid. A job's date is the employer's `postedAt` when the board has it, and `firstSeen` otherwise; the Timing tab says how many of each.
- Every page is one self-contained file with no tracking and nothing loaded from outside, so "save page as" in a browser gives a working copy. Pages follow the reader's light or dark setting.
- The name, the line about who the board is for, the maintainer and the "suggest a job" link are in `name` and `site` in `config/board.json`. The menu is the `MENU` list at the top of `scripts/build_site.py`.
- To see the site before publishing, run `python3 scripts/build_site.py` and open `_site/index.html`.
- **Trends as data.** Each feed build also writes the numbers the three Trends tabs embed to `reports/skills-dashboard.json`, `reports/timing.json` and `reports/pay.json` (`scripts/trends_reports.py`) and commits them, so another site can show the same figures; the Careers & Industry website's Jobs › Trends reads them. They hold one anonymous row of numbers per counted posting, with the names those numbers point to and the pages' caveats: no posting ids, titles or links. A test checks they match what the pages embed.

It needs one setting, made once: **Settings → Pages → Build and deployment → Source: "GitHub Actions"**.

## What the folders mean

| Folder | What's in it |
|---|---|
| `postings/industrial-design/`, `graphic-design/`, `ui-ux/` | Live postings for one program |
| `postings/multi-program/` | Live postings open to two or more programs |
| `postings/_archive/<program>/` | Closed and hidden postings, kept for the record |
| `postings/_errors/` | Postings the build couldn't use (see "Fix an error") |
| `watchlist/<program>/`, `watchlist/multi-program/` | Companies and job boards the daily routine checks |
| `watchlist/_inactive/<program>/` | Watchlist entries that are switched off |
| `watchlist/_errors/` | Watchlist entries the build couldn't use |
| `data/registry/` | The pinned career-ops employer registry snapshot used by `scripts/discover_ats.py` and `scripts/registry_sweep.py` (see `NOTICE.md`); `data/cache/` holds the sweep's progress and is not committed |
| `reports/` | Written by the daily maintenance Action: `candidates.md` (new jobs from company job lists), `links.md` (open postings whose links look gone), `digest.md` (the weekly summary), `skills.md` (the weekly skills report) and `employers.md` (every employer and the whole watchlist); also `watchlist-proposals.md` and `new-employer-proposals.md` (proposals for the "Watchlist changes to review" issue) and `registry-sweep.md` (the last registry sweep). Each feed build writes `skills-dashboard.json`, `timing.json` and `pay.json`, the Trends pages' numbers |
| `logs/YYYY/MM/` | One Markdown log per build that changed something, and one per daily run |
| `config/board.json` | Programs, allowed values, feed columns, time zone and thresholds |
| `config/criteria.md` | What counts as a qualifying job |
| `config/skills.json` | The list of skills and tools the skills report looks for |
| `config/industries.json` | The industries a posting can be filed under, and the rules for choosing one |
| `config/skills-ignored.json` | Proposed skill names you rejected, so they aren't proposed again (created on the first rejection) |
| `ROUTINE.md` | Steps for the daily collection run |
| `.claude/skills/skills-demand-tracker/` | The Claude Code skill for upkeep of the site, skills and trends: what's built, the hard rules, and the upkeep tasks |
| `schema/` | The file formats, as JSON Schema |
| `scripts/` | `build_feed.py` (the build), `build_site.py` (the public site), `trends_reports.py` (the Trends pages' numbers as report files) and `list_index.py` (a one-line-per-file index) |
| `tests/` | Tests for the build, with sample files |

**You don't need to put a file in the right folder.** The build reads the fields and moves the file where it belongs. A file is named `<id>.json`, and the build fixes the name if it doesn't match `id`.

## Approving new jobs

Every job the routine finds starts as **`"pending"`**: it's checked and written up, but not published. You decide what goes on the board.

1. After each routine run, the **"Jobs waiting for approval"** GitHub issue lists every pending job with its program, level, term, location, pay, deadline, note and link. GitHub notifies you (the issue mentions you) when new jobs are added.
2. Tick **Approve** to publish a job, or **Reject** to keep it off the board for good. You can do this on github.com or in the GitHub phone app. To approve everything listed, tick **Approve all** at the top and tick **Reject** on any you don't want.
3. About a minute later the **Approvals** Action applies your ticks (approved → `"open"`, rejected → `"hidden"`, each with a dated history line naming you), starts **Build feed** to publish, and refreshes the list. Jobs you leave unticked stay in the list. When nothing is waiting, the issue closes itself.

Only the people listed in `approval.approvers` in `config/board.json` (and repo admins) can approve; ticks by anyone else are ignored. Pending jobs whose deadline passes are closed by the daily maintenance, and jobs waiting more than 7 days are flagged in the weekly digest. You can also approve by hand: change `"pending"` to `"open"` in the file. To turn approval off, set `approval.required` to `false`.

The jobs that were already published when approval was switched on (Nov 7, 2026) stayed published.

## Editing by hand

Edit files right on GitHub: open the file, click the pencil, change the value, and commit to `main`. The Action runs within a minute or two and updates the feed. Keep the JSON valid: quotes around text, commas between fields, no comma after the last field.

### Hide or close a job

Open the posting and change `"status"`:

- `"closed"` when the job is filled or gone. Also fill in `"closedAt"` (today, `YYYY-MM-DD`) and `"closedReason"` (a few words).
- `"hidden"` to keep it off the board for any other reason. The daily routine never touches hidden postings.

Then add a line to `statusHistory`, for example `{"date": "2026-11-06", "status": "closed", "reason": "filled"}`, and set `lastUpdated` to today. The build moves the file to `_archive/` and drops it from the feed. To bring a posting back, set `"status"` to `"open"`.

### Fix a job's details

Change the field, set `lastUpdated` to today, and commit. Allowed values:

- `programs`: any of `"ID"`, `"GD"`, `"UX"`, as a list, e.g. `["ID", "GD"]`.
- `level`: `"Internship"`, `"Co-op"` or `"Entry-level"`.
- `region`: `"Chicago area"`, `"Midwest"`, `"Remote"`, `"Elsewhere in US"` or `"International"`.
- `deadline`: `YYYY-MM-DD`, or `""` if there's none.
- `url`: must start with `http`.

### Fields that describe timing, pay and who can apply

These are optional on old postings and set by the routine on new ones. A wrong value is a warning in the build log, never an error.

| Field | What it holds |
|---|---|
| `postedAt` | The date the employer posted the job, when the page shows one. `firstSeen` is when the board found it. |
| `cycle` | The hiring cycle, from when the job starts: `"Summer 2027"`, `"Full-time"` or `"Rolling"`. `term` stays as the readable text. |
| `payDetail` | `pay` as numbers: `{"low": 20, "high": 25, "period": "hour", "currency": "USD"}`, when one clear rate is stated. |
| `employer` | The parent employer, when `company` is a division, brand or variant of one (company "Disney Consumer Products", employer "Disney"). |
| `eligibility` | `classStanding` (the earliest year that can apply), `workAuthorization` and `enrollment`. The allowed values are in `eligibility` in `config/board.json`. `not-stated` means the posting was read and doesn't say; a posting with no `eligibility` hasn't been looked at yet. |

`python3 scripts/derive_fields.py` shows which postings could get `cycle` and `payDetail` filled in from their `term` and `pay` text; `--write` adds them. It never changes a field that is already set. `python3 scripts/list_index.py employers` lists the employers and the company names under each.

**Closing dates.** The daily link check records the first day each open link looked gone (`goneSince` in `reports/links.json`). When the routine confirms the job is gone, it uses that date as `closedAt`, so "how long a job stayed up" isn't inflated by how long the routine took to get to it. The link check still never closes anything.

### Add a job by hand

Copy `tests/samples/posting.json` into `postings/`, rename it to a new id (lowercase words with hyphens, e.g. `acme-graphic-design-intern-summer-2027.json`), and fill in every field. Set `id` to the same name without `.json`. Set `firstSeen`, `lastUpdated` and `lastVerified` to today. Set `industry` to one id from `config/industries.json`. Write `facts` in your own words, never pasted posting text, and include `facts.requirements`: the software, skills and experience the job asks for. Set `skills` to the matching ids from `config/skills.json`, e.g. `["rhino", "figma"]`, or `[]` if none apply.

### Fix an error

When a file breaks a rule (a missing title, a misspelled region, a bad date or broken JSON), the build leaves it out of the feed and moves it to `_errors/`. If the JSON was readable, it also sets `"status": "error"`, saves the old status in `"previousStatus"`, and writes the reason in `"errorDetail"`. The Action opens a GitHub issue that links to the log.

To fix it, open the file in `_errors/`, correct the problem named in `errorDetail`, and commit. Leave `status`, `previousStatus` and `errorDetail` alone: on the next build, the file passes, gets its old status back, has the error fields cleared, and moves back into place. For a file that had broken JSON, fix the JSON and make sure `status` is right.

### Change a watchlist entry

Each entry has a `method` that tells the routine how to check it: a company job system with a public job list in `sourceUrl`, read by `scripts/fetch_jobs.py` (`greenhouse`, `lever`, `ashby`, `bamboohr`, `smartrecruiters`, `workday`, `workable`, `recruitee`, `breezy`, `rippling`, `personio`, `teamtailor`, `jazzhr`, `applicantpro`, `icims`, `jobvite`, `successfactors`, `phenom`, `oraclecloud` or `eightfold`; the `sourceUrl` format for each is in the table below; for Workday it is the careers site root such as `https://generalmotors.wd5.myworkdayjobs.com/Careers_GM`), `justidjobs` (the Just ID Jobs board, whose page carries its job data; read by `scripts/fetch_jobs.py`, keeping the levels named in the link; where the board's apply link is LinkedIn, the job's justidjobs.com page is listed instead), `page` (a careers page in `sourceUrl`), `board` (a job board with its own steps in `ROUTINE.md`), or `search` (a web search by company name).

- **Turn an entry off:** set `"status": "inactive"` and add a `statusHistory` line with the reason. The build moves it to `_inactive/`. Set `"active"` to turn it back on.
- **Change how it's checked:** edit `method`, `sourceUrl` or `careersUrl`.
- **Add a company:** copy `tests/samples/watchlist.json` into `watchlist/`, rename it, and fill it in.

The daily routine never adds, removes, renames or changes the status of watchlist entries. Only you do.

#### Job systems added from career-ops

These fourteen were ported from [career-ops](https://github.com/career-ops-hq/career-ops) (MIT, commit `dab4bd1`; see `NOTICE.md`). Each reads only the public list, checks the host's `robots.txt` first (a list it disallows is reported as an error and never read), and treats a list that stops before its end (a page failed, or fewer jobs came back than the list says it has) as a failed read, so the routine checks that entry itself.

| Method | `sourceUrl` | Descriptions for skills |
| --- | --- | --- |
| `workable` | `https://apply.workable.com/<account>` | in the list |
| `recruitee` | `https://<company>.recruitee.com` | in the list |
| `breezy` | `https://<company>.breezy.hr` | one call per job |
| `rippling` | `https://ats.rippling.com/<board>/jobs` | none |
| `personio` | `https://<company>.jobs.personio.de` (or `.com`) | in the list |
| `teamtailor` | `https://<company>.teamtailor.com` | in the list |
| `jazzhr` | `https://<company>.applytojob.com/apply` | one call per job |
| `applicantpro` | `https://<company>.applicantpro.com/jobs/` | one call per job |
| `icims` | `https://careers-<company>.icims.com/jobs/search?ss=1` | one call per job |
| `jobvite` | `https://jobs.jobvite.com/<company>` | in the list |
| `successfactors` | the employer's SuccessFactors career site, e.g. `https://jobs.<company>.com` | one call per job |
| `phenom` | the employer's Phenom career site with its country and language, e.g. `https://careers.<company>.com/us/en` | one call per job |
| `oraclecloud` | `https://<pod>.fa.<region>.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1` | none |
| `eightfold` | `https://<company>.eightfold.ai/careers?domain=<company>.com` | one call per job |

"One call per job" means at most 15 extra requests per list per day, as for SmartRecruiters. Workday and Eightfold are searched for "design", "intern" and "co-op" (up to 100 results each) instead of read whole; every other list is read whole. Workday sites screen out requests that come without a browser session, so each Workday site is read in one cookie session opened on its careers page, with the headers that page sends; a request refused with "too many requests" (HTTP 429) or a server error is tried again after 2, 4, 6, 8 and 10 seconds before the list counts as failed. Some nights the screen refuses nearly everything: once 4 requests in a row have been refused through every try, the run's remaining Workday lists fail at once with "skipped: Workday refused the last 4 requests in a row this run", not one by one through every retry.

Not supported, by their own `robots.txt`: **Pinpoint** (every tenant site disallows all paths) and SuccessFactors **Career Site Builder** sites (their job API under `/services/` is disallowed; the older tile list on most SuccessFactors sites is allowed and is what `successfactors` reads). Those employers stay `page` or `search` entries.

#### Moving search entries to job lists (watchlist proposals)

Most watchlist companies are still checked by a web search. Many of them post their jobs on a job system the maintenance Action can read every night. Two pieces find those and let you switch them over in batches. Nothing changes without your tick.

1. **`scripts/discover_ats.py` proposes.** For every active `search` and `page` entry it looks for a job list in four places, in order: links already on record (the entry's `careersUrl` and its postings' links), the pinned [career-ops employer registry](NOTICE.md) in `data/registry/`, then, only if those give nothing usable, the employer's own careers page (its `careersUrl`, and a `page` entry's `sourceUrl`, when on the employer's site; one read each, robots.txt respected), whose links to a job system count as a link on record, and last a guess at the company's Greenhouse, Lever, Ashby and SmartRecruiters address. Built In (builtin.com, builtinchicago.org and its other city sites) is never read, because its terms of use forbid bots and scrapers, and a Built In link never counts as the employer's site; an entry whose only link is on Built In is listed for follow-up, asking for the employer's own careers link. It reads each board it finds and checks that the board really is that company, because names collide. A board is:
   - **verified** when a link on record points at it, or a domain the board gives (its own site, its jobs' links, the registry's website) is one the entry uses;
   - **name only** when just the board's own name matches and there is no domain to compare. These are shown but need their own tick;
   - **not proposed** when the board names a different company or a different domain, lists no jobs, or nothing but the registry's name or a guessed address ties it to the company. Those entries are listed for follow-up with the reason, never dropped.
   It writes `reports/watchlist-proposals.md` (and `.json`): each proposal with its evidence, how many jobs the board lists and up to five design titles. It writes nothing else.
2. **The "Watchlist changes to review" issue approves.** Run the **Watchlist approvals** Action by hand (tick *rediscover* to run step 1 first) to open it. It shows up to 25 proposals at a time, verified first, each with **Approve**, **Reject** and **Decide later**, plus **Approve all verified**. Tick what you want, then **Apply my choices**. About a minute later the Action switches each approved entry's `method` and `sourceUrl` (its `careersUrl` is kept, and a `statusHistory` line names you and the evidence), puts rejected boards in `config/watchlist-rejected.json` so they aren't proposed again, moves "Decide later" ones to the back of the queue (`config/watchlist-deferred.json`), and starts **Build feed**. Only the method and address saved in the proposals file are used; the issue text only says which ones you ticked.
3. **One batch at a time.** After an approval, the issue waits until the daily routine has run once (a collection log timed after the approval; the log's name carries its time, and each approval records its own), so the routine reviews every job on the new lists before more are added. Then run the Action again for the next batch. The routine itself still never changes a watchlist entry.

#### Adding new employers (registry sweep and the weekly loop)

The same issue also proposes **new employers**: companies that aren't on the watchlist yet. They come from two places, both written by `scripts/new_entries.py` to `reports/new-employer-proposals.md` (and `.json`):

- **`scripts/registry_sweep.py`, by hand, about monthly; never nightly.** It reads every board in the registry that this repo can read once, through the same title filter as every other source, and ranks the boards with design titles: titles naming an entry level (intern, co-op, junior, associate, entry, new grad) first, then titles using the program words of the scope lists in `config/criteria.md`, with Chicago and then the Midwest as the tiebreaker. A board with an entry-level design title and a program word becomes a proposal, with `programs` and `segment` suggested and sample titles; the rest are listed in `reports/registry-sweep.md`, never dropped. Boards already on the watchlist, proposed or rejected are skipped, and boards on job systems this repo can't read are counted, not fetched.
  - **Pacing.** Requests are grouped by vendor (greenhouse.io, myworkdayjobs.com, …): at most 3 boards in flight and a quarter of a second between requests per vendor, about 4 requests a second at most, with vendors running side by side. A vendor that answers "too many requests" (HTTP 429) for 8 boards in a row is paused for the rest of the run.
  - **Resume.** Progress is saved board by board in `data/cache/registry-sweep-state.jsonl` (not committed). Ctrl-C finishes the boards in flight and stops; `--resume` carries on where it left off, `--resume --retry-failed` also re-reads boards that failed with a 429, a server error or a network error, and `--fresh` starts again. A full sweep reads about 41,000 boards and should take 1.5–3 hours on an ordinary connection.
  - `python3 scripts/registry_sweep.py --dry-run --limit 500` reads a sample and writes the report only.
- **`scripts/discover_new_employers.py`, every Monday in Daily maintenance.** It takes "Found outside the watchlist" from the employers list (two or more postings, no entry), sends each through the discovery probe above (same identity check), and proposes it on the job list found, or as a `search` entry when none is. It replaces last week's proposals of its own, refreshes the issue, and never touches the sweep's.

In the issue, feed changes come first and new employers follow in ranked order, 25 proposals in all per batch. A new employer is never included in **Approve all verified**: each needs its own tick, and the batch header says how many design-titled jobs the new employers would add to the next night's candidates. Approving one writes a new active entry with the proposed method, address, programs and segment (edit the file afterwards if a suggestion is wrong) and a `statusHistory` line naming you and the evidence. A proposal whose board calls itself by another name is marked "check the name". Rejecting one records its board in `config/watchlist-rejected.json`, so neither script proposes it again.

Only people in `approval.approvers` (and repo admins) can apply ticks. To refresh the registry snapshot, check out career-ops at the commit you want and run `python3 scripts/refresh_registry.py --source <checkout>`; it records the commit in `data/registry/SOURCE.json`.

## How the build works

`scripts/build_feed.py` uses the Python standard library only. It runs in this order:

1. **Validate** every file. Errors go to `_errors/` (see above). Warnings are logged but still published: possible duplicates, stale postings, a filename that doesn't match `id` (fixed automatically), a `skills` id that isn't in `config/skills.json`, and, for new postings only, blank pay or term, missing `facts.requirements`, `skills` or `industry`, and **possible off-scope** hints. A problem with `skills` is only ever a warning: it can't keep a job out of the feed. Blank pay or term on older postings is shown as one count, not a row each.
2. **Sort** files into the folder their fields call for, using `git mv` so history is kept.
3. **Find duplicates:** same id, same job URL, or same company + title + term. A shared general careers page only counts when the titles also match. Duplicates are merged into one feed entry with the programs combined; the most recently committed file wins, and fields that disagree are logged. No file is edited or deleted.
4. **Build the feed:** postings with status `open`, whose deadline is empty or today or later, and that aren't stale. Dates use Chicago time. Newest `firstSeen` first, then company. A posting is **stale** when its link is on linkedin.com, it has no deadline, and more than 60 days have passed since the later of `firstSeen` and `lastUpdated`. It stays open in its folder but leaves the feed.
5. **Safety stop:** if more than 20% of the previous feed would disappear for any reason other than a passed deadline or the stale rule, the build writes no feed files and moves nothing, writes the log, and fails. The Action opens an issue. After checking the log, a person can override it from the Actions tab: run **Build feed** by hand with **force** ticked.
6. **Write** `postings.csv`, `postings.json`, the public page `postings.md` (from `scripts/feed_markdown.py`; its title and text are in `feed.markdown` in `config/board.json`) and the log.

**Possible off-scope hints** flag a new posting for a quick look by hand, never removing it: the link mentions engineering but the title doesn't, the title says senior, lead, manager, director, principal, head of or staff ("art director" is allowed), or the pay or note says unpaid. The word lists are in `scopeFlags` in `config/board.json`.

**Routine checks.** On a daily collection run, the build compares what the routine reported in `run/pending.json` with the files and lists each check as pass or FAIL in section 4 of the log: every feed, page and board entry and the day's 24 search entries were reported; `lastChecked` changed only on entries reported as checked; 14–18 general searches ran; the weekday matches the Chicago date; new postings use the exact "Watchlist · <name>" source label; at least 20 old postings were re-checked, with results that match the files; and every job in `reports/candidates.json` first listed since the routine's last run (the newest collection log before today) was added, is in `skipped` with a reason, or is mapped to the posting made from it in `fromCandidates`. A `reopened` candidate counts as added only once its posting is back in `pending`. That last check keeps a long candidate list from being skimmed. One more check fails if a closed posting went straight back to `open` without approval.

**Helpers.** When the session lets it, the routine hands its two biggest batches of separate lookups, the watchlist searches and the re-checks, to helper agents that run side by side in batches of about eight. Helpers only read and report: the routine itself writes every file, opens every job before adding it and every posting before closing it. If no helper tool is available it does everything itself, as before. The daily log says which happened, under the routine checks ("Helpers: used…" or "Helpers: not used…"). The rules are in the "Helpers" section of `ROUTINE.md`.

**Re-checks.** Each run the routine re-opens the 25 open postings it has gone longest without trying (LinkedIn links are skipped, since they can't be read), closes the ones that are gone and updates `lastVerified` on the rest. When a page can't be read (some sites refuse automated visits), it records the date in `lastCheckFailed` and changes nothing else; that moves the posting to the back of the queue, so the same unreadable pages don't use up the day's slots. `list_index.py recheck` says how many postings couldn't be read on their last attempt. While it has a posting open, it also fills in `facts.requirements` and `skills` if they're missing, so older postings gain skill tags over a few weeks. It never rewrites ones that are already there. That covers the board about every two to three weeks. Section 3 of the log lists them. Postings closed this way count toward the safety stop, so a bad run can't empty the feed.

Program labels in the feed: both ID and GD → "ID + GD" (even if UX is also listed); one program → "Industrial Design", "Graphic Design" or "UI/UX & Digital Product"; ID + UX or GD + UX → the label of the first program listed.

### The Action

`.github/workflows/build-feed.yml` runs on every push that changes `postings/`, `watchlist/`, `config/` or `scripts/`, when started by hand, and daily at 16:05 UTC. It runs the tests, builds, and commits the results with `[skip ci]`. On a failed build, a safety stop or any file error, it opens an issue labeled `build-problem`, or comments on the one already open, with a link to the log.

### Daily maintenance (no Claude needed)

`.github/workflows/maintenance.yml` runs every day at 8:10 PM Chicago time, the evening before the 7:35 AM routine. A Claude Code scheduled task, "Daily maintenance start", starts it then by dispatching the workflow with `task` set to `daily` (`gh api -X POST repos/JoeyHartz/design-job-board-feed/actions/workflows/maintenance.yml/dispatches -f ref=main -f 'inputs[task]=daily'`); the workflow has no GitHub schedule for the daily run, because GitHub started its scheduled runs anywhere from one to 22 hours late (late November to December 2026), while a dispatched run starts within seconds. To run it by hand, use **Run workflow** on the Actions tab with `daily`. The Monday digest and skills report keep their GitHub schedule (`17 13 * * 1`), since nothing waits on them. The routine treats its reports as current if they were generated within the last 16 hours, so an evening run counts and a run from the previous afternoon doesn't. What it does:

1. **Closes postings whose deadline has passed** (`scripts/close_expired.py`), with `closedReason` "deadline passed (date)". Hidden postings are never touched.
2. **Collects candidate jobs** (`scripts/collect_candidates.py`): reads every watchlist entry that has a public job list and writes `reports/candidates.md` (and `.json`): design-titled jobs not yet on the board, with the date each was first listed. The routine reviews these instead of fetching the lists itself. Workday lists that fail are read once more, one at a time, after a 30-second pause at the end of the run (marked `"secondTry": true`), with the count of refusals in a row cleared so Workday gets a fresh chance; one that still fails is reported as failed, and the routine reads it itself. Where the job system gives the job's description, each job also gets `suggestedSkills`: ids from `config/skills.json` matched in the description, which the routine checks and copies into the posting's `skills`. The description is read in memory only and never saved. Greenhouse, Lever, Ashby, Workable, Recruitee, Personio, Teamtailor and Jobvite send descriptions with the list; SmartRecruiters, BambooHR and the systems marked "one call per job" in the table above need one extra request per job, so each new job is read once, at most 15 per job list per day; Just ID Jobs supplies its own skill tags; Workday, Rippling and Oracle Cloud jobs get none.

   Some candidates carry a **flag**. Flags only mark a job for the routine and never remove it; every flagged job is still reviewed and accounted for:
   - `"old": true`: the employer's own posting date is more than `thresholds.oldPostingDays` (90) days ago. Only a real date counts (Workday's "Posted 30+ Days Ago" never does). The routine reviews these last. `config/criteria.md` has no age rule, so age is never a reason to skip a job.
   - `"reopened": "<posting id>"`: the job matches a posting that was closed more than `thresholds.reopenAfterDays` (30) days ago (by link or requisition number), so it is shown again instead of being hidden as already known. The routine re-vets it and reopens that same file as `pending`, for approval again. Postings in `hidden` status (rejected or hidden by Joey) never come back.
   - `"possibleRepost"`: the job's description nearly matches one at another employer seen in the last `thresholds.repostWindowDays` (90) days, often an agency reposting an employer's job. It names the other job's company and link. Each job with a readable description of at least 200 characters gets a `fingerprint`: a 64-bit SimHash (`scripts/fingerprint.py`, ported from career-ops, MIT) whose similarity of `thresholds.repostSimilarity` (0.92, at most 5 of 64 bits apart) or more counts as a match. `reports/candidates.json` keeps a `fingerprints` list (hash, watchlist entry, company, link and the date last seen) for the window, so a job already added to the board can still be matched. Only the hash is stored, never the description.
3. **Checks links** (`scripts/check_links.py`): opens every open posting's link (LinkedIn skipped) and writes `reports/links.md` (and `.json`) listing the ones that look gone. It never closes anything: the routine confirms each one first, because some sites answer scripts differently.
4. **Rebuilds the feed** and commits.

Every Monday it also opens a **weekly digest** issue (label `weekly-digest`; GitHub emails you when it opens, if you watch the repo): jobs added by program, jobs closed, jobs closing in the next 14 days, the latest link check and candidate counts, and any daily runs whose routine checks failed. Last week's digest issue is closed automatically.

Every Monday it also updates the **skills report** (see below) and proposes **new employers** found outside the watchlist (task `employers` runs just that; see "Adding new employers" above).

You can run it by hand from the **Actions** tab: **Daily maintenance** → **Run workflow**, choosing `daily`, `digest`, `both` (daily and digest), `skills` or `all`. If it fails, it opens or comments on the `build-problem` issue.

### Skills report

**[`reports/skills.md`](reports/skills.md)** shows which skills and tools employers ask for in the board's postings: the top skills overall, the top ten for each program (ID, GD, UX), totals for each category, and a month-by-month table. `reports/skills.json` has the same counts as data. It's meant for faculty and curriculum committees.

`scripts/skills_report.py` writes it every Monday in the Daily maintenance Action (or run the Action by hand with task `skills`). A posting's skills come from two places, counted together: its **skill tags** (the `skills` list, which the daily routine fills in by reading the posting) and **keyword matches** (the words listed in `config/skills.json`, looked for in the posting's title, note and `facts`). The report itself uses no AI, so the same posting files always give the same report, and its top table shows how many postings have tags, keyword matches or both. It counts open and closed postings, leaves out pending and hidden ones, counts a skill once per posting, and counts a posting open to two programs toward both. It never changes a posting.

#### Industries

Every posting has an `industry`: one id from `config/industries.json`, such as `transportation` or `design-studios-agencies`. The routine sets it for each new job, and the build warns (never blocks) if it is missing on a new posting or isn't on the list. The report has a **By industry** table, and the dashboard has an **Industry** filter beside Program.

Two rules decide the close calls, and they are in the config file for the routine to follow:

- **Go by what the job designs, when that's clear**, otherwise by what the employer makes or does. A furniture designer at a home retailer is furniture; a marketing designer there is retail. A UX designer working on a company's website is software and digital.
- **A job at a design consultancy or agency is always "Design studios and agencies"**, whatever its clients make.

To change a posting's industry, edit the `industry` line in its file. `python3 scripts/list_index.py postings` lists every posting with its industry, and `python3 scripts/list_index.py industries` prints the ids. To add, rename or merge industries, edit `config/industries.json` and then update the postings that used the old id; an id that is no longer on the list counts as "no industry" in the report until it is fixed.

Most industries have fewer than 20 postings with written-up requirements, so for now they show counts without percentages.

#### On the site

The same report is the **Trends → Skills** page of the public site (see "The site" below): coverage at the top, the most asked-for skills (for all programs or one, all industries or one, and all kinds of skill or one), the kinds of skill, a month-by-month line chart for up to four skills you choose, a table of every number, and the proposed skills. Hover or tab over a bar or the line chart for exact counts. To change how the page looks, edit the template `scripts/skills_dashboard.html`.

Two things to keep in mind when reading it:

- **Coverage.** The board never stores original posting text, so the report can only see what was written up or tagged. The top of the report shows how many postings have written-up requirements and how many have skill tags. Skills are undercounted wherever they weren't recorded. New postings get both; older open postings get them as they're re-checked; closed and LinkedIn postings stay as they are.
- **Small samples.** A group with fewer than 20 postings is marked "small sample" and shows a count but no percentage.

#### Adding skills as new ones appear

New tools turn up all the time, so the list in `config/skills.json` needs to grow. Nothing is ever added without you: the routine can only propose a skill, and it reaches the list when you tick a box (or edit the file by hand). This is how it works:

1. **The routine flags them, with a suggested category.** (Suggested skills from job descriptions only ever use ids already in the list, so they can't surface a new tool; the routine's own reading does.) When a posting asks for a skill or tool that has no id, the routine names it in `facts.requirements` and adds it to a `newSkills` list on the posting, e.g. `["Grasshopper"]`. Next to it, it writes which kind of skill it thinks each is: `"newSkillCategories": {"Grasshopper": "Software"}`. That is only a suggestion for you.
2. **The report collects them.** Every Monday the **Proposed skills** section of `reports/skills.md` lists those names with the number of postings asking for each. Below it, **Unmatched terms** is a second net: frequent capitalized words in the requirements that no skill matches, including ones nobody flagged.
3. **The "Skills to review" issue lists them.** It is refreshed after every feed build and every Daily maintenance run, so new proposals show up within minutes of the routine finishing. Each proposed skill shows how many postings ask for it, in which programs, and links to up to five of them. GitHub notifies you (the issue mentions you) when a skill reaches two postings; the number is `skillApproval.notifyAtPostings` in `config/board.json`. The Monday digest also points to the issue.
4. **You tick one box per skill, for as many skills as you like.** When the routine suggested a category, the skill shows just two boxes, "Add ... as Software (suggested)" and Reject; the other categories are folded under "Add it as another kind of skill". Without a suggestion, all five categories are listed: tick the box for the kind of skill it is. Tick **Reject** to stop a name being proposed again (company names, degrees, things that aren't skills). Leave a skill unticked to decide later. A good rule: add a skill once two or more postings ask for it.
5. **Tick "Apply my choices" when you're done** (the box is at the top and the bottom of the list). Nothing changes until you do, so you can go through the whole list in one sitting, or come back later: boxes you've ticked are kept when the list refreshes. The Skill approvals Action then applies everything you ticked together, about a minute later. An added skill becomes a new entry at the end of `config/skills.json`: its id and match word come from the name, and its programs from the postings that asked for it. A one-word name of five letters or fewer ("Zed", "NX") is set to match only with exactly those capitals, so it can't match ordinary words. A rejected name goes into `config/skills-ignored.json`; delete it from that file to let it be proposed again. The Action then rewrites the skills report and the dashboard, and refreshes the issue. Only the people in `approval.approvers` (and repo admins) can do this, the same as for jobs.
6. **Old postings catch up on their own.** Because the tool is named in each posting's requirements, the next report counts every earlier posting that mentions it. The Action also adds the new id to the `skills` list of every tagged posting that proposed the skill, so those count even when their requirements text doesn't name it. The name then drops off the proposed list, and the routine tags new postings with the new id.

An entry added from the issue is deliberately simple. **To add a skill yourself, or to give one more spellings or exclusions,** edit `config/skills.json` by hand. Copy an existing entry and fill in:

- `id`: lowercase words with hyphens, used nowhere else in the file. Don't rename or remove an id once postings are tagged with it; the build would warn that those tags are unknown.
- `name`: how it appears in the report.
- `category`: one of the five names in `categories` at the top of the file.
- `programs`: the programs it mostly applies to (for reference; it doesn't change the counts).
- `match`: the words or phrases that count, in lowercase. They match whole words only and ignore capitals, so `"figma"` matches "Figma" but not a longer word that contains it. A space also matches a hyphen.
- `matchCase` (optional): words that only count with exactly these capitals, for names that are also ordinary words ("Unity", "NX").
- `exclude` (optional): phrases that contain a match word but mean something else, e.g. "technical drawing" for hand sketching.
- `skipTitle` (optional): `true` when the word is also a job title ("Illustrator").
- `softwareList` (optional): a name that only counts next to another software name in a list. This is how "Figma or Sketch" counts as the Sketch app while "sketch concepts" counts as hand sketching.

Then run the tests and `python3 scripts/skills_report.py` (or the Action with task `skills`) to see the result. `python3 scripts/skills_report.py --unmatched` prints just the unmatched terms.

### Employer and watchlist list

**[`reports/employers.md`](reports/employers.md)** is the fuller employer list, for you: it is kept in the repo and is not published on the site. `reports/employers.csv` has the same rows for a spreadsheet. `scripts/employers_report.py` rewrites both every Monday with the skills report (or run the Action with task `skills`).

- **Employers with postings:** every employer the board has listed, whether it is on the watchlist, how many jobs (open and total), programs, industries, the cycles it hires for, the months it posted in, how long its jobs stayed up, and when its last new job appeared.
- **On the watchlist, no qualifying posting yet:** companies the routine checks that haven't produced a posting the board kept, with how each is checked, when it was last checked and its careers page.
- **Job boards on the watchlist:** how many postings and employers each board has led to.
- **Found outside the watchlist:** employers with two or more postings and no watchlist entry of their own. These are the candidates for adding to the watchlist.

A watchlist entry is tied to an employer when the names match (ignoring capitals, punctuation, a trailing bracket and words like "Inc." or "Group"), or when every posting whose `source` names that entry belongs to one employer. A company listed under a different name on the watchlist than on its postings will show up in both the "no posting yet" and the "outside the watchlist" tables; that is the sign to rename one of them.

### Run it yourself

```bash
python3 -m unittest discover -s tests -v
```

```bash
python3 scripts/build_feed.py --dry-run
```

```bash
python3 scripts/list_index.py
```

`python3 scripts/fetch_jobs.py <watchlist id>` prints the design-titled jobs in that entry's job list (`--all` for every job).

`list_index.py` also takes `postings`, `watchlist`, `searches` (the 24 search entries due today), `recheck` (the postings due for a re-check today, and which still need requirements or skills filled in) or `skills` (the skill ids).

### Guardrail tests

`tests/test_guardrails.py` holds the rules that keep the way jobs are found separate from the way they are judged (see `docs/briefs/discovery-upgrade.md`). They run with every other test, offline, against recorded job lists in `tests/samples/guardrails/`.

- **G1:** `config/criteria.md`, steps 4–5 of `ROUTINE.md`, and `approval`, `scopeFlags`, `jobKeywords`, `jobExcludeWords` and `blockedUrlHosts` in `config/board.json` are pinned by SHA-256. A change to any of them fails the tests until the pinned hash is updated, and that needs Joey's explicit sign-off in the PR.
- **G2:** every job list is read through `fetch_jobs.run()`, so every source gets the same title filter (`matches()`) and the same already-on-the-board check (`known_keys()`).
- **G3, G4:** the discovery and report scripts never change `postings/` or `watchlist/` (`discover_ats.py`, `discover_new_employers.py` and `registry_sweep.py` write only to `reports/`, plus the sweep's progress file in `data/cache/`); `watchlist_approvals.py`, which applies your ticks, is the one script that changes a watchlist entry's method and address or adds a new employer's entry, and its workflow checks the approver. Scripts that do so by design (the build, closing expired jobs, applying approvals) are listed by name in the test, and every new script must be added to one list or the other.
- **G5:** `run()` drops any job whose link is on a `blockedUrlHosts` host, for every source.
- **G6:** no job description text reaches a file or the output.
- **G7:** the routine check above, that every new candidate is accounted for.

## Reading a log

Logs are in `logs/YYYY/MM/`, named like `2026-11-06_0742-CT_collection.md`. The last word is the kind of run: `collection` (the daily routine), `daily` (the Action's daily rebuild), `edit` (a rebuild after someone changed a file) or `import` (the first import). Each log has seven sections:

1. **Summary:** counts of added, changed, closed, errors, warnings, stale, jobs in the feed and watchlist failures, plus anything that left the feed unexpectedly.
2. **New jobs:** with source and link.
3. **Changes to existing jobs:** field, old value, new value, then the postings re-checked that day and the result for each.
4. **Errors and warnings:** the routine checks (on collection runs), then file, problem and fix, plus files that were moved and any merged duplicates.
5. **Watchlist:** entries checked, and each failure with the exact error and a guessed cause.
6. **Skipped candidates:** roles the routine rejected and why, and the searches it ran.
7. **All current jobs:** first the postings in the feed that close in the next 14 days, by deadline (handy to pass on to students); then every posting that isn't archived, and whether it's in the feed.

## Adapting this for another board

Everything specific to this board is in `config/`:

1. Fork or copy the repo and delete the files in `postings/`, `watchlist/` and `logs/` (keep the `.gitkeep` files).
2. Edit `config/board.json`: the programs (code, label, folder), any combined labels, the allowed levels and regions, the feed columns, the time zone, the thresholds (stale days, stale hosts, safety-stop share, closing-soon days, re-checks per run), the off-scope word lists (`scopeFlags`) and the routine checks (`routineChecks`). Make the folders for any new programs.
3. Rewrite `config/criteria.md` for the new field, and update the searches and job boards in `ROUTINE.md`.
4. Update the allowed values in `schema/` to match.
5. Run the tests, add your first postings, and push. The Action builds the feed.
