---
name: "skills-demand-tracker"
description: "Maintain or extend the Design Job Board in the JoeyHartz/design-job-board-feed repo: the public site (Jobs, Employers, and Trends with Skills, Timing and Pay), the skills taxonomy and industries, posting fields for skills, timing, pay and eligibility, intake suggestions and the Skills to review approval issue."
---

# Design Job Board: site, skills and trends

**Repo:** `JoeyHartz/design-job-board-feed`
**Owner:** Joey Hartz. The board, its process and its data are his own. It supplies tools he uses in his work, but it does not belong to, and is not published by, any school or university.

## How to use this skill

1. Confirm you're in a clone of `JoeyHartz/design-job-board-feed`. If not, stop and ask Joey which folder to use.
2. The build is finished. The skills report, tagging, intake suggestions, the skill approval issue, industries and the public site were merged on Nov 29 and 30, 2026 (pull requests 18 to 42). Don't rebuild any of it. Check that `scripts/skills_report.py`, `scripts/skill_approvals.py`, `scripts/build_site.py`, `scripts/derive_fields.py` and `scripts/employers_report.py` exist on `main`; if one is missing, tell Joey before doing anything else.
3. Work out what Joey is asking for. Most requests are now upkeep: tuning the taxonomy, checking a report, checking that the routine is filling in fields, or changing a page of the site. See "Upkeep tasks".
4. Do each change on a branch and open a pull request. Merge only when Joey says to.
5. Read "Hard rules" before changing anything.

## Goal

A public site, the **Design Job Board**, at `https://joeyhartz.github.io/design-job-board-feed/`, for industrial design, graphic design and UI/UX students:

- **Jobs** (home): every open posting, with search, filters and shareable links.
- **Employers:** one entry per employer the board has listed a job for.
- **Trends**, in three tabs that share a Program and Industry choice: **Skills** (which skills and tools employers ask for), **Timing** (when jobs are posted and how long they stay up) and **Pay** (what postings say they pay).

Everything that counts runs in GitHub Actions on the Python standard library with no AI, so the same repo files always produce the same pages and reports. Claude's only part is in the weekday routine: reading each posting once and saving what it found in the posting file.

## Read this first

- `README.md`, sections "The site", "Skills report", "Fields that describe timing, pay and who can apply" and "Adding skills as new ones appear"
- `ROUTINE.md` steps 1, 5 and 6, and `config/criteria.md` field rules
- `config/skills.json`, `config/industries.json` and `schema/posting.schema.json`
- `scripts/skills_report.py` (the `Matcher` class), `scripts/skill_approvals.py`, `scripts/collect_candidates.py`
- `scripts/build_site.py` and the page templates beside it (`site_jobs.html`, `site_employers.html`, `site_timing.html`, `site_pay.html`, `skills_dashboard.html`), and `scripts/derive_fields.py`
- `tests/test_skills_report.py`, `tests/test_skill_approvals.py`, `tests/test_build_site.py`, `tests/test_derive_fields.py`, and `SkillsFieldTests` in `tests/test_build_feed.py`

Reuse the helpers in `scripts/build_feed.py` (`Board`, `dump_json`, `md`, `md_link`, `parse_date`) rather than writing new ones.

## Hard rules

1. **It is Joey's board, not an institution's.** The name is "Design Job Board". Never name a school or university on the site, in `config/board.json`, in `README.md` or in the feed page text. The footer says "Maintained by Joey Hartz. Not an official publication of any institution." No email address goes on the site; the contact route is the repo's issues page. There is no licence file; adding one is Joey's decision.
2. **No copied posting text gets committed.** Job descriptions are read in memory, turned into fields, and thrown away. Never write description text to a file, log or report. `facts` are always in the routine's own words.
3. **Standard library only.** The repo has no `requirements.txt`; don't add one.
4. **Same input, same output.** No AI calls, no randomness and stable sort orders in any script.
5. **Who may change `config/skills.json`:**
   - Joey, by hand.
   - `scripts/skill_approvals.py`, and only for a skill an approver ticked in the "Skills to review" issue. It appends entries at the end and never rewrites existing ones.
   - Claude in a session, when Joey asks for a specific change, on a branch and pull request.
   - Nothing else. The routine never edits it, and no other script may.
