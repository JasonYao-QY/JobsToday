# -*- coding: utf-8 -*-
"""Is a posting still open? jobs/closed.py asks the ATS or reads the page; jobs/batch.py keeps the answer on
the row, stops counting a closed row, sorts it last, asks again when he opens it, and lets it go after two
weeks closed.

The network is a dict here: URL -> (status, body, final URL). Companies, boards and ids are invented; the
Eightfold pages copy only the shape of a real careers site (a <code id="smartApplyData"> block whose
"positions" list is what tells).
"""
import datetime
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import batch, closed                                    # noqa: E402
from tests._jobs import NEW, JobsHomeTest, epoch, posting         # noqa: E402

TODAY = datetime.date(2026, 10, 19)


def net(pages):
    """A fetch for closed.check that answers from `pages`, 404 for anything else, and remembers what it
    was asked."""
    asked = []

    def fetch(url):
        asked.append(url)
        got = pages.get(url)
        if isinstance(got, Exception):
            raise got
        if got is None:
            return 404, "", url
        return got if len(got) == 3 else (got[0], got[1], url)
    fetch.asked = asked
    return fetch


def eightfold_page(ids):
    """A careers page the way an Eightfold site serves it (the tag and the escaping as captured 2026-10-19):
    the data the page renders from sits in a hidden <code> block, its quotes written as &#34;."""
    data = {"domain": "example.test", "count": 400, "positions": [{"id": i, "name": "Role %d" % i} for i in ids]}
    esc = json.dumps(data).replace("&", "&amp;").replace('"', "&#34;")
    return ('<html><body><div id="root"></div><code id="smartApplyData" style="display:none;" data-nosnippet>'
            '%s</code></body></html>' % esc)


LONG = "About the team. " * 40


class WhichAts(unittest.TestCase):

    def test_each_link_is_asked_where_it_has_an_answer(self):
        cases = {
            "https://job-boards.greenhouse.io/hooli/jobs/4011223344":
                ("greenhouse", {"board": "hooli", "id": "4011223344"}),
            "https://boards.greenhouse.io/embed/job_app?for=hooli&token=4011223344":
                ("greenhouse", {"board": "hooli", "id": "4011223344"}),
            "https://jobs.ashbyhq.com/Initech/0f6a1c2e-1111-4a2b-9c3d-123456789abc/application":
                ("ashby", {"org": "Initech", "id": "0f6a1c2e-1111-4a2b-9c3d-123456789abc"}),
            "https://jobs.lever.co/globex/9e8d7c6b-2222-4f3e-8d2c-abcdefabcdef":
                ("lever", {"eu": False, "company": "globex", "id": "9e8d7c6b-2222-4f3e-8d2c-abcdefabcdef"}),
            "https://jobs.smartrecruiters.com/Umbrella/744000012345678-intern":
                ("smartrecruiters", {"company": "Umbrella", "id": "744000012345678"}),
            "https://careers.example.test/careers/job/700000000001":
                ("eightfold", {"host": "careers.example.test", "pid": "700000000001", "domain": ""}),
            "https://careers.example.test/careers?pid=700000000001&domain=example.test":
                ("eightfold", {"host": "careers.example.test", "pid": "700000000001", "domain": "example.test"}),
        }
        for url, want in cases.items():
            self.assertEqual(closed.ats_of(url), want, url)
        self.assertEqual(closed.ats_of("https://hooli.wd5.myworkdayjobs.com/en-US/Careers/job/Austin/Intern_R1"),
                         ("workday", {}))
        self.assertEqual(closed.ats_of("https://example.test/jobs/123"), ("page", {}))
        self.assertEqual(closed.ats_of(""), ("page", {}))


