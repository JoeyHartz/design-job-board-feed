"""Job systems added for the discovery upgrade (WP1): recorded fixtures and the read rules.

Each tests/samples/ats/<method>.json holds live responses recorded on 2026-12-05 from one
public board, with description text replaced (guardrail G6) and long lists trimmed. The
replay serves only those responses: any other request fails the test.
"""

import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
ATS = Path(__file__).resolve().parent / "samples" / "ats"
sys.path.insert(0, str(REPO / "scripts"))

import fetch_jobs  # noqa: E402

PLACEHOLDER = "Recorded description replaced: uses Figma, Adobe Illustrator and Rhino."
NEW_METHODS = ["workable", "recruitee", "breezy", "rippling", "personio", "teamtailor", "jazzhr", "applicantpro",
               "icims", "jobvite", "successfactors", "phenom", "oraclecloud", "eightfold"]

# method: (jobs read, first job as (title, location, posted, url)). Eightfold is read by search ("design").
EXPECTED = {
    "workable": (7, ("Footwear & Accessories Designer", "London, United Kingdom", "2026-11-17",
                     "https://apply.workable.com/j/9654AD3C19")),
    "recruitee": (5, ("Coordinator Debiteurenadministratie", "Utrecht, Utrecht, Nederland", "2026-12-04",
                      "https://nedal.recruitee.com/o/coordinator-debiteurenadministratie")),
    "breezy": (3, ("General Manager", "Chicago, IL", "2026-12-01",
                   "https://northpoint-development.breezy.hr/p/9575797481a3-general-manager")),
    "rippling": (8, ("Part-Time Sales Specialist, Abbot Kinney", "Venice, CA", "",
                     "https://ats.rippling.com/krewe/jobs/b42041ad-df9c-4a26-bc04-6cc67dd52b26")),
    "personio": (8, ("AI Solutions Engineer (m/f/d)", "Germany · Grasbrunn (München) · Düsseldorf · Berlin", "2026-10-20",
                     "https://woodmark-consulting-ag.jobs.personio.de/job/2850465")),
    "teamtailor": (4, ("Industrial Design Internship", "Malmö, Sweden · Stockholm, Sweden", "2024-10-02",
                       "https://above.teamtailor.com/jobs/5040076-industrial-design-internship")),
    "jazzhr": (10, ("Associate Director, Human Resources", "Chicago, IL", "",
                    "https://msichicago.applytojob.com/apply/s7C4sCNrxq/Associate-Director-Human-Resources")),
    "applicantpro": (1, ("Field Services Representative - Mechanical/Electrical/Plumbing/Fire Protection",
                         "Fort Myers, FL, USA, 33907", "2026-10-02", "https://matern.applicantpro.com/jobs/4231576")),
    "icims": (10, ("Warehouse Receiving Associate", "US-TX-Lewisville", "",
                   "https://careers-arteriorshome.icims.com/jobs/2179/warehouse-receiving-associate/job")),
    "jobvite": (8, ("Professional Service Manager", "Vancouver, BC, Canada", "2026-08-26",
                    "https://jobs.jobvite.com/tylertech/job/odUyAfwZ")),
    "successfactors": (7, ("Project/ Programme Manager 12 month FTC", "Oxford", "",
                           "https://careers.oxb.com/job/Oxford-Project-Programme-Manager-12-month-FTC/1376297057/")),
    "phenom": (8, ("Area Manager", "Belton, MO", "2026-08-27", "https://careers.chewy.com/us/en/job/R29049/Area-Manager")),
    "oraclecloud": (8, ("Design Sales Specialist/Home Stylist, Part Time Flex, Portland - Pottery Barn",
                        "Portland, ME, United States", "2026-12-05",
                        "https://ehac.fa.us6.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/20766")),
    "eightfold": (10, ("PhD Researcher, Predictive Agentic Systems for Building Design",
                       "AMER - United States - New York - Remote · New York, USA - Remote · Boston, MA, USA", "2026-11-09",
                       "https://autodesk.eightfold.ai/careers/job/1443154034919")),
}