6. **Field problems never block the feed.** A bad `skills`, `newSkills`, `industry`, `cycle`, `payDetail`, `postedAt`, `employer` or `eligibility` value is a build warning, never an error.
7. **Don't rename or remove a skill id or an industry id** once postings use it, without re-tagging those postings.
8. **Scripts don't write posting fields or close jobs.** Only the routine (and Joey) writes them. The exceptions already in the repo are deadline closing, approvals, and `derive_fields.py --write`, which only adds a missing `cycle` or `payDetail` as a single line. A one-off pass by Claude over many postings is fine when Joey asks for it, as a pull request he reviews; make each change one added line and alter nothing else.
9. **Site pages are self-contained and private by design.** Each page is one file: no tracking, no outside scripts, fonts or styles. The Trends tabs carry one row of numbers per posting and count in the browser, with no posting ids, titles or companies. The Jobs page carries no ids, sources or verification dates. Pages are built at publish time and never committed.
10. **Pay is never shown by employer**, and the watchlist is never published.
11. **Honest numbers.** Under 20 postings, show counts without percentages. A typical (median) figure for time up or pay needs at least 5 postings. Timing figures leave out the Oct 22-23, 2026 import and housekeeping closures.
12. **Don't break existing workflows.** `python3 -m unittest discover -s tests` and `python3 scripts/build_feed.py --dry-run` must pass.
13. **Work on a branch and open a pull request.** Don't push to `main`.

## What exists

| Piece | Where | What it does |
| --- | --- | --- |
| Taxonomy | `config/skills.json` | Skills with id, name, category, programs and match rules |
| Rejected names | `config/skills-ignored.json` | Proposed names Joey rejected (created on the first rejection) |
| Industries | `config/industries.json` | 13 industries plus `other`, and the rules for choosing one |
| Report script | `scripts/skills_report.py` | Writes `reports/skills.json`, `skills.md` and `skills.html` |
| Site builder | `scripts/build_site.py` | Builds every page into `_site/`. The menu is `MENU`, the Trends tabs are `TREND_TABS` |
| Page templates | `scripts/site_jobs.html`, `site_employers.html`, `site_timing.html`, `site_pay.html`, `skills_dashboard.html` | One per page; the builder fills in the menu, footer and data |
| Employer and watchlist list | `scripts/employers_report.py` | Writes `reports/employers.md` and `.csv` every Monday: employers with postings, watchlist companies with none, job boards, and employers found outside the watchlist. A repo file for Joey, never published |
| Field helper | `scripts/derive_fields.py` | Works out `cycle` and `payDetail` from `term` and `pay`; `--write` adds missing ones |
| Site and field settings | `config/board.json` | `name`, `site` (audience line, maintainer, issues link, timing exclusions and minimums), `eligibility` (allowed values and labels) |
| Approval script | `scripts/skill_approvals.py` | Renders and applies the "Skills to review" issue |
| Intake suggestions | `scripts/fetch_jobs.py`, `scripts/collect_candidates.py` | `suggestedSkills` per candidate in `reports/candidates.json` |
| Index helpers | `scripts/list_index.py` | `skills`, `industries` and `employers` print the lists; `postings` shows each posting's industry; `recheck` shows what still needs filling in |
| Workflows | `.github/workflows/` | `maintenance.yml` (report on Mondays, or task `skills` / `all`), `skill-approvals.yml`, `pages.yml` ("Publish site"), `build-feed.yml` |

The site is published by GitHub Pages from the "Publish site" Action, after every Build feed, Daily maintenance and Skill approvals run and when `scripts/` or `config/` change on `main`. Only the built pages are published. `reports/skills.md` and `reports/skills.json` are still committed on Mondays.

## How it works

### The site

