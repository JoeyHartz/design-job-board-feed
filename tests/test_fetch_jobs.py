"""Offline tests for scripts/fetch_jobs.py (no network)."""

import contextlib
import io
import urllib.error
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import fetch_jobs  # noqa: E402


class FilterTests(unittest.TestCase):
    def setUp(self):
        self.words = fetch_jobs.keywords()

    def test_design_titles_kept_engineering_dropped(self):
        keep = ["2027 Summer Intern - Industrial Design", "Junior Graphic Designer", "CMF Designer",
                "UX Design Intern", "Packaging Designer", "2027 Summer Intern - Clay Sculpting",
                "Production Artist", "Junior Art Director"]
        drop = ["Design Release Engineer - Bumper", "Senior Design Engineer", "Accountant",
                "Promotion Coordinator", "Manufacturing Engineering Co-op"]
        for t in keep:
            self.assertTrue(fetch_jobs.matches(t, self.words), t)
        for t in drop:
            self.assertFalse(fetch_jobs.matches(t, self.words), t)


class KnownJobTests(unittest.TestCase):
    def test_requisition_matches_across_sites(self):
        a = fetch_jobs.job_keys("https://search-careers.gm.com/en/jobs/jr-202621626/summer-2027-intern-industrial-design/")
        b = fetch_jobs.job_keys("https://generalmotors.wd5.myworkdayjobs.com/Careers_GM/job/Warren/Summer-2027-Intern_JR-202621626")
        self.assertTrue(a & b)

    def test_short_requisition_only_matches_same_host(self):
        a = fetch_jobs.job_keys("https://andersen.wd12.myworkdayjobs.com/x/job/y/Design-Intern_R-8220")
        b = fetch_jobs.job_keys("https://other.wd1.myworkdayjobs.com/x/job/y/Design-Intern_R-8220")
        self.assertFalse(a & b)

    def test_same_url_with_slash_and_case(self):
        a = fetch_jobs.job_keys("https://www.Example.com/jobs/Designer/")
        b = fetch_jobs.job_keys("https://example.com/jobs/designer")
        self.assertTrue(a & b)


class ExcludeWordsTests(unittest.TestCase):
    def test_brand_representative_is_excluded_but_brand_design_is_not(self):
        words = fetch_jobs.keywords()
        self.assertFalse(fetch_jobs.matches("Conseiller de Vente (Brand Representative)- Westfield Les 4 Temps, Hollister", words))
        self.assertFalse(fetch_jobs.matches("Brand Representative, Part-Time", words))
        self.assertTrue(fetch_jobs.matches("Brand Designer", words))
        self.assertTrue(fetch_jobs.matches("Junior Brand Design Intern", words))


class WorkdayTests(unittest.TestCase):
    def test_paging_and_urls(self):
        pages = [
            {"total": 3, "jobPostings": [
                {"title": "Industrial Design Intern", "locationsText": "Warren, MI", "postedOn": "Posted Today",
                 "externalPath": "/job/Warren/Industrial-Design-Intern_JR-1"},
                {"title": "Accountant", "locationsText": "Detroit, MI", "postedOn": "", "externalPath": "/job/x_JR-2"}]},
            {"total": 3, "jobPostings": [
                {"title": "Graphic Designer", "locationsText": "Remote", "postedOn": "",
                 "externalPath": "/job/r/Graphic-Designer_JR-3"}]},
        ]
        calls = []

        def fake_http(url, data=None):
            calls.append((url, data))
            return pages[min(data["offset"] // 2, 1)] if data["offset"] < 3 else {"total": 3, "jobPostings": []}

        with mock.patch.object(fetch_jobs, "http", side_effect=fake_http):
            rows = list(fetch_jobs.workday("https://acme.wd5.myworkdayjobs.com/en-US/Acme_Careers"))
        self.assertEqual(calls[0][0], "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Acme_Careers/jobs")
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0][3], "https://acme.wd5.myworkdayjobs.com/Acme_Careers/job/Warren/Industrial-Design-Intern_JR-1")

    def test_missing_site_is_an_error(self):
        with self.assertRaises(ValueError):
            list(fetch_jobs.workday("https://acme.wd5.myworkdayjobs.com/"))


class FakeOpener:
    """Stands in for a cookie-keeping urllib opener: answers by URL from a script of codes."""

    def __init__(self, script):
        self.script, self.requests = script, []

    def open(self, req, timeout=None):
        url = req.full_url
        self.requests.append(req)
        code = self.script[url].pop(0) if self.script.get(url) else 200
        if code != 200:
            raise urllib.error.HTTPError(url, code, "x", {}, None)
        body = b"<html></html>" if req.get_method() == "GET" else b'{"total": 0, "jobPostings": []}'
        return contextlib.closing(io.BytesIO(body))


