# -*- coding: utf-8 -*-
"""jobs/verify.py: where a posting is fetched from, how its page is read, what the model's answer means, and
what is cached. No network and no API calls: transports and fetchers are fakes.

A Workday posting is drawn by JavaScript, so its page holds no text. The same description is served as JSON
one path away, and that is what gets fetched. Pinned here: every shape of Workday link the feed carries is
turned into that address, nothing else is touched, and the JSON comes back as the posting's text.
"""
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import verify             # noqa: E402

JSON = "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Careers/job/Denver-CO/Software-Engineer-Intern_R1"
SHARED = "https://wd3.myworkdaysite.com/wday/cxs/acme/Careers/job/Denver-CO/Software-Engineer-Intern_R1"


class WhereAWorkdayPostingIsRead(unittest.TestCase):

    def test_the_tenants_own_host(self):
        self.assertEqual(
            verify.page_url("https://acme.wd5.myworkdayjobs.com/Careers/job/Denver-CO/Software-Engineer-Intern_R1"),
            (JSON, "workday"))

    def test_a_locale_in_front_in_either_case(self):
        for locale in ("en-US", "en-us", "fr-CA"):
            url = "https://acme.wd5.myworkdayjobs.com/%s/Careers/job/Denver-CO/Software-Engineer-Intern_R1" % locale
            self.assertEqual(verify.page_url(url), (JSON, "workday"), locale)

    def test_the_shared_host_with_the_tenant_in_the_path(self):
        for prefix in ("", "en-US/", "en-us/"):
            url = ("https://wd3.myworkdaysite.com/%srecruiting/acme/Careers/job/Denver-CO/"
                   "Software-Engineer-Intern_R1" % prefix)
            self.assertEqual(verify.page_url(url), (SHARED, "workday"), prefix)

    def test_what_follows_the_posting_is_dropped(self):
        for tail in ("?source=LinkedIn", "#apply", "?utm_source=feed&ref=x#top"):
            url = "https://acme.wd5.myworkdayjobs.com/Careers/job/Denver-CO/Software-Engineer-Intern_R1" + tail
            self.assertEqual(verify.page_url(url), (JSON, "workday"), tail)

    def test_everything_else_is_fetched_as_it_stands(self):
        for url in ("https://boards.greenhouse.io/acme/jobs/1",
                    "https://acme.wd5.myworkdayjobs.com/Careers",                 # the search page, not a posting
                    "https://wd3.myworkdaysite.com/recruiting/acme/Careers",
                    "https://example.test/?next=https://acme.wd5.myworkdayjobs.com/Careers/job/x/y_R1",
                    "", None):
            self.assertEqual(verify.page_url(url), (url, "html"), url)


ORACLE = "https://abcd.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/12345"
ORACLE_JSON = ("https://abcd.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails"
               "?expand=all&onlyData=true&finder=ById%3BId%3D%2212345%22%2CsiteNumber%3DCX_1")


class WhereAnOracleCloudPostingIsRead(unittest.TestCase):
    """Oracle Recruiting Cloud's candidate site is a JavaScript app too; its REST resource carries the
    requisition, found by its id and the site's number."""

    def test_the_candidate_site_link_becomes_the_requisition_resource(self):
        preview = ORACLE.replace("/job/", "/requisitions/preview/")
        for url in (ORACLE, ORACLE + "?utm_source=feed", preview):
            self.assertEqual(verify.page_url(url), (ORACLE_JSON, "oracle"), url)

    def test_other_oracle_pages_are_fetched_as_they_stand(self):
        url = "https://abcd.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/jobs"
        self.assertEqual(verify.page_url(url), (url, "html"))


class _Reply(object):
    def __init__(self, body):
        self.body, self.headers = body, {"Content-Type": "application/json; charset=utf-8"}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return self.body