class Replay:
    """Serves one fixture's recorded responses. robots.txt is empty (everything allowed)
    unless a test sets `robots`."""

    def __init__(self, method=None, extra=(), robots=None):
        self.data = json.loads((ATS / f"{method}.json").read_text(encoding="utf-8")) if method else {"responses": []}
        self.by = {}
        for r in list(self.data["responses"]) + list(extra):
            self.by[(r["url"], json.dumps(r.get("post"), sort_keys=True))] = r
        self.robots = robots or {}
        self.asked = []

    def find(self, url, data=None):
        self.asked.append(url)
        r = self.by.get((url, json.dumps(data, sort_keys=True)))
        if r is None:
            raise urllib.error.URLError(f"no recording for {url}")
        if "error" in r:
            raise urllib.error.HTTPError(url, r["error"], "recorded", {}, None)
        return r

    def http(self, url, data=None):
        return json.loads(json.dumps(self.find(url, data)["json"]))

    def http_page(self, url):
        if url.endswith("/robots.txt"):
            self.asked.append(url)
            value = self.robots.get(url.split("/robots.txt")[0], "")
            if isinstance(value, int):
                raise urllib.error.HTTPError(url, value, "robots", {}, None)
            return value, url
        r = self.find(url)
        return r["text"], r.get("final", url)

    def __enter__(self):
        self.patches = [mock.patch.object(fetch_jobs, "http", self.http),
                        mock.patch.object(fetch_jobs, "http_page", self.http_page),
                        mock.patch.object(fetch_jobs, "http_text", lambda u: self.http_page(u)[0]),
                        mock.patch.dict(fetch_jobs.ROBOTS, clear=True)]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()
        return False


def read(method, url=None):
    with Replay(method) as rp:
        url = url or rp.data["sourceUrl"]
        fetch = fetch_jobs.METHODS[method]
        rows = list(fetch(url, "design", cap=10)) if method in fetch_jobs.SEARCHED else list(fetch(url))
    return rows, rp


class RecordedFixtureTests(unittest.TestCase):
    def test_every_new_method_has_a_recorded_fixture(self):
        self.assertEqual(sorted(EXPECTED), sorted(NEW_METHODS))
        for method in NEW_METHODS:
            self.assertIn(method, fetch_jobs.METHODS)
            self.assertTrue((ATS / f"{method}.json").exists(), method)

    def test_each_recorded_board_reads_as_expected(self):
        for method, (count, first) in EXPECTED.items():
            with self.subTest(method=method):
                rows, rp = read(method)
                self.assertEqual(len(rows), count)
                self.assertEqual(tuple(rows[0]), first)
                for r in rows:
                    self.assertIsInstance(r, fetch_jobs.Row)
                    self.assertTrue(r[0] and r[3].startswith("https://"), r)
                self.assertEqual(len({r[3] for r in rows}), len(rows), "no job listed twice")
                # robots.txt was asked for before every host this read touched
                hosts = {u.split("/")[2] for u in rp.asked if not u.endswith("/robots.txt")}
                self.assertEqual(hosts, {u.split("/")[2] for u in rp.asked if u.endswith("/robots.txt")})

    def test_descriptions_ride_along_only_where_the_list_sends_them(self):
        for method in NEW_METHODS:
            with self.subTest(method=method):
                rows, _ = read(method)
                if method in fetch_jobs.TEXT_IN_LIST:
                    self.assertIn("Figma", rows[0].text)
                else:
                    self.assertEqual(rows[0].text, "")
                self.assertNotIn("Figma", "".join(str(x) for x in rows[0]))

    def test_detail_calls_read_the_recorded_job_page(self):
        for method in NEW_METHODS:
            if method not in fetch_jobs.DETAIL:
                continue
            with self.subTest(method=method):
                with Replay(method) as rp:
                    url = rp.data["sourceUrl"]
                    fetch = fetch_jobs.METHODS[method]
                    rows = list(fetch(url, "design", cap=10)) if method in fetch_jobs.SEARCHED else list(fetch(url))
                    text = fetch_jobs.DETAIL[method](url, rows[0][3])
                self.assertEqual(text, PLACEHOLDER)

    def test_every_method_is_either_text_in_list_or_detail_or_neither(self):
        for method in NEW_METHODS:
            self.assertFalse(method in fetch_jobs.TEXT_IN_LIST and method in fetch_jobs.DETAIL, method)
        # Lists with no descriptions and no readable job page: no skill suggestions.
        self.assertEqual([m for m in NEW_METHODS if m not in fetch_jobs.TEXT_IN_LIST and m not in fetch_jobs.DETAIL],
                         ["rippling", "oraclecloud"])

    def test_dispatcher_filters_recorded_boards_by_title(self):
        with Replay("teamtailor") as rp, mock.patch.object(fetch_jobs, "known_keys", lambda root=None: set()):
            shown, total = fetch_jobs.run("teamtailor", rp.data["sourceUrl"])
        self.assertEqual(total, 4)
        self.assertEqual([r[0] for r in shown], ["Industrial Design Internship", "Senior CMF Designer", "UX Design Internship"])

    def test_eightfold_falls_back_to_the_newer_api_and_searches(self):
        rows, rp = read("eightfold")
        self.assertIn("/api/apply/v2/jobs?", rp.asked[1])
        self.assertIn("/api/pcsx/search?", rp.asked[2])
        self.assertIn("query=design", rp.asked[2])
        self.assertIn("eightfold", fetch_jobs.SEARCHED)


