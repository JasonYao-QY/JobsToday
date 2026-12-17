# -*- coding: utf-8 -*-
"""Every row's eligibility at Prepare: jobs/batch.py check_postings, against a throwaway data folder.

His call, 2026-11-06: every row shows where it stands (sponsors, no sponsorship, not eligible) as soon as the
batch is fetched, not when he opens it, and a row that is not eligible stays in the list until he presses
Skip or prepares again, which returns it to the pool (2026-11-23). These tests walk that through the way
the window runs a Prepare: the batch, the postings read (read_postings, which hands over the pages it
fetched), then every row checked, then the list as the tab gets it.

No network and no real key: pages come from a fake fetch and the model's answers from a fake transport.
"""
import json
import os
import sys
import unittest
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import batch, verify                               # noqa: E402
from tests._jobs import NEW, NOW, JobsHomeTest, posting      # noqa: E402

BODY = ("About the role. You will build and ship software with a small team of engineers. ") * 6
SPONSORS = "Visa sponsorship is available for this role."
NO_SPONSOR = "Visa sponsorship is not available for this position."
CITIZENS = "This position requires U.S. citizenship."
JANUARY = "This internship starts in January 2027 and runs through the spring."


def url(uid):
    return "https://example.test/" + uid


def answer(said="unclear", evidence="", term=True):
    """The model's answer for one posting, in the shape verify.py asks for."""
    checks = {c: {"ok": True, "evidence": "ok"} for c in verify.CHECKS}
    checks["sponsorship"] = {"ok": None, "evidence": ""}
    if not term:
        checks["term"] = {"ok": False, "evidence": JANUARY}
    body = {"checks": checks, "work_auth": {"stance": said, "evidence": evidence}, "pay": None,
            "summary": "Read the posting."}
    return {"content": [{"type": "text", "text": json.dumps(body)}]}


class CheckHome(JobsHomeTest):
    """Five postings: one that sponsors, one that will not, one the verifier rules out on its term, one that
    says nothing, and one whose own words want a citizen (red before any model is asked)."""

    KEY = "sk-test-not-real"
    FEED = [posting("alder", "Alder Works", "Software Engineer Intern", "SF", NEW),
            posting("birch", "Birch Labs", "Software Engineer Intern", "SF", NEW),
            posting("cedar", "Cedar Systems", "Software Engineer Intern", "SF", NEW),
            posting("dogwood", "Dogwood Data", "Software Engineer Intern", "SF", NEW),
            posting("elm", "Elm Street", "Software Engineer Intern", "SF", NEW)]
    PAGES = {url("alder"): BODY + SPONSORS, url("birch"): BODY + NO_SPONSOR, url("cedar"): BODY + JANUARY,
             url("dogwood"): BODY, url("elm"): BODY + CITIZENS}
    ANSWERS = {"Alder Works": answer("sponsors", SPONSORS), "Birch Labs": answer("no_sponsorship", NO_SPONSOR),
               "Cedar Systems": answer(term=False), "Dogwood Data": answer(), "Fir Group": answer()}

    def setUp(self):
        super().setUp()
        self.pages = dict(self.PAGES)
        self.fetched, self.calls = [], []
        self.failing = {}                     # company -> the exception its call raises, once

    def fetch(self, u):
        self.fetched.append(u)
        if u not in self.pages:
            return {"url": u, "text": "", "readable": False, "error": "HTTPError: HTTP Error 403: Forbidden"}
        return {"url": u, "text": self.pages[u], "readable": True, "error": None}

    def transport(self, payload):
        company = payload["messages"][0]["content"].split("\n", 1)[0].replace("Company: ", "")
        self.calls.append(company)
        if company in self.failing:
            raise self.failing.pop(company)
        return self.ANSWERS[company]

    def run_prepare(self, conn, n=20, progress=None):
        """What the window's Prepare does. -> (prepare's answer, check_postings's answer)"""
        out = self.prepare(conn, n=n)
        pages = {}
        batch.read_postings(conn, fetch=self.fetch, pages=pages)
        chk = batch.check_postings(conn, fetch=self.fetch, transport=self.transport, pages=pages,
                                   progress=progress)
        return out, chk

    @staticmethod
    def listed():
        """The rows as the tab gets them, by company."""
        return {r["company"]: r for r in batch.status(now=NOW)["rows"]}