class AskingTheAts(unittest.TestCase):

    def check(self, url, pages, page=None):
        return closed.check(url, page=page, fetch=net(pages), today=TODAY)

    def test_greenhouse_gone_from_its_board_api_is_closed(self):
        url = "https://job-boards.greenhouse.io/hooli/jobs/4011223344"
        api = "https://boards-api.greenhouse.io/v1/boards/hooli/jobs/4011223344"
        got = self.check(url, {})
        self.assertEqual((got["state"], got["checked"]), ("closed", "2026-10-19"))
        self.assertIn("HTTP 404", got["how"])
        self.assertEqual(self.check(url, {api: (200, '{"id": 4011223344}')})["state"], "open")
        self.assertEqual(self.check(url, {api: (503, "")})["state"], "unknown")

    def test_ashby_is_closed_when_the_id_is_missing_from_the_board(self):
        url = "https://jobs.ashbyhq.com/Initech/0f6a1c2e-1111-4a2b-9c3d-123456789abc"
        board = "https://api.ashbyhq.com/posting-api/job-board/Initech"
        listed = json.dumps({"jobs": [{"id": "0F6A1C2E-1111-4A2B-9C3D-123456789ABC"}]})
        others = json.dumps({"jobs": [{"id": "11111111-2222-4333-8444-555555555555"}]})
        self.assertEqual(self.check(url, {board: (200, listed)})["state"], "open")
        self.assertEqual(self.check(url, {board: (200, others)})["state"], "closed")
        self.assertEqual(self.check(url, {board: (200, "not json")})["state"], "unknown")
        self.assertEqual(self.check(url, {})["state"], "unknown")        # the board itself did not answer

    def test_lever_and_smartrecruiters_404_is_closed(self):
        lever = "https://jobs.lever.co/globex/9e8d7c6b-2222-4f3e-8d2c-abcdefabcdef"
        smart = "https://jobs.smartrecruiters.com/Umbrella/744000012345678-intern"
        self.assertEqual(self.check(lever, {})["state"], "closed")
        api = "https://api.lever.co/v0/postings/globex/9e8d7c6b-2222-4f3e-8d2c-abcdefabcdef"
        self.assertEqual(self.check(lever, {api: (200, "{}")})["state"], "open")
        self.assertEqual(self.check(smart, {})["state"], "closed")
        self.assertEqual(self.check(smart, {
            "https://api.smartrecruiters.com/v1/companies/Umbrella/postings/744000012345678": (200, "{}")})["state"],
            "open")

    def test_workday_404_or_a_posting_that_takes_no_applications_is_closed(self):
        url = "https://hooli.wd5.myworkdayjobs.com/en-US/Careers/job/Austin/Intern_R1"
        api = "https://hooli.wd5.myworkdayjobs.com/wday/cxs/hooli/Careers/job/Austin/Intern_R1"
        self.assertEqual(self.check(url, {})["state"], "closed")
        live = json.dumps({"jobPostingInfo": {"title": "Intern", "canApply": True}})
        shut = json.dumps({"jobPostingInfo": {"title": "Intern", "canApply": False}})
        gone = json.dumps({"errorCode": "S22", "httpStatus": 404})
        self.assertEqual(self.check(url, {api: (200, live)})["state"], "open")
        self.assertEqual(self.check(url, {api: (200, shut)})["state"], "closed")
        self.assertEqual(self.check(url, {api: (200, gone)})["state"], "closed")

    def test_oracle_without_the_requisition_or_past_its_end_date_is_closed(self):
        url = "https://abcd.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/12345"
        api = ("https://abcd.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails"
               "?expand=all&onlyData=true&finder=ById%3BId%3D%2212345%22%2CsiteNumber%3DCX_1")
        self.assertEqual(closed.ats_of(url), ("oracle", {}))
        live = json.dumps({"items": [{"Id": "12345", "ExternalPostedEndDate": None}]})
        ended = json.dumps({"items": [{"Id": "12345", "ExternalPostedEndDate": "2026-10-01T00:00:00+00:00"}]})
        later = json.dumps({"items": [{"Id": "12345", "ExternalPostedEndDate": "2026-12-01"}]})
        self.assertEqual(self.check(url, {api: (200, live)})["state"], "open")
        self.assertEqual(self.check(url, {api: (200, later)})["state"], "open")
        self.assertEqual(self.check(url, {api: (200, ended)})["state"], "closed")
        self.assertEqual(self.check(url, {api: (200, json.dumps({"items": [], "count": 0}))})["state"], "closed")
        self.assertEqual(self.check(url, {api: (500, "")})["state"], "unknown")

    def test_a_site_that_does_not_answer_is_unknown_and_never_raises(self):
        url = "https://job-boards.greenhouse.io/hooli/jobs/4011223344"
        api = "https://boards-api.greenhouse.io/v1/boards/hooli/jobs/4011223344"
        got = self.check(url, {api: urllib.error.URLError("no route")})
        self.assertEqual(got["state"], "unknown")
        self.assertEqual(closed.check("", fetch=net({}), today=TODAY)["state"], "unknown")


