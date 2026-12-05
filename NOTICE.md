# Notices

This repository's own code and data are maintained by Joey Hartz. Parts of it come from the projects below, under their own licenses.

## career-ops code (MIT)

The job system readers in `scripts/fetch_jobs.py` from `workable` on (Workable, Recruitee, Breezy, Rippling, Personio, Teamtailor, JazzHR, ApplicantPro, iCIMS, Jobvite, SuccessFactors, Phenom, Oracle Cloud and Eightfold) are Python ports of the matching `providers/<ats>.mjs` files in [career-ops](https://github.com/career-ops-hq/career-ops), at commit `dab4bd1`. Their paging, completeness ("a partial read is a failed read") and parsing rules follow those files. `scripts/fingerprint.py` is a Python port of career-ops `fingerprint-core.mjs` at the same commit: the 64-bit SimHash over 3-word shingles, the 200-character minimum, the 0.92 similarity threshold, the 90-day window and the "different employer" key. No career-ops code is run or included here.

```
MIT License

Copyright (c) 2026 Santiago Fernández de Valderrama

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## career-ops employer registry (CC BY 4.0)

Employer registry by the career-ops contributors, CC BY 4.0, https://github.com/career-ops-hq/career-ops (`employers/`, licensor and database maker Santiago Fernández de Valderrama; license: https://creativecommons.org/licenses/by/4.0/).

A pinned snapshot of the registry is in `data/registry/`: `boards.ndjson.gz` (each board's job system, board id, address, employer name and website; retired rows left out), taken from career-ops commit `dab4bd1316106e77b7d53ead51f09d8fa3cb28de` (Dec 5, 2026). `data/registry/SOURCE.json` records the commit, row count and checksum. The registry's own licence and its third-party notices are copied beside it, unchanged, as `data/registry/LICENSE` and `data/registry/THIRD_PARTY_NOTICES.md`. Some rows come from third-party lists under their own licenses (CC BY 4.0 lists by LastRound AI and Latmay, MIT-licensed lists from ats-scrapers, and others named there); those notices apply to the snapshot.

The snapshot was reduced to the fields this repository uses; no row was otherwise changed. `scripts/discover_ats.py` reads it to propose job-list feeds for watchlist entries, and `scripts/refresh_registry.py` rebuilds it from a career-ops checkout. The registry is also used to choose some of the public boards whose responses are recorded in `tests/samples/ats/` (board addresses only).

## career-ops discovery logic (MIT)

`scripts/discover_ats.py` follows career-ops `discover-ats.mjs` (same commit, MIT, notice above): probing Greenhouse, Lever, Ashby and SmartRecruiters with slugs built from a company name, Workday from a careers link, and accepting a board only when it lists at least one job. The identity check on top of that (link, domain and name agreement, and holding back name collisions) is this repository's own.

`scripts/registry_sweep.py` follows career-ops `scan-ats-full.mjs` (same commit, MIT, notice above) in how it sweeps a whole directory of boards: a lower request rate for vendors that serve every board from one host, stopping a vendor after sustained HTTP 429 answers instead of losing its boards, and an append-only checkpoint so an interrupted multi-hour sweep resumes instead of restarting. The ranking by in-scope signal is this repository's own. `scripts/discover_new_employers.py` follows career-ops `discover-new-companies.mjs` (same commit, MIT): employers seen outside the tracked list are sent to the discovery probe as candidates, and only proposals are written.