class EveryRowAtPrepare(CheckHome):

    def test_every_row_shows_where_it_stands_before_anything_is_opened(self):
        conn = self.conn()
        _, chk = self.run_prepare(conn)
        rows = self.listed()
        self.assertEqual({c: (r["stance"]["stance"], r["checked"]) for c, r in rows.items()},
                         {"Alder Works": ("green", True), "Birch Labs": ("yellow", True),
                          "Cedar Systems": ("red", True), "Dogwood Data": ("gray", True),
                          "Elm Street": ("red", False)})
        self.assertIn("term", rows["Cedar Systems"]["stance"]["why"])
        self.assertEqual((chk["verifier"], chk["rows"], chk["checked"], chk["failed"], chk["error"]),
                         ("llm", 4, 4, 0, None))
        self.assertEqual(chk["stances"], {"green": 1, "yellow": 1, "red": 2, "gray": 1})

    def test_each_page_is_fetched_once_and_a_row_red_already_is_not_paid_for(self):
        conn = self.conn()
        self.run_prepare(conn)
        self.assertEqual(sorted(self.fetched), sorted(self.PAGES))         # read_postings's fetch, reused
        self.assertEqual(sorted(self.calls), ["Alder Works", "Birch Labs", "Cedar Systems", "Dogwood Data"])

    def test_progress_counts_the_rows_up(self):
        conn = self.conn()
        seen = []
        self.run_prepare(conn, progress=lambda done, total: seen.append((done, total)))
        self.assertEqual(seen, [(1, 4), (2, 4), (3, 4), (4, 4)])

    def test_the_key_never_reaches_a_row_or_the_answer(self):
        conn = self.conn()
        out, chk = self.run_prepare(conn)
        self.assertNotIn(self.KEY, json.dumps(batch.status(now=NOW)) + json.dumps(chk))


class ARowThatIsNotEligible(CheckHome):

    def test_stays_in_its_place_until_he_skips_it_or_prepares_again(self):
        conn = self.conn()
        self.run_prepare(conn)
        b = batch.open_batch(conn)
        cedar = next(r for r in b["rows"] if r["company"] == "Cedar Systems")
        self.assertEqual((cedar["status"], cedar["stance"]["stance"], cedar["stance"]["blocked"]),
                         ("shown", "red", True))
        self.assertNotIn(cedar["position"], b["unreported"])                # does not count
        got = batch.report_through(conn, len(b["rows"]))
        self.assertIn(cedar["position"], got["passed_over"])                # and a report passes over it
        self.assertIn("Cedar Systems", self.companies(batch.open_batch(conn)))   # still in its place
        batch.skip(conn, [cedar["position"]])                               # Skip retires it for good
        self.assertNotIn("Cedar Systems", self.companies(batch.open_batch(conn)))
        out, _ = self.run_prepare(conn)                     # Elm, not skipped, goes back to the pool
        self.assertEqual((out["red_released"], out["red_back"]), (1, 1))
        self.assertEqual(self.companies(out), ["Elm Street"])               # still ranks, so it comes back
        self.assertEqual(self.listed()["Elm Street"]["stance"]["stance"], "red")   # read again: still red

    def test_he_can_count_it_anyway(self):
        conn = self.conn()
        self.run_prepare(conn)
        cedar = next(r for r in batch.open_batch(conn)["rows"] if r["company"] == "Cedar Systems")
        st = batch.keep_row(conn, cedar["position"])
        self.assertEqual((st["stance"], st["blocked"], st["kept"]), ("red", False, True))
        self.assertIn(cedar["position"], batch.open_batch(conn)["unreported"])


