# Notices

This repository's own code and data are maintained by Joey Hartz. Parts of it come from the projects below, under their own licenses.

## career-ops code (MIT)

The job system readers in `scripts/fetch_jobs.py` from `workable` on (Workable, Recruitee, Breezy, Rippling, Personio, Teamtailor, JazzHR, ApplicantPro, iCIMS, Jobvite, SuccessFactors, Phenom, Oracle Cloud and Eightfold) are Python ports of the matching `providers/<ats>.mjs` files in [career-ops](https://github.com/career-ops-hq/career-ops), at commit `dab4bd1`. Their paging, completeness ("a partial read is a failed read") and parsing rules follow those files. No career-ops code is run or included here.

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

So far this repository uses the registry only to choose some of the public boards whose responses are recorded in `tests/samples/ats/` (board addresses only; no registry file is copied). Some registry rows come from third-party lists under their own licenses, credited in career-ops `employers/THIRD_PARTY_NOTICES.md`. When a snapshot of the registry is added (`data/registry/`, discovery upgrade WP2), this section will name its commit and the third-party notices that apply to it.