class TheJsonIsThePosting(unittest.TestCase):

    def _open(self, body):
        asked = []

        def opener(request, timeout=None):
            asked.append((request.full_url, request.get_header("Accept")))
            return _Reply(body)
        return opener, asked

    def test_both_hosts_give_the_postings_text(self):
        body = json.dumps({"jobPostingInfo": {
            "title": "Software Engineer Intern", "location": "Denver, CO", "timeType": "Full time",
            "jobDescription": "<p>Build services in Python.</p><ul><li>SQL and Spark</li></ul>" + "<p>More.</p>" * 80,
        }}).encode("utf-8")
        for url, fetched in (
                ("https://acme.wd5.myworkdayjobs.com/en-us/Careers/job/Denver-CO/Software-Engineer-Intern_R1", JSON),
                ("https://wd3.myworkdaysite.com/recruiting/acme/Careers/job/Denver-CO/Software-Engineer-Intern_R1",
                 SHARED)):
            opener, asked = self._open(body)
            page = verify.page_text(url, opener=opener)
            self.assertEqual(asked, [(fetched, "application/json")])
            self.assertEqual((page["kind"], page["readable"], page["error"]), ("workday", True, None))
            self.assertTrue(page["text"].startswith("Software Engineer Intern\nDenver, CO\nFull time\n"))
            self.assertIn("Build services in Python.\nSQL and Spark", page["text"])
            self.assertNotIn("<", page["text"])

    def test_a_reply_that_is_not_a_posting_is_reported_unreadable(self):
        for body in (b"<html>Sign in</html>", b"{}", b'{"jobPostingInfo": null}', b"[]"):
            opener, _ = self._open(body)
            page = verify.page_text(
                "https://acme.wd5.myworkdayjobs.com/Careers/job/Denver-CO/Software-Engineer-Intern_R1",
                opener=opener)
            self.assertFalse(page["readable"], body)
            self.assertEqual(page["text"], "")
            self.assertIn("no readable posting text", page["error"])


    def test_an_oracle_requisition_gives_its_title_duties_and_qualifications(self):
        body = json.dumps({"items": [{
            "Title": "Software Engineer Intern", "PrimaryLocation": "Austin, TX",
            "ExternalDescriptionStr": "<p>Join the platform team.</p>" + "<p>More about us.</p>" * 30,
            "ExternalResponsibilitiesStr": "<ul><li>Build services in Go</li></ul>",
            "ExternalQualificationsStr": "<p>Python and SQL.</p><p>Kubernetes is a plus.</p>",
            "skills": [{"Skill": "Docker"}, {"Name": "Terraform"}, "junk"],
        }], "count": 1}).encode("utf-8")
        opener, asked = self._open(body)
        page = verify.page_text(ORACLE, opener=opener)
        self.assertEqual(asked, [(ORACLE_JSON, "application/json")])
        self.assertEqual((page["kind"], page["readable"], page["error"]), ("oracle", True, None))
        self.assertTrue(page["text"].startswith("Software Engineer Intern\nAustin, TX\nJoin the platform team."))
        for bit in ("Build services in Go", "Python and SQL.\nKubernetes is a plus.", "Skills: Docker, Terraform"):
            self.assertIn(bit, page["text"])

    def test_an_oracle_reply_without_the_requisition_is_unreadable(self):
        for body in (b'{"items": [], "count": 0}', b"{}", b"<html></html>"):
            opener, _ = self._open(body)
            page = verify.page_text(ORACLE, opener=opener)
            self.assertFalse(page["readable"], body)
            self.assertEqual(page["text"], "")


class WhoIsChecked(unittest.TestCase):
    """His degree, school and graduation are his own facts: they come from .env, never from the source."""

    def test_the_candidate_line_comes_from_the_env_file(self):
        with mock.patch.object(verify.env, "get", return_value="Master's student (M.S., Analytical University), "
                                                              "graduating May 2028"):
            self.assertIn("- Master's student (M.S., Analytical University), graduating May 2028.\n",
                          verify.system_prompt())
        with mock.patch.object(verify.env, "get", return_value=""):
            self.assertIn("- Master's student (graduation date not given).\n", verify.system_prompt())