class WhatIsReadAgain(CheckHome):

    def test_an_answered_row_is_not_read_again_and_a_new_one_is(self):
        conn = self.conn()
        self.run_prepare(conn)
        self.assertEqual(len(self.calls), 4)
        # Nothing new, but the two red rows go back to the pool and still rank, so they come back. Cedar's
        # page reads the same, so its answer comes from the cache; Elm's own words rule it out, unpaid.
        out, chk = self.run_prepare(conn)
        self.assertEqual((out["red_released"], out["red_back"]), (2, 2))
        self.assertEqual((chk["rows"], chk["checked"], len(self.calls)), (1, 1, 4))
        batch.report_through(conn, 1)
        self.pages[url("fir")] = BODY + " The team builds payment systems in Go."   # its own text: the cache
        with open(os.path.join(batch.CACHE_DIR, "simplify.json"), "w", encoding="utf-8") as f:
            json.dump(self.FEED + [posting("fir", "Fir Group", "Software Engineer Intern", "SF", NEW)], f)
        out, chk = self.run_prepare(conn)
        self.assertTrue(out["created"])                                     # the open rows carried over
        self.assertEqual((chk["rows"], chk["checked"]), (2, 2))             # Fir, and Cedar back from the pool
        self.assertEqual(self.calls[4:], ["Fir Group"])                     # only the new posting was paid for

    def test_an_unreadable_page_is_tried_again_now_and_at_the_next_prepare(self):
        del self.pages[url("dogwood")]
        conn = self.conn()
        _, chk = self.run_prepare(conn)
        self.assertEqual((chk["rows"], chk["checked"], chk["failed"]), (4, 3, 1))
        self.assertEqual(self.fetched.count(url("dogwood")), 2)             # read_postings, then the retry
        self.assertNotIn("Dogwood Data", self.calls)                        # an unreadable page costs nothing
        row = self.listed()["Dogwood Data"]
        self.assertEqual((row["checked"], row["stance"]["stance"]), (False, "gray"))
        self.assertIn("could not be read", row["stance"]["why"])
        self.pages[url("dogwood")] = BODY                                   # the page answers now
        _, chk = self.run_prepare(conn)                     # Dogwood, and Cedar back from the pool (cached)
        self.assertEqual((chk["rows"], chk["checked"], chk["failed"]), (2, 2, 0))
        self.assertEqual(self.calls.count("Cedar Systems"), 1)
        self.assertTrue(self.listed()["Dogwood Data"]["checked"])

    def test_a_failed_call_is_not_remembered_and_is_made_again(self):
        self.failing["Dogwood Data"] = urllib.error.URLError("down")
        conn = self.conn()
        _, chk = self.run_prepare(conn)
        self.assertEqual((chk["checked"], chk["failed"]), (3, 1))
        row = self.listed()["Dogwood Data"]
        self.assertFalse(row["checked"])
        self.assertIn("Verifier call failed", row["detail"]["verdict"]["summary"])
        _, chk = self.run_prepare(conn)                     # Dogwood, and Cedar back from the pool (cached)
        self.assertEqual((chk["rows"], chk["checked"]), (2, 2))
        self.assertEqual(self.calls.count("Dogwood Data"), 2)
        self.assertEqual(self.calls.count("Cedar Systems"), 1)

    def test_one_row_that_blows_up_costs_only_itself(self):
        self.failing["Birch Labs"] = RuntimeError("boom")
        conn = self.conn()
        _, chk = self.run_prepare(conn)
        self.assertEqual((chk["checked"], chk["failed"]), (3, 1))
        self.assertIn("boom", chk["error"])
        birch = self.listed()["Birch Labs"]
        self.assertFalse(birch["checked"])
        self.assertEqual(birch["stance"]["stance"], "yellow")              # what the page said still stands


class WithoutAKey(CheckHome):

    KEY = ""

    def test_nothing_is_fetched_or_paid_for_and_the_page_colors_stand(self):
        conn = self.conn()
        self.prepare(conn)
        pages = {}
        batch.read_postings(conn, fetch=self.fetch, pages=pages)
        before = len(self.fetched)

        def never(payload):
            raise AssertionError("called the model with no key set")
        chk = batch.check_postings(conn, fetch=self.fetch, transport=never, pages=pages)
        self.assertEqual(len(self.fetched), before)
        self.assertEqual((chk["verifier"], chk["rows"], chk["checked"]), ("none", 0, 0))
        self.assertEqual(chk["stances"], {"green": 1, "yellow": 1, "red": 1, "gray": 2})

    def test_no_open_batch(self):
        conn = self.conn()
        self.assertEqual(batch.check_postings(conn, fetch=self.fetch)["rows"], 0)


if __name__ == "__main__":
    unittest.main()