# --------------------------------------------------------------------------------------
# robots.txt
# --------------------------------------------------------------------------------------

SAP_ROBOTS = "User-Agent: *\nAllow: /\nDisallow: /*?q=\nDisallow: /*&q=\n"
EIGHTFOLD_ROBOTS = "User-agent: *\nDisallow: /\nAllow: /$\nAllow: /careers\nAllow: /api/apply\nAllow: /api/pcsx\n"
PINPOINT_ROBOTS = "User-Agent: *\nDisallow: /\n"
SF_ROBOTS = "User-agent: *\nDisallow: /applybutton/\nDisallow: /services/\n"


class RobotsTests(unittest.TestCase):
    def allowed(self, robots, url):
        origin = "/".join(url.split("/")[:3])
        with Replay(robots={origin: robots}):
            return fetch_jobs.robots_allowed(url)

    def test_wildcards_and_longest_match(self):
        self.assertFalse(self.allowed(SAP_ROBOTS, "https://jobs.sap.com/tile-search-results/?q=design&startrow=0"))
        self.assertTrue(self.allowed(SAP_ROBOTS, "https://jobs.sap.com/tile-search-results/?startrow=0"))
        self.assertTrue(self.allowed(EIGHTFOLD_ROBOTS, "https://acme.eightfold.ai/api/pcsx/search?start=0"))
        self.assertTrue(self.allowed(EIGHTFOLD_ROBOTS, "https://acme.eightfold.ai/careers/job/1"))
        self.assertFalse(self.allowed(EIGHTFOLD_ROBOTS, "https://acme.eightfold.ai/internal"))
        self.assertFalse(self.allowed(PINPOINT_ROBOTS, "https://acme.pinpointhq.com/postings.json"))
        self.assertFalse(self.allowed(SF_ROBOTS, "https://jobs.acme.com/services/recruiting/v1/jobs"))
        self.assertTrue(self.allowed("User-agent: *\nDisallow: /a$\n", "https://x.com/ab"))
        self.assertFalse(self.allowed("User-agent: *\nDisallow: /a$\n", "https://x.com/a"))

    def test_own_group_beats_the_star_group(self):
        txt = "User-agent: *\nDisallow: /\n\nUser-agent: job-board-feed\nAllow: /\n"
        self.assertTrue(self.allowed(txt, "https://x.com/jobs"))
        txt = "User-agent: job-board-feed\nDisallow: /jobs\n\nUser-agent: *\nAllow: /\n"
        self.assertFalse(self.allowed(txt, "https://x.com/jobs"))

    def test_missing_robots_allows_and_server_error_fails(self):
        self.assertTrue(self.allowed(404, "https://x.com/jobs"))
        with self.assertRaises(urllib.error.HTTPError):
            self.allowed(503, "https://x.com/jobs")

    def test_a_disallowed_list_is_a_failed_read(self):
        with Replay("breezy", robots={"https://northpoint-development.breezy.hr": PINPOINT_ROBOTS}) as rp:
            with self.assertRaises(fetch_jobs.RobotsDisallowed) as cm:
                fetch_jobs.run("breezy", rp.data["sourceUrl"])
        self.assertIsInstance(cm.exception, fetch_jobs.FETCH_ERRORS)
        self.assertNotIn("https://northpoint-development.breezy.hr/json", rp.asked)

    def test_successfactors_career_site_builder_names_robots(self):
        shell = {"url": "https://jobs.acme.com/tile-search-results/?startrow=0", "text": "<!DOCTYPE html>"}
        with Replay(extra=[shell], robots={"https://jobs.acme.com": SF_ROBOTS}):
            with self.assertRaisesRegex(ValueError, "robots.txt disallows"):
                list(fetch_jobs.successfactors("https://jobs.acme.com/search/"))

    def test_robots_is_read_once_per_host(self):
        with Replay("icims") as rp:
            list(fetch_jobs.icims(rp.data["sourceUrl"]))
        self.assertEqual(sum(u.endswith("/robots.txt") for u in rp.asked), 1)