- **Jobs** lists exactly the postings in `postings.json`, the published feed, so pending, hidden and closed postings never appear. Each job shows its industry, skills (tags plus keyword matches), eligibility and the board's write-up, marked as the board's summary with the employer's page as the authority. Filters: program, type, industry, region, skill, hiring cycle, "Open to" (class standing) and "hide jobs that say they don't sponsor work visas". A job that doesn't state a class year stays in the list. The page address carries the filters, so a view can be shared.
- **Employers** groups postings by `employer`, falling back to `company`. It shows only employers that have had a posting.
- **Paging.** Jobs and Employers show 10 entries at a time (`site.pageSize`). The page number travels in the address; changing a filter, the search or the sort goes back to page 1.
- **Trends** tabs share Program and Industry through the page address.
  - **Timing:** hiring cycle by month posted, time up by type, program and industry, what's open now, and a month grid for employers with at least 3 dated jobs. A job's date is `postedAt` when present, else `firstSeen`.
  - **Pay:** internships and co-ops per hour, entry-level per year, from `payDetail`. A figure is converted only within its own kind (monthly stipend to hourly at 40 hours a week; hourly full-time wage to yearly at 2,080 hours). Other currencies and one-off stipends are left out.
- `postings.md`, `postings-copy.md` and the CSV and JSON feed are unchanged in role. Joey agreed to revisit `postings.md` about a month after the site went live (late December 2026).

### The watchlist

On Nov 30, 2026 Joey had every employer with a posting added to the watchlist, which took it from 253 entries to 472: 53 new ones read a public job list each morning, the rest are web-search entries. To keep pace, the routine now searches 24 watchlist companies a day, not 12 (`routineChecks.searchEntriesPerRun`); the build's routine check and `ROUTINE.md` use the same number, so change all three together.

- Only Joey adds, removes, renames or switches off watchlist entries. The routine never does. Claude does it in a session when Joey asks, as a pull request.
- Before adding a job-list entry, read the list live with `python3 scripts/fetch_jobs.py --method <method> --url <sourceUrl> --all`. Work out the address from the employer's own posting links, not from memory.
- `reports/employers.md` ties a watchlist entry to an employer by name (ignoring capitals, punctuation, a trailing bracket and words like "Inc." or "Group") or by the `source` on its postings. A company filed under different names shows up in both the "no posting yet" and "outside the watchlist" tables.
- **Similar names are not always the same company.** Check the posting link against the entry's careers page before renaming or merging. Kaleidoscope (a Chicago packaging and brand agency) and Kaleidoscope Innovation (a product design consultancy) are two companies with separate entries.
- Most of the added employers have a single posting. If the list gets unwieldy, set `"status": "inactive"` on entries Joey doesn't need; that is his call.

### Fields for timing, pay and who can apply

All optional on old postings and set by the routine on new ones:

- `postedAt`: the employer's own posting date, when shown. Never the date found.
- `cycle`: "Summer 2027", "Full-time" or "Rolling", from when the job starts (January to April is Spring, May to July Summer, August to October Fall, November and December Winter). `term` stays as the readable text.
- `payDetail`: low, high, period and currency, when `pay` states one clear rate.
- `employer`: the parent, only when `company` is a division, brand or variant of one. Joey approved the groupings on Nov 30, 2026: Disney, NBCUniversal, Williams-Sonoma, Fiskars, Brunswick, Bass Pro Shops, Fossil, Polaris, Wilson, URBN and Bosch. He chose to keep these separate: BSH and Bosch; New Balance and Warrior Sports; Amazon and Zoox; Wilson, Salomon and Arc'teryx; Boucheron and Ginori 1735; International Paper and DS Smith; Scout Motors and Italdesign. Ask him before adding a grouping that rests on ownership alone.
- `eligibility`: `classStanding` (the earliest year that can apply), `workAuthorization` and `enrollment`. "not-stated" means the posting was read and doesn't say; a posting with no `eligibility` hasn't been looked at.

**Closing dates.** The daily link check records the first day a link looked gone (`goneSince` in `reports/links.json`). The routine uses it as `closedAt` when it confirms the closure.

### Taxonomy and matching

The five category names are fixed: Software, Making and craft, Research and strategy, Business and communication, Engineering and production. They match the course themes Joey is building.

Each skill has `id`, `name`, `category`, `programs` and `match`. Matching ignores case and matches whole words or phrases; a space also matches a hyphen. Optional fields:

- `matchCase`: terms that only count with exactly these capitals ("Unity", "NX", "CLO").
- `exclude`: phrases that contain a match term but mean something else.
- `skipTitle`: `true` when the word is also a job title ("Illustrator").
- `softwareList`: a name that only counts next to another software name in a list.

