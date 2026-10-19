# -*- coding: utf-8 -*-
"""Skills-box lists on the rows of a batch, through jobs/batch.py's public functions.

A row whose application is on Workday or Oracle Cloud carries the skills to type into the form's Skills box:
at most ten, the ones the posting names first, all of them from the resume file. These tests pin where that list comes
from at each moment (before anything is read, after Prepare has read the postings, when he opens a row)
and that the reading costs no extra fetch.

No network and no key: pages come from a fake fetch, and the resume is a small file written into the
throwaway data folder.
"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import batch                                      # noqa: E402
from tests._jobs import NEW, JobsHomeTest, posting          # noqa: E402

WORKDAY = "https://acme.wd5.myworkdayjobs.com/Careers/job/Denver-CO/Software-Engineer-Intern_R1"
GREENHOUSE = "https://job-boards.greenhouse.io/globex/jobs/42"
ORACLE = "https://abcd.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/12345"

BODY = ("About the role. You will work with engineers on real systems and ship code that matters to the "
        "business. ") * 5
PAGES = {
    WORKDAY: BODY + "\nYou have used Python and SQL, and React on the front end. Docker is a plus.",
    GREENHOUSE: BODY + "\nYou have used Python and Kubernetes.",
}

PROFILE = {"name": "Ada Lovelace", "shared": [], "variants": {
    "SWE": ["Skills: Python, SQL, TypeScript, JavaScript, C++, Kotlin; Flask, REST, MySQL, React, Bootstrap; "
            "Docker, AWS, Kafka"]}}


def at(uid, company, url):
    """A feed row whose apply link is `url`."""
    return dict(posting(uid, company, "Software Engineer Intern", "Denver, CO", NEW), url=url)


def fake_fetch(pages=None, calls=None):
    pages = PAGES if pages is None else pages

    def fetch(url):
        if calls is not None:
            calls.append(url)
        if url not in pages:
            return {"url": url, "text": "", "readable": False, "error": "HTTPError: HTTP Error 403"}
        return {"url": url, "text": pages[url], "readable": True, "error": None}
    return fetch


class SkillsHome(JobsHomeTest):

    FEED = [at("wd", "Acme Widgets", WORKDAY), at("gh", "Globex", GREENHOUSE)]
    RESUME = PROFILE

    def setUp(self):
        super().setUp()
        if self.RESUME is not None:
            with open(batch.PROFILE_PATH, "w", encoding="utf-8") as f:
                json.dump(self.RESUME, f)

    def row(self, conn, company):
        return next(r for r in batch.open_batch(conn)["rows"] if r["company"] == company)

    @staticmethod
    def names(found, **where):
        return [s["name"] for s in found["skills"] if all(s[k] == v for k, v in where.items())]


class WhichRows(SkillsHome):

    FEED = SkillsHome.FEED + [at("oc", "Initech", ORACLE)]

    def test_only_an_application_with_a_skills_box_gets_a_skills_list(self):
        conn = self.conn()
        self.prepare(conn)
        batch.read_postings(conn, fetch=fake_fetch(dict(PAGES, **{ORACLE: PAGES[GREENHOUSE]})))
        self.assertEqual(self.row(conn, "Acme Widgets")["skills_form"], "Workday")
        self.assertIn("skills", self.row(conn, "Acme Widgets")["detail"])
        oracle = self.row(conn, "Initech")
        self.assertEqual(oracle["skills_form"], "Oracle")
        self.assertEqual(oracle["detail"]["skills"]["read"], "page")
        self.assertEqual(self.names(oracle["detail"]["skills"], posting=True), ["Python"])
        self.assertIsNone(self.row(conn, "Globex")["skills_form"])
        self.assertNotIn("skills", self.row(conn, "Globex")["detail"])


class SkillsOnRows(SkillsHome):

    # ---- before anything is read ----

    def test_before_the_posting_is_read_the_row_shows_the_resumes_own_list(self):
        conn = self.conn()
        self.prepare(conn)
        found = self.row(conn, "Acme Widgets")["detail"]["skills"]
        self.assertEqual((found["read"], found["matched"]), (None, 0))
        self.assertEqual(self.names(found)[:3], ["Python", "SQL", "TypeScript"])
        self.assertEqual(len(found["skills"]), 10)
        self.assertIn("has not been read yet", found["note"])

    def test_that_list_is_worked_out_on_reading_and_not_stored(self):
        conn = self.conn()
        out = self.prepare(conn)
        stored = conn.execute("SELECT detail FROM shown WHERE batch_id=?", (out["batch_id"],)).fetchall()
        self.assertTrue(all("skills" not in json.loads(r["detail"]) for r in stored))
        self.assertIn("skills", batch.status()["rows"][0]["detail"])        # status() shows it all the same

    # ---- Prepare reads the posting ----

    def test_reading_the_postings_puts_the_postings_skills_first(self):
        conn = self.conn()
        self.prepare(conn)
        batch.read_postings(conn, fetch=fake_fetch())
        found = self.row(conn, "Acme Widgets")["detail"]["skills"]
        self.assertEqual(found["read"], "page")
        self.assertEqual(self.names(found, posting=True), ["Python", "SQL", "React", "Docker"])
        self.assertEqual(self.names(found, posting=False)[:2], ["TypeScript", "JavaScript"])
        self.assertEqual((found["matched"], len(found["skills"]), found["variant"]), (4, 10, "SWE"))

    def test_the_skills_come_from_the_same_fetch_as_the_pay(self):
        conn, calls = self.conn(), []
        self.prepare(conn)
        out = batch.read_postings(conn, fetch=fake_fetch(calls=calls))
        self.assertEqual(sorted(calls), sorted([WORKDAY, GREENHOUSE]))      # one fetch a row, not two
        self.assertEqual(out["fetched"], 2)
        del calls[:]
        batch.read_postings(conn, fetch=fake_fetch(calls=calls))
        self.assertEqual(calls, [])                                         # and nothing is read twice

    def test_a_page_that_could_not_be_read_leaves_the_resumes_list_and_is_tried_again(self):
        conn, calls = self.conn(), []
        self.prepare(conn)
        batch.read_postings(conn, fetch=fake_fetch({}))                     # every site refuses
        found = self.row(conn, "Acme Widgets")["detail"]["skills"]
        self.assertEqual((found["read"], found["matched"]), ("unreadable", 0))
        self.assertIn("could not be read", found["note"])
        self.assertEqual(self.names(found)[:2], ["Python", "SQL"])
        batch.read_postings(conn, fetch=fake_fetch(calls=calls))            # the site answers this time
        self.assertIn(WORKDAY, calls)
        self.assertEqual(self.row(conn, "Acme Widgets")["detail"]["skills"]["read"], "page")

    def test_a_row_read_before_this_feature_is_read_once_more_for_its_skills(self):
        conn, calls = self.conn(), []
        out = self.prepare(conn)
        batch.read_postings(conn, fetch=fake_fetch())
        for r in batch.open_batch(conn)["rows"]:                # what a row stored before today looks like
            detail = {k: v for k, v in r["detail"].items() if k not in ("skills", "workauth")}
            conn.execute("UPDATE shown SET detail=? WHERE batch_id=? AND position=?",
                         (json.dumps(detail), out["batch_id"], r["position"]))
        pay_before = self.row(conn, "Acme Widgets")["detail"]["pay"]
        batch.read_postings(conn, fetch=fake_fetch(calls=calls))
        self.assertIn(WORKDAY, calls)
        after = self.row(conn, "Acme Widgets")["detail"]
        self.assertEqual(after["skills"]["read"], "page")
        self.assertEqual(after["pay"], pay_before)                          # its pay is left alone

    def test_a_carried_row_keeps_its_skills_and_is_not_fetched_again(self):
        conn, calls = self.conn(), []
        self.prepare(conn, n=5)
        batch.read_postings(conn, fetch=fake_fetch())
        batch.skip(conn, [self.row(conn, "Globex")["position"]])
        late = "https://job-boards.greenhouse.io/hooli/jobs/7"
        with open(os.path.join(batch.CACHE_DIR, "simplify.json"), "w", encoding="utf-8") as f:
            json.dump(self.FEED + [at("late", "Hooli", late)], f)
        nxt = self.prepare(conn, n=5)
        self.assertEqual(self.companies(nxt), ["Acme Widgets", "Hooli"])
        self.assertEqual(self.row(conn, "Acme Widgets")["detail"]["skills"]["read"], "page")
        batch.read_postings(conn, fetch=fake_fetch(calls=calls))
        self.assertEqual(calls, [late])

    # ---- opening a row ----

    def test_opening_a_row_reads_its_posting_for_the_skills(self):
        conn, calls = self.conn(), []
        self.prepare(conn)
        position = self.row(conn, "Acme Widgets")["position"]
        found = batch.skills_row(conn, position, fetch=fake_fetch(calls=calls))
        self.assertEqual(calls, [WORKDAY])
        self.assertEqual((found["read"], self.names(found, posting=True)),
                         ("page", ["Python", "SQL", "React", "Docker"]))
        self.assertEqual(self.row(conn, "Acme Widgets")["detail"]["skills"], found)     # and it is kept

    def test_asking_for_the_skills_of_a_row_that_is_not_on_workday_is_refused(self):
        conn = self.conn()
        self.prepare(conn)
        with self.assertRaises(ValueError) as e:
            batch.skills_row(conn, self.row(conn, "Globex")["position"], fetch=fake_fetch())
        self.assertIn("not a Workday or Oracle application", str(e.exception))
        with self.assertRaises(ValueError):
            batch.skills_row(conn, 99, fetch=fake_fetch())

    def test_a_row_he_has_dealt_with_is_not_given_a_list(self):
        conn = self.conn()
        self.prepare(conn)
        batch.skip(conn, [self.row(conn, "Acme Widgets")["position"]])
        skipped = next(r for r in batch.status()["rows"] if r["company"] == "Acme Widgets")
        self.assertNotIn("skills", skipped["detail"])


class SkillsFromAVerifiedRow(SkillsHome):
    """With a key, opening a row verifies it. The verifier is handed the page, so the skills are read off
    the same fetch."""

    KEY = "test-key"

    @staticmethod
    def transport(payload):
        answer = {"checks": {}, "pay": "$40 per hour", "summary": "Read."}
        return {"content": [{"type": "text", "text": json.dumps(answer)}]}

    def test_verifying_a_workday_row_sets_its_skills_from_the_page_the_verifier_read(self):
        conn, calls = self.conn(), []
        self.prepare(conn)
        position = self.row(conn, "Acme Widgets")["position"]
        batch.verify_row(conn, position, fetch=fake_fetch(calls=calls), transport=self.transport)
        self.assertEqual(calls, [WORKDAY])
        found = self.row(conn, "Acme Widgets")["detail"]["skills"]
        self.assertEqual((found["read"], found["matched"]), ("page", 4))
        del calls[:]
        batch.read_postings(conn, fetch=fake_fetch(calls=calls))
        self.assertEqual(calls, [GREENHOUSE])                # the verified row has nothing left to read

    def test_a_page_that_cannot_be_read_a_second_time_does_not_undo_the_first_reading(self):
        conn = self.conn()
        self.prepare(conn)
        pages = dict(PAGES)
        pages[WORKDAY] += "\nVisa sponsorship is not available for this position."
        batch.read_postings(conn, fetch=fake_fetch(pages=pages))
        position = self.row(conn, "Acme Widgets")["position"]
        batch.verify_row(conn, position, fetch=fake_fetch(pages={}), transport=self.transport)  # refused this time
        detail = self.row(conn, "Acme Widgets")["detail"]
        self.assertIs(detail["verdict"]["readable"], False)
        self.assertEqual((detail["skills"]["read"], detail["skills"]["matched"]), ("page", 4))
        self.assertEqual((detail["workauth"]["read"], detail["workauth"]["kind"]), ("page", "sponsorship"))
        found = batch.skills_row(conn, position, fetch=fake_fetch(pages={}))                    # and again
        self.assertEqual((found["read"], found["matched"]), ("page", 4))


class NoResumeFile(SkillsHome):
    """The skills are his resume's. Without the file there is nothing to suggest, and nothing is fetched
    in the hope of suggesting it."""

    RESUME = None
    FEED = [at("wd", "Acme Widgets", WORKDAY)]

    def test_a_workday_row_has_no_list_and_says_nothing_untrue(self):
        conn = self.conn()
        self.prepare(conn)
        batch.read_postings(conn, fetch=fake_fetch())
        row = self.row(conn, "Acme Widgets")
        self.assertEqual(row["skills_form"], "Workday")
        self.assertNotIn("skills", row["detail"])

    def test_the_page_is_not_fetched_again_and_again_for_skills_that_cannot_be_set(self):
        conn, calls = self.conn(), []
        self.prepare(conn)
        batch.read_postings(conn, fetch=fake_fetch())
        batch.read_postings(conn, fetch=fake_fetch(calls=calls))
        self.assertEqual(calls, [])

    def test_asking_for_one_rows_skills_says_what_is_missing(self):
        conn = self.conn()
        self.prepare(conn)
        with self.assertRaises(ValueError) as e:
            batch.skills_row(conn, 1, fetch=fake_fetch())
        self.assertIn("resume.json", str(e.exception))


if __name__ == "__main__":
    unittest.main()