# --------------------------------------------------------------------------------------
# A partial read is a failed read
# --------------------------------------------------------------------------------------

def page(url, value):
    return {"url": url, ("text" if isinstance(value, str) else "json"): value}


class PartialReadTests(unittest.TestCase):
    def test_partial_read_is_a_fetch_error(self):
        self.assertTrue(issubclass(fetch_jobs.PartialRead, ValueError))
        self.assertIsInstance(fetch_jobs.PartialRead("x"), fetch_jobs.FETCH_ERRORS)

    def test_rippling_fewer_jobs_than_its_total(self):
        api = "https://ats.rippling.com/api/v2/board/acme/jobs?page=0&pageSize=1000"
        data = {"items": [{"name": "Designer", "url": "https://ats.rippling.com/acme/jobs/1"}], "totalItems": 2, "totalPages": 1}
        with Replay(extra=[page(api, data)]):
            with self.assertRaisesRegex(fetch_jobs.PartialRead, "read 1 of 2"):
                list(fetch_jobs.rippling("https://ats.rippling.com/acme/jobs"))

    def test_rippling_second_page_failing(self):
        api = "https://ats.rippling.com/api/v2/board/acme/jobs?page={}&pageSize=1000"
        items = [{"name": f"Job {i}", "url": f"https://ats.rippling.com/acme/jobs/{i}"} for i in range(3)]
        with Replay(extra=[page(api.format(0), {"items": items, "totalItems": 1003, "totalPages": 2})]):
            with self.assertRaisesRegex(fetch_jobs.PartialRead, "page 2 failed"):
                list(fetch_jobs.rippling("https://ats.rippling.com/acme/jobs"))

    def test_rippling_folds_one_job_listed_per_place(self):
        api = "https://ats.rippling.com/api/v2/board/acme/jobs?page=0&pageSize=1000"
        items = [{"name": "Designer", "url": "https://ats.rippling.com/acme/jobs/1", "locations": [{"name": "Chicago, IL"}]},
                 {"name": "Designer", "url": "https://ats.rippling.com/acme/jobs/1", "locations": [{"name": "Remote"}]}]
        with Replay(extra=[page(api, {"items": items, "totalItems": 2, "totalPages": 1})]):
            rows = list(fetch_jobs.rippling("https://ats.rippling.com/acme/jobs"))
        self.assertEqual([tuple(r) for r in rows], [("Designer", "Chicago, IL · Remote", "", "https://ats.rippling.com/acme/jobs/1")])

    def test_workable_folds_one_job_listed_per_place(self):
        api = "https://apply.workable.com/api/v1/widget/accounts/acme?details=true"
        jobs = [{"title": "Designer", "shortlink": "https://apply.workable.com/j/A1", "city": "London", "country": "UK"},
                {"title": "Designer", "shortlink": "https://apply.workable.com/j/A1", "city": "Berlin", "country": "Germany"}]
        with Replay(extra=[page(api, {"jobs": jobs})]):
            rows = list(fetch_jobs.workable("https://apply.workable.com/acme/"))
        self.assertEqual(rows[0][1], "London, UK · Berlin, Germany")
        self.assertEqual(len(rows), 1)

    def rss(self, n, start=0):
        items = "".join(f"<item><title>Job {i}</title><link>https://acme.teamtailor.com/jobs/{i}</link></item>"
                        for i in range(start, start + n))
        return f'<?xml version="1.0"?><rss version="2.0"><channel><title>Acme</title>{items}</channel></rss>'

    def test_teamtailor_pages_by_offset(self):
        base = "https://acme.teamtailor.com/jobs.rss"
        with Replay(extra=[page(base, self.rss(100)), page(base + "?offset=100", self.rss(3, 100))]):
            rows = list(fetch_jobs.teamtailor("https://acme.teamtailor.com/jobs"))
        self.assertEqual(len(rows), 103)

    def test_teamtailor_later_page_failing_or_ignored_offset(self):
        base = "https://acme.teamtailor.com/jobs.rss"
        with Replay(extra=[page(base, self.rss(100)), page(base + "?offset=100", "<html>maintenance</html")]):
            with self.assertRaisesRegex(fetch_jobs.PartialRead, "page 2 failed"):
                list(fetch_jobs.teamtailor("https://acme.teamtailor.com"))
        with Replay(extra=[page(base, self.rss(100)), page(base + "?offset=100", self.rss(100))]):
            with self.assertRaisesRegex(fetch_jobs.PartialRead, "ignored"):
                list(fetch_jobs.teamtailor("https://acme.teamtailor.com"))

    def test_cut_off_feed_on_the_first_page_is_an_error(self):
        with Replay(extra=[page("https://acme.teamtailor.com/jobs.rss", self.rss(3)[:-20])]):
            with self.assertRaisesRegex(ValueError, "not a complete XML feed"):
                list(fetch_jobs.teamtailor("https://acme.teamtailor.com"))

    def test_icims_running_out_of_pages(self):
        def card(i):
            return (f'<li class="iCIMS_JobCardItem"><a href="https://careers-acme.icims.com/jobs/{i}/job-{i}/job">'
                    f"<h3>Job {i}</h3></a></li>")
        extra = [page(f"https://careers-acme.icims.com/jobs/search?ss=1&pr={p}&in_iframe=1", card(p))
                 for p in range(fetch_jobs.ICIMS_PAGES)]
        with Replay(extra=extra):
            with self.assertRaisesRegex(fetch_jobs.PartialRead, "stopped at 30 pages"):
                list(fetch_jobs.icims("https://careers-acme.icims.com/"))

    def test_icims_stops_when_a_page_repeats(self):
        recorded = Replay("icims").data["responses"]
        first = next(r for r in recorded if "pr=0" in r["url"])
        repeat = dict(first, url=first["url"].replace("pr=0", "pr=1"))
        rows = []
        with Replay(extra=[first, repeat]):
            rows = list(fetch_jobs.icims("https://careers-arteriorshome.icims.com/"))
        self.assertEqual(len(rows), 10)

    def test_oraclecloud_page_failing_after_the_first(self):
        recorded = Replay("oraclecloud").data["responses"][0]
        data = json.loads(json.dumps(recorded["json"]))
        data["items"][0]["TotalJobsCount"] = 900
        with Replay(extra=[dict(recorded, json=data)]):
            with self.assertRaisesRegex(fetch_jobs.PartialRead, "page 2 failed"):
                list(fetch_jobs.oraclecloud(Replay("oraclecloud").data["sourceUrl"]))

    def test_phenom_fewer_jobs_than_its_total(self):
        recorded = Replay("phenom").data["responses"]
        lst = next(r for r in recorded if r.get("post"))
        data = json.loads(json.dumps(lst["json"]))
        data["refineSearch"]["totalHits"] = 9          # one more than the 8 sent; the next page is empty
        empty = {"refineSearch": {"totalHits": 9, "data": {"jobs": []}}}
        with Replay(extra=[dict(lst, json=data), dict(lst, post=dict(lst["post"], **{"from": 8}), json=empty)]):
            with self.assertRaisesRegex(fetch_jobs.PartialRead, "read 8 of 9"):
                list(fetch_jobs.phenom("https://careers.chewy.com/us/en"))

    def test_applicantpro_count_disagrees(self):
        recorded = Replay("applicantpro").data["responses"]
        lst = next(r for r in recorded if "/core/jobs/" in r["url"])
        data = json.loads(json.dumps(lst["json"]))
        data["data"]["jobCount"] = 2
        with Replay(extra=[r for r in recorded if r is not lst] + [dict(lst, json=data)]):
            with self.assertRaisesRegex(fetch_jobs.PartialRead, "read 1 of 2"):
                list(fetch_jobs.applicantpro("https://matern.applicantpro.com/jobs/"))

    def test_eightfold_full_read_over_the_cap(self):
        url = "https://acme.eightfold.ai/api/apply/v2/jobs?start=0&num=10"
        data = {"count": 3, "positions": [{"id": i, "name": f"Job {i}"} for i in range(3)]}
        search = "https://acme.eightfold.ai/api/apply/v2/jobs?start=0&query=design&num=10"
        with Replay(extra=[page(url, data), page(search, data)]):
            with self.assertRaisesRegex(fetch_jobs.PartialRead, "more than the 2"):
                list(fetch_jobs.eightfold("https://acme.eightfold.ai/careers", cap=2))
            self.assertEqual(len(list(fetch_jobs.eightfold("https://acme.eightfold.ai/careers", "design", cap=2))), 2)