class Eightfold(unittest.TestCase):
    """A careers site that keeps serving a closed job's page and its JSON, with no closed flag. Its search
    view is what tells: it pins an open posting first, and leaves a closed one out."""

    JOB = "https://careers.example.test/careers/job/700000000001"
    SEARCH = "https://careers.example.test/careers?pid=700000000001"

    def test_a_job_left_out_of_the_search_view_is_closed_even_though_its_own_page_still_lists_it(self):
        pages = {self.JOB: (200, eightfold_page([700000000001])),                # the job page: no help
                 self.SEARCH: (200, eightfold_page([700000000099, 700000000098]))}
        fetch = net(pages)
        got = closed.check(self.JOB, fetch=fetch, today=TODAY)
        self.assertEqual(got["state"], "closed")
        self.assertIn("may have closed", got["how"])
        self.assertEqual(fetch.asked, [self.SEARCH])

    def test_an_open_job_is_pinned_first_in_the_search_view(self):
        pages = {self.SEARCH: (200, eightfold_page([700000000001, 700000000099]))}
        self.assertEqual(closed.check(self.JOB, fetch=net(pages), today=TODAY)["state"], "open")

    def test_the_domain_on_the_link_is_passed_along(self):
        url = self.SEARCH + "&domain=example.test"
        fetch = net({url: (200, eightfold_page([700000000001]))})
        self.assertEqual(closed.check(url, fetch=fetch, today=TODAY)["state"], "open")
        self.assertEqual(fetch.asked, [url])

    def test_a_page_without_that_data_is_unknown_unless_the_page_in_hand_says_closed(self):
        pages = {self.SEARCH: (200, "<html>Our careers</html>")}
        self.assertEqual(closed.check(self.JOB, fetch=net(pages), today=TODAY)["state"], "unknown")
        page = {"readable": True, "text": "Sorry, this job is no longer available."}
        self.assertEqual(closed.check(self.JOB, page=page, fetch=net(pages), today=TODAY)["state"], "closed")
        self.assertEqual(closed.check(self.JOB, fetch=net({self.SEARCH: (200, eightfold_page([]))}),
                                      today=TODAY)["state"], "unknown")


class ThePageItself(unittest.TestCase):

    def test_the_phrases_close_a_posting(self):
        for text in ("This job is no longer accepting applications.", "Sorry, this job is no longer available.",
                     "This position has been filled.", "The job you are looking for may have closed.",
                     "Job not found", "We are currently not accepting applications for this role."):
            self.assertTrue(closed.closed_by_words(text), text)

    def test_the_same_words_about_something_else_do_not(self):
        for text in ("Visa sponsorship is no longer available for this position.",
                     "We are not accepting applications from agencies for this role.",
                     "Our legacy product is no longer available in Europe.", LONG):
            self.assertEqual(closed.closed_by_words(text), "", text)

    def test_a_page_already_read_is_used_and_nothing_is_fetched(self):
        def refuse(url):
            raise AssertionError("fetched %s" % url)
        page = {"readable": True, "text": LONG + "\nThis position has been filled.\n"}
        got = closed.check("https://example.test/jobs/1", page=page, fetch=refuse, today=TODAY)
        self.assertEqual(got["state"], "closed")
        self.assertIn("position has been filled", got["how"])
        self.assertEqual(closed.check("https://example.test/jobs/1", page={"readable": True, "text": LONG},
                                      fetch=refuse, today=TODAY)["state"], "open")
        gone = {"readable": False, "text": "", "error": "HTTPError: HTTP Error 404: Not Found"}
        self.assertEqual(closed.check("https://example.test/jobs/1", page=gone, fetch=refuse,
                                      today=TODAY)["state"], "closed")

    def test_without_a_page_it_is_fetched_once(self):
        fetch = net({"https://example.test/jobs/2": (200, LONG)})
        self.assertEqual(closed.check("https://example.test/jobs/2", fetch=fetch, today=TODAY)["state"], "open")
        self.assertEqual(fetch.asked, ["https://example.test/jobs/2"])
        self.assertEqual(closed.check("https://example.test/jobs/3", fetch=net({}), today=TODAY)["state"], "closed")


def answers(states):
    """A check for batch.py: URL suffix -> (state, checked); anything else is unknown."""
    def check(url, page):
        for suffix, (state, day) in states.items():
            if url.endswith(suffix):
                return {"state": state, "how": "test says %s" % state, "checked": day}
        return {"state": "unknown", "how": "test does not say", "checked": "2026-10-03"}
    return check


def readable(url):
    return {"readable": True, "text": LONG, "error": None}