class WorkdaySessionTests(unittest.TestCase):
    """Workday's front end screens requests that come without a browser session (Dec 5, 2026:
    61 of 62 Workday lists failed with 429 in the nightly run). Each careers site gets one
    cookie session, opened on its careers page, and a refused request is retried with waits."""

    SITE = "https://acme.wd1.myworkdayjobs.com/Careers"
    API = "https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/Careers/jobs"

    def setUp(self):
        fetch_jobs.WORKDAY_SESSIONS.clear()
        fetch_jobs.workday_reset()
        fetch_jobs.workday_deadline(None)
        fetch_jobs.workday_deadline(None)
        self.sleeps = []
        self.patches = [mock.patch.object(fetch_jobs.time, "sleep", self.sleeps.append),
                        mock.patch.object(fetch_jobs, "robots_allowed", lambda url: True)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        fetch_jobs.WORKDAY_SESSIONS.clear()
        fetch_jobs.workday_reset()
        fetch_jobs.workday_deadline(None)

    def serve(self, script):
        opener = FakeOpener(script)
        return opener, mock.patch.object(fetch_jobs.urllib.request, "build_opener", lambda *a: opener)

    def test_http_sends_workday_posts_through_the_session(self):
        with mock.patch.object(fetch_jobs, "workday_http", return_value={"ok": 1}) as wd:
            self.assertEqual(fetch_jobs.http(self.API, {"offset": 0}), {"ok": 1})
        wd.assert_called_once_with(self.API, {"offset": 0})

    def test_careers_page_opened_once_then_refusals_retried(self):
        opener, patch = self.serve({self.API: [429, 429]})
        with patch:
            self.assertEqual(fetch_jobs.workday_http(self.API, {"offset": 0}), {"total": 0, "jobPostings": []})
            fetch_jobs.workday_http(self.API, {"offset": 20})
        methods = [(r.get_method(), r.full_url) for r in opener.requests]
        self.assertEqual(methods[0], ("GET", self.SITE))
        self.assertEqual([m for m in methods if m[0] == "GET"], [("GET", self.SITE)])   # one session per site
        self.assertEqual(len([m for m in methods if m[0] == "POST"]), 4)
        self.assertEqual(self.sleeps, [2, 4])
        post = opener.requests[1]
        self.assertEqual(post.get_header("Origin"), "https://acme.wd1.myworkdayjobs.com")
        self.assertEqual(post.get_header("Referer"), self.SITE)
        self.assertEqual(post.get_header("User-agent"), fetch_jobs.UA)

    def test_gives_up_after_the_last_try(self):
        opener, patch = self.serve({self.API: [429] * fetch_jobs.WORKDAY_TRIES})
        with patch, self.assertRaises(urllib.error.HTTPError):
            fetch_jobs.workday_http(self.API, {"offset": 0})
        self.assertEqual(len(self.sleeps), fetch_jobs.WORKDAY_TRIES - 1)

    def test_a_refused_careers_page_does_not_stop_the_read(self):
        opener, patch = self.serve({self.SITE: [429] * 9})
        with patch:
            self.assertEqual(fetch_jobs.workday_http(self.API, {"offset": 0})["total"], 0)

    def test_other_errors_are_not_retried(self):
        opener, patch = self.serve({self.API: [404]})
        with patch, self.assertRaises(urllib.error.HTTPError):
            fetch_jobs.workday_http(self.API, {"offset": 0})
        self.assertEqual(self.sleeps, [])

    def refuse(self, times):
        """times requests that each use up every try."""
        fetch_jobs.WORKDAY_SESSIONS.clear()
        n = fetch_jobs.WORKDAY_TRIES
        opener, patch = self.serve({self.API: [429] * n * times})
        with patch:
            for _ in range(times):
                with self.assertRaises(urllib.error.HTTPError):
                    fetch_jobs.workday_http(self.API, {"offset": 0})
        return opener

    def test_stops_asking_after_enough_refusals_in_a_row(self):
        # Dec 5, 2026: 65 of 73 lists refused, each through every retry and a second pass: an hour.
        self.refuse(fetch_jobs.WORKDAY_GIVE_UP)
        fetch_jobs.WORKDAY_SESSIONS.clear()
        opener, patch = self.serve({})
        with patch, self.assertRaises(fetch_jobs.WorkdayBlocked) as caught:
            fetch_jobs.workday_http(self.API, {"offset": 0})
        self.assertEqual(opener.requests, [])                       # nothing sent, no waits
        self.assertIn("skipped: Workday refused", str(caught.exception))
        self.assertIsInstance(caught.exception, fetch_jobs.FETCH_ERRORS)   # the list fails; the run goes on

    def test_a_read_that_gets_through_resets_the_count(self):
        self.refuse(fetch_jobs.WORKDAY_GIVE_UP - 1)
        fetch_jobs.WORKDAY_SESSIONS.clear()
        opener, patch = self.serve({})
        with patch:
            fetch_jobs.workday_http(self.API, {"offset": 0})
        self.refuse(fetch_jobs.WORKDAY_GIVE_UP - 1)
        self.assertFalse(fetch_jobs.workday_blocked())

    def test_other_errors_do_not_count(self):
        opener, patch = self.serve({self.API: [404] * 10})
        with patch:
            for _ in range(fetch_jobs.WORKDAY_GIVE_UP + 1):
                with self.assertRaises(urllib.error.HTTPError):
                    fetch_jobs.workday_http(self.API, {"offset": 0})
        self.assertFalse(fetch_jobs.workday_blocked())

    def test_stops_asking_once_the_time_limit_has_passed(self):
        # Dec 5, 2026, 9:10 PM: refusals and successes alternated, the count never reached 4,
        # and Workday took an hour. The time limit bounds it whatever the pattern.
        fetch_jobs.workday_deadline(fetch_jobs.time.monotonic() - 1)
        opener, patch = self.serve({})
        with patch, self.assertRaises(fetch_jobs.WorkdayBlocked) as caught:
            fetch_jobs.workday_http(self.API, {"offset": 0})
        self.assertEqual(opener.requests, [])
        self.assertIn("time limit", str(caught.exception))

    def test_reads_go_on_before_the_time_limit(self):
        fetch_jobs.workday_deadline(fetch_jobs.time.monotonic() + 60)
        opener, patch = self.serve({})
        with patch:
            self.assertEqual(fetch_jobs.workday_http(self.API, {"offset": 0})["total"], 0)

    def test_reset_opens_it_again(self):
        self.refuse(fetch_jobs.WORKDAY_GIVE_UP)
        fetch_jobs.workday_reset()
        fetch_jobs.WORKDAY_SESSIONS.clear()
        opener, patch = self.serve({})
        with patch:
            self.assertEqual(fetch_jobs.workday_http(self.API, {"offset": 0})["total"], 0)


class OtherSystemsTests(unittest.TestCase):
    def test_greenhouse(self):
        data = {"jobs": [{"title": "Brand Designer", "location": {"name": "Chicago, IL"},
                          "updated_at": "2026-11-01T00:00:00Z", "absolute_url": "https://x/1"}]}
        with mock.patch.object(fetch_jobs, "http", return_value=data):
            shown, total = fetch_jobs.run("greenhouse", "https://boards-api.greenhouse.io/v1/boards/x/jobs")
        self.assertEqual((len(shown), total), (1, 1))
        self.assertEqual(shown[0], ("Brand Designer", "Chicago, IL", "2026-11-01", "https://x/1"))

    def test_lever_adds_mode_json(self):
        seen = []
        with mock.patch.object(fetch_jobs, "http", side_effect=lambda u, d=None: seen.append(u) or []):
            fetch_jobs.run("lever", "https://api.lever.co/v0/postings/acme")
        self.assertTrue(seen[0].endswith("?mode=json"))

    def test_unknown_method(self):
        with self.assertRaises(ValueError):
            fetch_jobs.run("search", "")


if __name__ == "__main__":
    unittest.main()


class DescriptionTests(unittest.TestCase):
    """Descriptions ride along in memory (row.text) and never in the printed row."""

    HTML = (Path(__file__).resolve().parent / "samples" / "job_description.html").read_text(encoding="utf-8")

    def test_plain_text_unescapes_and_strips_tags(self):
        text = fetch_jobs.plain_text(self.HTML)
        self.assertNotIn("<", text)
        self.assertNotIn("&lt;", text)
        self.assertIn("Adobe Illustrator & Photoshop; Figma or Sketch a plus.", text)
        self.assertEqual(fetch_jobs.plain_text(None), "")

    def test_greenhouse_asks_for_content_and_keeps_four_columns(self):
        seen = []
        data = {"jobs": [{"title": "Design Intern", "location": {"name": "Chicago"}, "updated_at": "2026-11-01T00:00:00",
                          "absolute_url": "https://x/1", "content": self.HTML}]}
        with mock.patch.object(fetch_jobs, "http", side_effect=lambda u, d=None: seen.append(u) or data):
            rows = list(fetch_jobs.greenhouse("https://boards-api.greenhouse.io/v1/boards/acme/jobs"))
        self.assertEqual(seen, ["https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"])
        self.assertEqual(tuple(rows[0]), ("Design Intern", "Chicago", "2026-11-01", "https://x/1"))
        title, where, posted, url = rows[0]                      # still unpacks as four values
        self.assertIn("Rhino and SolidWorks", rows[0].text)
        self.assertNotIn("Rhino", repr(rows[0]) + str(rows[0]))

    def test_lever_and_ashby_text(self):
        lever = [{"text": "Designer", "categories": {"location": "NYC"}, "hostedUrl": "https://l/1",
                  "descriptionPlain": "Make things.", "lists": [{"text": "Requirements", "content": "<li>Figma</li>"}]}]
        with mock.patch.object(fetch_jobs, "http", return_value=lever):
            row = list(fetch_jobs.lever("https://api.lever.co/v0/postings/acme"))[0]
        self.assertEqual((tuple(row), row.text), (("Designer", "NYC", "", "https://l/1"), "Make things. Requirements: Figma"))
        ashby = {"jobs": [{"title": "Designer", "location": "Remote", "publishedAt": "2026-11-02T10:00:00",
                           "jobUrl": "https://a/1", "descriptionHtml": "<p>Uses <b>Blender</b></p>"}]}
        with mock.patch.object(fetch_jobs, "http", return_value=ashby):
            row = list(fetch_jobs.ashby("https://api.ashbyhq.com/posting-api/job-board/acme"))[0]
        self.assertEqual((tuple(row), row.text), (("Designer", "Remote", "2026-11-02", "https://a/1"), "Uses Blender"))

    def test_detail_calls(self):
        seen = []
        sr = {"jobAd": {"sections": {"companyDescription": {"text": "<p>About us</p>"},
                                     "jobDescription": {"text": "<p>Design decks</p>"},
                                     "qualifications": {"text": "<ul><li>Keynote</li></ul>"}}}}
        with mock.patch.object(fetch_jobs, "http", side_effect=lambda u, d=None: seen.append(u) or sr):
            text = fetch_jobs.smartrecruiters_detail("https://api.smartrecruiters.com/v1/companies/Acme/postings?x=1",
                                                     "https://jobs.smartrecruiters.com/Acme/744000123")
        self.assertEqual(text, "Design decks Keynote")
        bb = {"result": {"jobOpening": {"description": "<p>Rhino &amp; KeyShot</p>"}}}
        with mock.patch.object(fetch_jobs, "http", side_effect=lambda u, d=None: seen.append(u) or bb):
            text = fetch_jobs.bamboohr_detail("https://acme.bamboohr.com/careers/list", "https://acme.bamboohr.com/careers/42")
        self.assertEqual(text, "Rhino & KeyShot")
        self.assertEqual(seen, ["https://api.smartrecruiters.com/v1/companies/Acme/postings/744000123",
                                "https://acme.bamboohr.com/careers/42/detail"])

    def test_command_line_never_prints_the_description(self):
        import contextlib
        import io
        data = {"jobs": [{"title": "Design Intern", "location": {"name": "Chicago"}, "updated_at": "",
                          "absolute_url": "https://x/1", "content": self.HTML}]}
        out = io.StringIO()
        with mock.patch.object(fetch_jobs, "http", return_value=data), contextlib.redirect_stdout(out):
            fetch_jobs.main(["--method", "greenhouse", "--url", "https://boards-api.greenhouse.io/v1/boards/acme/jobs", "--all"])
        self.assertIn("Design Intern\tChicago", out.getvalue())
        for word in ("Zephyrine", "wobblethorpe", "Rhino", "portfolio"):
            self.assertNotIn(word, out.getvalue())


class RetryTests(unittest.TestCase):
    def test_retries_temporary_errors(self):
        import io
        import urllib.error
        calls = []

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, timeout=None):
            calls.append(1)
            if len(calls) < 3:
                raise urllib.error.HTTPError(req.full_url, 502, "Bad Gateway", {}, None)
            return Resp(b'{"ok": true}')

        with mock.patch.object(fetch_jobs.urllib.request, "urlopen", fake_urlopen), \
                mock.patch.object(fetch_jobs.time, "sleep", lambda s: None):
            self.assertEqual(fetch_jobs.http("https://x"), {"ok": True})
        self.assertEqual(len(calls), 3)

    def test_does_not_retry_404(self):
        import urllib.error
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(1)
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)

        with mock.patch.object(fetch_jobs.urllib.request, "urlopen", fake_urlopen), \
                mock.patch.object(fetch_jobs.time, "sleep", lambda s: None):
            with self.assertRaises(urllib.error.HTTPError):
                fetch_jobs.http("https://x")
        self.assertEqual(len(calls), 1)

    def test_429_falls_back_to_curl(self):
        import urllib.error
        seen = []

        def fake_urlopen(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)

        def fake_curl(url, headers, body=None):
            seen.append((url, body))
            return {"total": 0}

        with mock.patch.object(fetch_jobs.urllib.request, "urlopen", fake_urlopen), \
                mock.patch.object(fetch_jobs, "curl_json", fake_curl), \
                mock.patch.object(fetch_jobs.time, "sleep", lambda s: None):
            self.assertEqual(fetch_jobs.http("https://x", {"limit": 20}), {"total": 0})
        self.assertEqual(seen, [("https://x", b'{"limit": 20}')])

    def test_429_still_raises_when_curl_fails(self):
        import urllib.error

        def fake_urlopen(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)

        with mock.patch.object(fetch_jobs.urllib.request, "urlopen", fake_urlopen), \
                mock.patch.object(fetch_jobs, "curl_json", lambda *a, **k: None), \
                mock.patch.object(fetch_jobs.time, "sleep", lambda s: None):
            with self.assertRaises(urllib.error.HTTPError):
                fetch_jobs.http("https://x")