# --------------------------------------------------------------------------------------
# Closed boards and bad links
# --------------------------------------------------------------------------------------

class BoardShapeTests(unittest.TestCase):
    def test_redirect_off_the_board_is_a_failed_read(self):
        moved = {"url": "https://acme.applytojob.com/apply", "text": "<html>JazzHR</html>",
                 "final": "https://www.jazzhr.com/job-seekers"}
        with Replay(extra=[moved]):
            with self.assertRaisesRegex(ValueError, "redirected to https://www.jazzhr.com"):
                list(fetch_jobs.jazzhr("https://acme.applytojob.com/apply"))

    def test_jobvite_no_jobs_page_is_an_empty_list(self):
        none = {"url": "https://app.jobvite.com/CompanyJobs/Xml.aspx?c=qAcme123", "text": "<html>No jobs</html>",
                "final": "https://app.jobvite.com/NoJobs.htm"}
        with Replay(extra=[none]):
            self.assertEqual(list(fetch_jobs.jobvite("https://app.jobvite.com/CompanyJobs/Xml.aspx?c=qAcme123")), [])

    def test_jazzhr_page_with_links_but_no_readable_jobs(self):
        odd = {"url": "https://acme.applytojob.com/apply", "text": '<a href="/apply/abc/Job"></a>'}
        with Replay(extra=[odd]):
            with self.assertRaisesRegex(ValueError, "none could be read"):
                list(fetch_jobs.jazzhr("https://acme.applytojob.com/"))

    def test_source_urls_must_be_on_the_job_systems_host(self):
        bad = {"workable": "https://evil.example/acme", "recruitee": "http://acme.recruitee.com",
               "breezy": "https://acme.breezy.hr.evil.example", "rippling": "https://ats.rippling.com/",
               "personio": "https://acme.personio.de", "teamtailor": "https://teamtailor.com",
               "jazzhr": "https://applytojob.com/apply", "applicantpro": "https://www.applicantpro.com/jobs/",
               "icims": "https://icims.com.evil.example", "jobvite": "https://jobs.jobvite.com/",
               "successfactors": "https://127.0.0.1/", "phenom": "https://localhost:8080/",
               "oraclecloud": "https://acme.oraclecloud.com/hcmUI/", "eightfold": "https://acme.eightfold.ai.evil.example"}
        self.assertEqual(sorted(bad), sorted(NEW_METHODS))
        with Replay():
            for method, url in bad.items():
                with self.subTest(method=method):
                    with self.assertRaises(ValueError):
                        list(fetch_jobs.METHODS[method](url))

    def test_phenom_job_links_use_the_sites_country_and_language(self):
        recorded = Replay("phenom").data["responses"]
        lst = next(r for r in recorded if r.get("post"))
        with Replay(extra=[dict(lst, url="https://careers.chewy.com/widgets")]):
            rows = list(fetch_jobs.phenom("https://careers.chewy.com/"))
        self.assertTrue(rows[0][3].startswith("https://careers.chewy.com/global/en/job/"))

    def test_successfactors_city_from_the_job_link(self):
        self.assertEqual(fetch_jobs.city_from_slug("https://x/job/Oxford-Project-Manager/1/", "Project Manager"), "Oxford")
        self.assertEqual(fetch_jobs.city_from_slug("https://x/job/Project-Manager/1/", "Project Manager"), "")


if __name__ == "__main__":
    unittest.main()