Ambiguity decisions already made, each with a test:

- "AI" maps to nothing. Only "Illustrator" and "Adobe Illustrator" count as Illustrator.
- The Sketch app counts only from "Sketch app" or beside another software name ("Figma or Sketch"). Any other "sketch", "sketches", "sketching" or "drawing" is hand sketching. "Technical drawing" is technical drawings.
- "Adobe" alone is Adobe Creative Cloud (general); "Adobe Illustrator" and similar count only as the named app.
- "Premiere" matches only "Premiere" or "Premiere Pro".

### Industries

Every posting has an `industry`: one id from `config/industries.json`. The routine sets it on new jobs. The report has a "By industry" table and the Trends tabs and the Jobs page have an Industry filter that combines with Program.

Two rules, agreed with Joey, settle the close calls:

- Go by what the job designs, when that is clear; otherwise by what the employer makes or does. A furniture designer at a home retailer is furniture; a marketing designer there is retail; a UX designer on a company's website is software and digital.
- A job at a design consultancy or agency is always `design-studios-agencies`, whatever its clients make.

Decisions already made: consumer electronics stays separate from consumer products; power tools, HVAC and building hardware are `medical-industrial-building`; hotels, resorts and casinos are `media-entertainment-hospitality`.

All 492 postings were tagged on Nov 30, 2026 from company, title and note. Claude reviewed about 85 of them; the rest are a helper agent's first pass that nobody checked one by one, so expect some to be wrong. Changing the list means re-tagging the postings that used a changed id.

### Where a posting's skills come from

1. **Skill tags.** The `skills` list on the posting, chosen by the routine while it reads the posting. `[]` means it was read and names none.
2. **Keyword matches.** The taxonomy matched against `title`, `note`, `facts.summary`, `facts.duties` and `facts.requirements`.

The report adds the two together and counts each skill once per posting. It reports how many postings have tags, keyword matches or both.

### The report

- Counts `open` and `closed` postings, including `_archive/`. Leaves out `pending`, `hidden` and `_errors/`.
- A multi-program posting counts toward each of its programs. Months come from `firstSeen`.
- Always shows counts next to percentages. A group under 20 postings is marked "small sample" and shows no percentage.
- Shows coverage at the top: postings with written-up requirements and postings with skill tags.
- Lists "Proposed skills" (from `newSkills`) and "Unmatched terms" (frequent capitalized words in the requirements that no skill matches, capped at 40).

### Tagging by the routine

Every new posting must have `facts.requirements` and a `skills` list. A skill or tool with no id stays out of `skills`, is named in `facts.requirements`, and goes into the posting's `newSkills` list.

**Backfill.** During the daily re-check of about 25 open postings, the routine fills in `facts.requirements`, `skills`, `industry`, `eligibility`, and `postedAt`, `cycle` and `payDetail` when the page states them, wherever they are missing. It never rewrites existing ones and never touches closed, hidden or LinkedIn postings.

**Unreadable pages.** When a re-check can't read a page, the routine sets `lastCheckFailed` to that day and changes nothing else. The re-check queue orders by the later of `lastVerified` and `lastCheckFailed`, so those postings go to the back and stop using up the daily slots. About 18 open postings are on sites that refuse automated visits (Tesla, Coroflot, Garmin and others); they are never verified or backfilled.

**Closed postings.** On Nov 29, 2026 a one-off pass read the 110 closed, non-LinkedIn postings without requirements. 24 still showed a description and were written up; the rest were gone, redirected or refused. The 107 closed LinkedIn postings can only be read with the Chrome browser check on Joey's computer.

### The two daily jobs and their order

The **Daily maintenance** Action must finish before the weekday routine (7:35 AM CT), because the routine works from its candidates and link reports.