class ClosedRowsInABatch(JobsHomeTest):

    FEED = [posting("a1", "Hooli", "Software Engineer Intern", "Austin, TX", NEW),
            posting("b1", "Initech", "Software Engineer Intern", "Seattle, WA", NEW),
            posting("c1", "Globex", "Data Engineer Intern", "Chicago, IL", NEW)]

    def row(self, conn, company):
        return next(r for r in batch.status(now=epoch("2026-10-03"))["rows"] if r["company"] == company)

    def test_a_closed_row_is_marked_and_stops_counting(self):
        conn = self.conn()
        batch.prepare(conn, n=3, fetch=False, now=epoch("2026-10-03"))
        out = batch.read_postings(conn, fetch=readable, check=answers({"/b1": ("closed", "2026-10-03")}))
        self.assertEqual(out["closed"], 1)
        st = batch.status(now=epoch("2026-10-03"))
        b1 = self.row(conn, "Initech")
        self.assertEqual(b1["detail"]["closed"], {"state": "closed", "how": "test says closed",
                                                  "checked": "2026-10-03", "since": "2026-10-03"})
        self.assertNotIn(b1["position"], st["unreported"])
        self.assertEqual(len(st["unreported"]), 2)

    def test_a_closed_row_carries_to_the_bottom_without_taking_a_new_postings_place(self):
        conn = self.conn()
        batch.prepare(conn, n=2, fetch=False, now=epoch("2026-10-03"))            # Hooli and Initech, say
        first = [r["company"] for r in batch.status()["rows"]]
        shut = first[0]
        uid = {"Hooli": "a1", "Initech": "b1", "Globex": "c1"}[shut]
        batch.read_postings(conn, fetch=readable, check=answers({"/" + uid: ("closed", "2026-10-03")}))
        out = batch.prepare(conn, n=2, fetch=False, now=epoch("2026-10-04"))
        shown = [r["company"] for r in out["rows"] if r["status"] == "shown"]
        self.assertEqual(shown[-1], shut)                     # last, after the new posting
        self.assertEqual(len(shown), 3)                       # two open rows plus the closed one
        self.assertFalse(out["short"])

    def test_opening_a_row_asks_again_and_a_reopened_posting_comes_back(self):
        conn = self.conn()
        batch.prepare(conn, n=3, fetch=False, now=epoch("2026-10-03"))
        batch.read_postings(conn, fetch=readable, check=answers({"/b1": ("closed", "2026-10-03")}))
        pos = self.row(conn, "Initech")["position"]
        same = batch.check_row(conn, pos, check=answers({"/b1": ("closed", "2026-10-05")}))
        self.assertEqual((same["changed"], same["closed"]["since"], same["closed"]["checked"]),
                         (False, "2026-10-03", "2026-10-05"))
        again = batch.check_row(conn, pos, check=answers({"/b1": ("open", "2026-10-06")}))
        self.assertTrue(again["changed"])
        self.assertEqual((again["closed"]["state"], again["closed"]["since"]), ("open", None))
        self.assertIn(pos, batch.status()["unreported"])

    def test_an_unknown_answer_keeps_what_was_known(self):
        conn = self.conn()
        batch.prepare(conn, n=3, fetch=False, now=epoch("2026-10-03"))
        batch.read_postings(conn, fetch=readable, check=answers({"/b1": ("closed", "2026-10-03")}))
        pos = self.row(conn, "Initech")["position"]
        got = batch.check_row(conn, pos, check=answers({}))
        self.assertEqual((got["changed"], got["closed"]["state"]), (False, "closed"))

    def test_a_report_passes_over_a_closed_row(self):
        conn = self.conn()
        batch.prepare(conn, n=3, fetch=False, now=epoch("2026-10-03"))
        batch.read_postings(conn, fetch=readable, check=answers({"/b1": ("closed", "2026-10-03")}))
        pos = self.row(conn, "Initech")["position"]
        with mock.patch.object(batch.report, "report_applied",
                               lambda company, title, link="": {"app_id": "x-" + company, "counted": True,
                                                                "new": True, "daily": None}):
            out = batch.report_through(conn, 3)
        self.assertEqual(out["passed_over"], [pos])
        self.assertEqual(out["reported"], 2)

    def test_after_two_weeks_closed_it_leaves_and_the_search_box_says_why(self):
        conn = self.conn()
        batch.prepare(conn, n=3, fetch=False, now=epoch("2026-10-03"))
        batch.read_postings(conn, fetch=readable, check=answers({"/b1": ("closed", "2026-10-03")}))
        batch.prepare(conn, n=3, fetch=False, now=epoch("2026-10-16"))           # 13 days: still carried
        self.assertIn("Initech", [r["company"] for r in batch.status()["rows"] if r["status"] == "shown"])
        batch.prepare(conn, n=3, fetch=False, now=epoch("2026-10-17"))           # 14 days: gone
        self.assertNotIn("Initech", [r["company"] for r in batch.status()["rows"] if r["status"] == "shown"])
        why = batch.why_dropped(conn, "Initech")[0]["text"]
        self.assertIn("taken out because the posting closed", why)
        self.assertIn("closed since 2026-10-03", why)

    def test_the_search_box_mentions_a_closed_row_still_in_the_batch(self):
        conn = self.conn()
        batch.prepare(conn, n=3, fetch=False, now=epoch("2026-10-03"))
        batch.read_postings(conn, fetch=readable, check=answers({"/b1": ("closed", "2026-10-03")}))
        self.assertIn("looks closed (checked 2026-10-03", batch.why_dropped(conn, "Initech")[0]["text"])


if __name__ == "__main__":
    unittest.main()