class HttpTextTests(unittest.TestCase):
    def fetch(self, codes):
        import io
        import urllib.error
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(req.full_url)
            code = codes[len(calls) - 1]
            if code != 200:
                raise urllib.error.HTTPError(req.full_url, code, "nope", {}, None)

            class Resp(io.BytesIO):
                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False
            return Resp(b"<html>ok</html>")

        with mock.patch.object(fetch_jobs.urllib.request, "urlopen", fake_urlopen), \
                mock.patch.object(fetch_jobs.time, "sleep", lambda s: None):
            try:
                return fetch_jobs.http_text("https://example.com/jobs"), len(calls)
            except urllib.error.HTTPError as exc:
                return exc.code, len(calls)

    def test_429_is_retried_not_a_crash(self):
        self.assertEqual(self.fetch([429, 200]), ("<html>ok</html>", 2))

    def test_429_three_times_is_a_fetch_error(self):
        self.assertEqual(self.fetch([429, 429, 429]), (429, 3))

    def test_404_is_not_retried(self):
        self.assertEqual(self.fetch([404]), (404, 1))


class JustIdJobsTests(unittest.TestCase):
    PAGE = ('<html><script>self.__next_f.push([1,"'
            '{\\"id\\":\\"11111111-1111-1111-1111-111111111111\\",\\"title\\":\\"ID Intern\\",\\"company\\":\\"Acme\\",'
            '\\"location\\":\\"Chicago, IL\\",\\"level\\":\\"internship\\",\\"status\\":\\"live\\",\\"expired_at\\":null,'
            '\\"apply_url\\":\\"https://acme.com/jobs/1\\",\\"date_posted\\":\\"2026-11-01\\"}'
            '{\\"id\\":\\"22222222-2222-2222-2222-222222222222\\",\\"title\\":\\"Senior Designer\\",\\"company\\":\\"Acme\\",'
            '\\"location\\":\\"Remote\\",\\"level\\":\\"senior\\",\\"status\\":\\"live\\",\\"apply_url\\":\\"https://acme.com/jobs/2\\"}'
            '{\\"id\\":\\"33333333-3333-3333-3333-333333333333\\",\\"title\\":\\"Junior Designer\\",\\"company\\":\\"Beta\\",'
            '\\"location\\":\\"NYC\\",\\"level\\":\\"entry\\",\\"status\\":\\"live\\",\\"apply_url\\":null,\\"created_at\\":\\"2026-11-02T10:00:00\\"}'
            '"])</script></html>')

    def test_levels_from_link_and_fallback_url(self):
        with mock.patch.object(fetch_jobs, "http_text", return_value=self.PAGE):
            rows = list(fetch_jobs.justidjobs("https://justidjobs.com/jobs?level=internship%2Centry"))
        self.assertEqual([r[0] for r in rows], ["ID Intern", "Junior Designer"])
        self.assertEqual(rows[0][3], "https://acme.com/jobs/1")
        self.assertEqual(rows[1][3], "https://justidjobs.com/jobs/33333333-3333-3333-3333-333333333333")
        self.assertEqual(rows[1][2], "2026-11-02")