class TheVerdictsStance(unittest.TestCase):
    """The verifier's answer under the 2026-10-19 rules: only a red-class failure makes eligible False, and
    its work-authorization stance stands only as far as its own quote bears it out. Fictional postings."""

    def answer(self, checks=None, work_auth=None):
        base = {c: {"ok": True, "evidence": ""} for c in verify.CHECKS}
        base.update(checks or {})
        body = {"checks": base, "pay": None, "summary": "Read."}
        if work_auth is not None:
            body["work_auth"] = work_auth
        return verify.LLMVerifier("k", transport=lambda p: None).parse(
            {"content": [{"type": "text", "text": json.dumps(body)}]})

    def test_failing_sponsorship_alone_does_not_make_it_ineligible(self):
        v = self.answer({"sponsorship": {"ok": False, "evidence": "Visa sponsorship is not available."}},
                        {"stance": "no_sponsorship", "evidence": "Visa sponsorship is not available."})
        self.assertIs(v["eligible"], True)
        self.assertEqual(v["stance"]["stance"], "yellow")

    def test_a_citizenship_rule_or_a_hard_gate_does(self):
        v = self.answer({"citizenship": {"ok": False, "evidence": "U.S. citizenship required."}},
                        {"stance": "not_eligible", "evidence": "U.S. citizenship required."})
        self.assertEqual((v["eligible"], v["stance"]["stance"]), (False, "red"))
        self.assertIs(self.answer({"graduation": {"ok": False, "evidence": "Graduating by May 2027."}})["eligible"], False)

    def test_f1_students_excluded_by_name_is_red(self):
        q = "Students on CPT or OPT are not eligible for this program."
        v = self.answer(work_auth={"stance": "not_eligible", "evidence": q})
        self.assertEqual((v["eligible"], v["stance"]["stance"], v["stance"]["evidence"]), (False, "red", q))

    def test_a_red_answer_its_quote_does_not_bear_out_is_not_red(self):
        v = self.answer(work_auth={"stance": "not_eligible",
                                   "evidence": "All applicants must be authorized to work in the United States."})
        self.assertEqual(v["stance"]["stance"], "gray")
        self.assertIs(v["eligible"], True)

    def test_green_stands_when_the_quote_is_not_worse(self):
        v = self.answer(work_auth={"stance": "sponsors", "evidence": "CPT/OPT candidates welcome."})
        self.assertEqual(v["stance"]["stance"], "green")

    def test_the_name_carries_the_new_prompt_and_the_current_small_model(self):
        name = verify.LLMVerifier("k").name
        self.assertTrue(name.endswith("/p2"), name)
        self.assertIn("haiku-5-5", name)

    def test_the_answer_has_the_whole_budget(self):
        sent = []
        verify.LLMVerifier("k", transport=lambda p: sent.append(p) or {"content": []}).verify(
            {"company": "Acme", "title": "Intern"}, "Posting text.")
        self.assertEqual(sent[0]["thinking"], {"type": "disabled"})     # thinking would eat the budget
        self.assertGreaterEqual(sent[0]["max_tokens"], 1200)


LONG = ("This internship is for Summer 2027 in New York. Open to Master's students "
        "graduating between December 2026 and June 2028. ") * 8


class _Resp(object):
    def __init__(self, body, ct="text/html; charset=utf-8"):
        self._b = body.encode("utf-8") if isinstance(body, str) else body
        self.headers = {"Content-Type": ct}

    def read(self, n=-1):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_for(body, ct="text/html; charset=utf-8", seen=None):
    def _open(req, timeout=None):
        if seen is not None:
            seen.append(req.full_url)
        if isinstance(body, Exception):
            raise body
        return _Resp(body, ct)
    return _open


class PageText(unittest.TestCase):

    def test_html_strips_scripts_and_keeps_blocks(self):
        body = ("<html><head><title>x</title><script>var a=1;</script></head><body>"
                "<h1>SWE Intern</h1><p>%s</p><style>p{}</style></body></html>" % LONG)
        p = verify.page_text("https://x.example/job", opener=opener_for(body))
        self.assertTrue(p["readable"])
        self.assertNotIn("var a", p["text"])
        self.assertTrue(p["text"].startswith("SWE Intern\n"))

    def test_json_ld_is_used_when_the_page_is_a_shell(self):
        ld = {"@type": "JobPosting", "description": "&lt;p&gt;%s&lt;/p&gt;" % LONG,
              "baseSalary": {"value": {"minValue": 45, "unitText": "HOUR"}}}
        body = ('<html><body><div id="root"></div><script type="application/ld+json">%s'
                '</script></body></html>' % json.dumps(ld))
        p = verify.page_text("https://jobs.ashbyhq.com/x/1", opener=opener_for(body))
        self.assertTrue(p["readable"])
        self.assertIn("Master's students", p["text"])
        self.assertIn("minValue", p["text"])

    def test_js_shell_is_unreadable_not_a_guess(self):
        p = verify.page_text("https://x.example/job",
                             opener=opener_for("<html><body><div id=app></div></body></html>"))
        self.assertFalse(p["readable"])
        self.assertIn("no readable posting text", p["error"])

    def test_network_error_is_a_result(self):
        p = verify.page_text("https://x.example/job",
                             opener=opener_for(urllib.error.URLError("offline")))
        self.assertFalse(p["readable"])
        self.assertIn("URLError", p["error"])