- GitHub often starts scheduled workflows hours late. In late November 2026 it started this one about eight hours late, so it ran after the routine and the routine fell back to reading every job list itself.
- The Action is therefore scheduled for 02:10 UTC, about 8 PM CT the evening before. On time it finishes that evening; eight hours late it still finishes around 4 AM.
- The routine treats a report as current when its "Generated" time is within the last 16 hours, whatever its date. Older than that, it reads the job lists itself, skips the link list and says so in its reply.
- A watchlist entry that isn't in the candidates report at all (for example one added that day) is one the routine reads itself.
- If you change the cron line in `.github/workflows/maintenance.yml`, change the matching `github.event.schedule == '...'` text in the same file, or the daily steps won't run.
- The Monday digest and skills report are still scheduled for 13:17 UTC and were not moved; nothing depends on their timing.
- Before a manual routine run on a day when the watchlist changed, run Daily maintenance with task `daily` first so the candidates report includes the new entries.

### Helpers in the routine

`ROUTINE.md` has a "Helpers" section: when the scheduled session has a tool for starting subagents, the routine hands the watchlist searches and the re-checks to helpers in batches of about eight. Helpers only read and report. The routine writes every file, opens every job itself before adding it and every posting itself before closing it, and does the work itself when no helper tool is available. The daily log has a "Helpers:" line under the routine checks saying which happened. Joey asked for this on Nov 30, 2026 to speed the routine up and make room to do more per day; the daily numbers were not raised at the same time.

### Suggestions at intake

`reports/candidates.json` carries `suggestedSkills` (ids only) for candidates whose description could be read. The routine starts from them, removes ids the posting doesn't really ask for, and adds missing ones. They are keyword matches on a whole description, so they over-suggest.

| Job system | Supported | Note |
| --- | --- | --- |
| Greenhouse, Lever, Ashby | Yes | Description comes in the list response |
| SmartRecruiters, BambooHR | Yes | One extra request per new job, at most 15 per job list per run; each job is read once |
| Just ID Jobs | Yes | From the board's own skill tags |
| Workday | No | Needs a request per job and already rate-limits scripts |

### Adding skills as new ones appear

1. The routine writes a name into `newSkills`.
2. The "Skills to review" issue (label `skills-to-review`) lists each proposed skill with a box per category and a Reject box. It is refreshed after every feed build and Daily maintenance run, and mentions the approvers when a skill reaches the number of postings in `skillApproval.notifyAtPostings` (2).
3. An approver ticks one box per skill. The Skill approvals Action adds the skill to the end of `config/skills.json` or puts the name in `config/skills-ignored.json`, then rewrites the report, and the site republishes.
4. A one-word name of five letters or fewer is added with `matchCase` only.
5. Earlier postings are counted from the next report, because the tool is named in their requirements. No posting is edited.

## Upkeep tasks

- **Add or change a skill by hand.** Edit `config/skills.json` in its existing layout (one key per line, lists on one line). Add a test for any new ambiguity. Run the tests and `python3 scripts/skills_report.py`, and show Joey how the counts moved.
- **Narrow a broad match word.** "marketing", "print", "packaging", "concepts", "trends", "motion", "video" and "present" also fire on titles and notes. Use `exclude` or more specific phrases, and report the before and after counts.
- **Review unmatched terms.** `python3 scripts/skills_report.py --unmatched`. Most are company and place names; suggest only real skills and tools.
- **Check the routine is tagging.** New pending postings should have `facts.requirements` and `skills`. The "With skill tags" figure in the report should climb. Section 3 of the daily log lists filled-in postings.
- **Change a page of the site.** Edit its template in `scripts/`, run `python3 scripts/build_site.py`, and look at `_site/` in a browser in light, dark and phone width before opening the pull request. Serve it from a sub-path to match the real address. The Trends tabs count from rows the builder embeds, so a new filter usually needs a new value in each row. A new page needs an entry in `MENU` or `TREND_TABS`.
- **Fill in cycle or pay.** `python3 scripts/derive_fields.py` lists what could be filled and what it couldn't parse; `--write` adds the clear ones.
- **Add an employer grouping.** Add an `employer` line to each posting concerned, after Joey approves the grouping.
- **Fix or change industries.** One posting: edit its `industry` line. The list: edit `config/industries.json`, then re-tag the postings that used a changed id, as a pull request.
- **Run the report now.** Daily maintenance workflow with task `skills`. If nothing changed since the last report, it commits nothing.

## Proven and not yet proven (as of Nov 30, 2026)