def answer(checks, pay="$45/hr", summary="ok"):
    full = {c: {"ok": True, "evidence": "fine"} for c in verify.CHECKS}
    full.update(checks)
    return {"content": [{"type": "text", "text": "Here:\n" + json.dumps(
        {"checks": full, "pay": pay, "summary": summary})}]}


class LLM(unittest.TestCase):

    def test_all_pass(self):
        sent = []
        v = verify.LLMVerifier("sk-test", transport=lambda p: sent.append(p) or answer({}))
        out = v.verify({"company": "Acme", "title": "SWE Intern", "city": "NYC"}, LONG)
        self.assertIs(out["eligible"], True)
        self.assertEqual(out["pay"], "$45/hr")
        self.assertIn("Posting text:", sent[0]["messages"][0]["content"])
        self.assertNotIn("sk-test", json.dumps(sent[0]))

    def test_one_false_rules_out(self):
        v = verify.LLMVerifier("k", transport=lambda p: answer(
            {"citizenship": {"ok": False, "evidence": "Must be a US citizen"}}))
        out = v.verify({}, LONG)
        self.assertIs(out["eligible"], False)
        self.assertEqual(out["checks"]["citizenship"]["evidence"], "Must be a US citizen")

    def test_silence_is_unknown_not_pass(self):
        # Silence on a check that can rule a posting out. Sponsorship alone no longer can (see TheVerdictsStance).
        v = verify.LLMVerifier("k", transport=lambda p: answer(
            {"citizenship": {"ok": None, "evidence": ""}}))
        self.assertIsNone(v.verify({}, LONG)["eligible"])

    def test_garbage_answer(self):
        v = verify.LLMVerifier("k", transport=lambda p: {"content": [{"type": "text",
                                                                      "text": "sorry"}]})
        out = v.verify({}, LONG)
        self.assertIsNone(out["eligible"])
        self.assertTrue(out["transient"])

    def test_key_never_in_repr_and_required(self):
        self.assertNotIn("sk-secret", repr(verify.LLMVerifier("sk-secret")))
        with self.assertRaises(ValueError):
            verify.LLMVerifier("")

    def test_name_tracks_model_and_prompt(self):
        a = verify.LLMVerifier("k", model="m1").name
        b = verify.LLMVerifier("k", model="m2").name
        self.assertNotEqual(a, b)


class CachedPath(unittest.TestCase):

    def setUp(self):
        self.cache, self.calls = {}, 0

    def get(self, h, n):
        return self.cache.get((h, n))

    def put(self, h, n, v, url):
        self.cache[(h, n)] = v

    def fetch(self, text):
        return lambda url: {"url": url, "fetched": url, "kind": "html", "text": text,
                            "readable": len(text) >= verify.MIN_TEXT, "error": None}

    def counting(self, checks=None):
        def t(p):
            self.calls += 1
            return answer(checks or {})
        return verify.LLMVerifier("k", transport=t)

    def test_second_call_is_free(self):
        v = self.counting()
        e = {"url": "u"}
        a = verify.verify(e, v, self.get, self.put, fetch=self.fetch(LONG))
        b = verify.verify(e, v, self.get, self.put, fetch=self.fetch(LONG + "  "))
        self.assertEqual(self.calls, 1)
        self.assertFalse(a["cached"])
        self.assertTrue(b["cached"])
        self.assertEqual(a["page_hash"], b["page_hash"])     # whitespace-insensitive

    def test_edited_posting_is_reverified(self):
        v = self.counting()
        verify.verify({"url": "u"}, v, self.get, self.put, fetch=self.fetch(LONG))
        verify.verify({"url": "u"}, v, self.get, self.put,
                      fetch=self.fetch(LONG + " US citizens only."))
        self.assertEqual(self.calls, 2)

    def test_unreadable_is_not_cached_or_paid_for(self):
        v = self.counting()
        out = verify.verify({"url": "u"}, v, self.get, self.put, fetch=self.fetch("tiny"))
        self.assertFalse(out["readable"])
        self.assertEqual(self.calls, 0)
        self.assertEqual(self.cache, {})

    def test_transient_failure_is_not_cached(self):
        def boom(p):
            raise urllib.error.URLError("down")
        v = verify.LLMVerifier("k", transport=boom)
        out = verify.verify({"url": "u"}, v, self.get, self.put, fetch=self.fetch(LONG))
        self.assertIsNone(out["eligible"])
        self.assertEqual(self.cache, {})

    def test_null_verifier(self):
        out = verify.verify({"url": "u"}, verify.NullVerifier(), self.get, self.put,
                            fetch=self.fetch(LONG))
        self.assertIsNone(out["eligible"])
        self.assertEqual(self.cache, {})



class UnreadablePage(unittest.TestCase):
    """403 from a job board is the common case, so the line he reads for it has to be a sentence, and it
    must not repeat itself: summary and error used to be the same string and the tab printed both."""

    def test_the_summary_reads_as_a_sentence_and_differs_from_the_raw_reason(self):
        v = verify.verify({"url": "https://x.test/j", "company": "A", "title": "B"},
                     verify.NullVerifier(),
                     lambda h, n: None, lambda h, n, verdict, url: None,
                     fetch=lambda u: {"readable": False, "text": "", "error": "HTTP Error 403: Forbidden"})
        self.assertEqual(v["summary"], "Could not read the posting: HTTP Error 403: Forbidden.")
        self.assertEqual(v["error"], "HTTP Error 403: Forbidden")
        self.assertIn(v["error"], v["summary"])      # so the page knows to print one, not both
        self.assertFalse(v["readable"])


class WhatCountsAsAnAnswer(unittest.TestCase):
    """verify.answered decides which rows Prepare has the verifier read: only a whole answer about a page
    that was read counts, so a failure is tried again and an answer is never paid for twice."""

    PAGE = {"readable": True, "text": "Summer 2027 internship in New York. " * 20, "error": None}

    def run_verify(self, transport, page=None):
        cache = {}
        v = verify.verify({"url": "https://x.test/j", "company": "A", "title": "B"},
                          verify.LLMVerifier("k", transport=transport),
                          lambda h, n: cache.get((h, n)), lambda h, n, verdict, url: cache.update({(h, n): verdict}),
                          fetch=lambda u: page or self.PAGE)
        return v, cache

    def test_an_answer_counts_and_so_does_its_cached_copy(self):
        reply = {"content": [{"type": "text", "text": json.dumps({"checks": {}, "summary": "Read."})}]}
        v, cache = self.run_verify(lambda p: reply)
        self.assertTrue(verify.answered(v))
        self.assertTrue(all(verify.answered(c) for c in cache.values()))

    def test_nothing_else_does(self):
        def down(p):
            raise urllib.error.URLError("down")
        failed, cache = self.run_verify(down)
        self.assertEqual(cache, {})
        garbled, _ = self.run_verify(lambda p: {"content": [{"type": "text", "text": "no json here"}]})
        unreadable, _ = self.run_verify(lambda p: self.fail("a page that was not read was sent to the model"),
                                        page={"readable": False, "text": "", "error": "HTTP Error 403"})
        null = verify.NullVerifier().verify({}, "")
        for v in (None, {}, failed, garbled, unreadable, null, dict(null, readable=True, page_hash="h")):
            self.assertFalse(verify.answered(v), v)

    def test_a_verdict_stored_before_this_was_asked(self):
        # Verdicts stored on rows in October carry no new field; their own summary says whether they answered.
        old = {"eligible": True, "readable": True, "page_hash": "h", "summary": "Open to master's students.",
               "verifier": "llm/claude-haiku-5-5/p2", "cached": False, "error": None}
        self.assertTrue(verify.answered(old))
        self.assertFalse(verify.answered(dict(old, summary="Verifier call failed: HTTP 529: Overloaded.")))


if __name__ == "__main__":
    unittest.main()