Proven in real runs: the routine tagging new postings with requirements, skills and industry; the backfill; `newSkills`; the "Skills to review" issue and the Skill approvals Action adding a skill; the maintenance run committing the report; the routine setting `lastCheckFailed` on failed re-checks; the site publishing all six pages; and, in the run of Nov 30 at noon CT: helpers (3 search and 3 re-check batches, none redone), 24 watchlist searches, the 53 new job lists, the new fields on new postings (12 of 13 had `postedAt`, 11 a `cycle`, all had `eligibility`), `employer` set by the routine, and closures dated from the link check's `goneSince`. All nine routine checks passed.

Check these before assuming they work, and tell Joey what you find:

- The maintenance Action's real start time under the evening schedule, and the routine applying the 16-hour rule. Look at the "Generated" time on `reports/candidates.md` and whether the routine's reply mentions a fallback.
- How long the routine now takes and how much usage it costs with helpers. Neither is visible from the repo; Joey can see both in the routine's session.
- Backfill pace. It was 14 postings on Nov 30, not the 25 hoped for, because 10 re-checks hit unreadable pages; 21 open postings were marked unreadable by then. It should rise once every unreadable posting has been pushed to the back of the queue.
- If routine checks start failing or runs slow down: trim `payDetail` at re-check first, then lower the daily searches.
- The Monday Action committing `reports/employers.md` and `.csv`.
- How well helpers follow their brief over time. The scheduled session does have a helper tool. Keep reading the "Helpers:" line in the daily logs, especially "redone by the routine itself".
- The link check's `goneSince`, and the routine using it for `closedAt`.
- The re-check queue speeding up now that unreadable postings rotate to the back.
- The routine using `suggestedSkills` from the candidates report.
- The Monday scheduled maintenance run and the digest's skills line.
- Rejecting a skill in the "Skills to review" issue.

## Decisions on record

- **Tags and keyword matches are added together.** A keyword match still counts on a posting the routine tagged. Making tags win on tagged postings would be more accurate but would shift counts; change it only if Joey asks.
- **Workday gets no suggestions.** About half of all candidates.
- **Closed postings are not backfilled by the routine.** Apart from the 24 recovered on Nov 29, they stay keyword-only.
- **Skills are tagged from a posting's qualifications**, not from its list of duties.
- **Job fields are not proposed as skills.** Names like "UX design", "Transportation design" or "Wayfinding" stay out of `newSkills`.
- **Pages publishes only the built site**, through an Action, not "Deploy from a branch".
- **The site was built before a semester of data existed**, at Joey's request. Every Trends page says it is a first look.
- **The Jobs page shows the board's write-up of each job**, with a line saying the employer's page is the authority.
- **Pay uses two separate views** and never converts currencies, because an exchange rate would make the same data give different answers over time.
- **Not built, by Joey's choice:** a new-this-week feed or email, a curriculum gap view, and a location view.
- **Not built yet:** lead-time charts on the Timing tab (they wait for a few months of `postedAt`).
- **The whole watchlist stays in the repo, never on the site.** The fuller list is `reports/employers.md`.
- **Joey chose the widest net** over a tighter watchlist: every employer with a posting was added, and the daily searches were doubled to cover them.

## Limits to tell Joey about in each pull request

- **Trends need time.** Requirements were first written up in November 2026, so October shows near zero for most skills. That is a recording change, not demand. Month-over-month comparisons mean something after a full semester recorded the same way.
- **Coverage is the main limit.** On Nov 30, 2026, 35% of 492 counted postings had written-up requirements and 8% had skill tags; 368 had a cycle, 216 structured pay, 176 eligibility and none an employer-posted date. Recount when you start; all rise as the routine tags and backfills.
- **Timing rests on little.** 235 of 492 postings came in with the import and have no usable date, and only 49 closures could be measured. Closing dates before December 2026 can be two weeks late.
- **Stated pay is not typical pay.** 43% of postings say nothing about pay, and the ones that do may differ from the rest.
- **Industries are small samples.** Only two industries had 20 or more postings with written-up requirements on Nov 30, 2026. Program and industry together often drop to counts with no percentages.
- **The taxonomy is the main thing Joey controls.** The "Skills to review" issue and the unmatched-terms list are how it improves.
