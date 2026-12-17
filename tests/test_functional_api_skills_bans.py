# -*- coding: utf-8 -*-
"""The window's side of Workday skills and the do-not-apply list: the Api the page calls, driven without a
window, against a throwaway data folder.

Nothing is decided in the Api, so nothing about the rules is tested here. What is tested is the wiring:
that what the page needs arrives in the payloads it reads, and that what the page sends is acted on.
"""
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import daily                                                # noqa: E402
import inbox                                                # noqa: E402
import mail                                                 # noqa: E402
import report                                               # noqa: E402
import today_gui                                            # noqa: E402
import tracker                                              # noqa: E402
from jobs import batch, state                               # noqa: E402
from tests._jobs import NEW, NOW, JobsHomeTest, posting     # noqa: E402

WORKDAY = "https://acme.wd5.myworkdayjobs.com/Careers/job/Denver-CO/Software-Engineer-Intern_R1"
CITIZENS = "This position requires U.S. citizenship."
PAGE = ("About the role. You will work with engineers on real systems and ship code that matters. " * 5
        + "\nYou have used Python and SQL.\n" + CITIZENS)


def fetch(url, timeout=None):
    return {"url": url, "text": PAGE, "readable": True, "error": None}


class ApiHome(JobsHomeTest):

    FEED = [dict(posting("wd", "Acme Widgets", "Software Engineer Intern", "Denver, CO", NEW), url=WORKDAY)]

    def setUp(self):
        super().setUp()
        for target, name, value in [(today_gui, "APP_DIR", self.home), (report, "APP_DIR", self.home),
                                    (mail, "APP_DIR", self.home),
                                    (mail, "CONFIG_FILE", os.path.join(self.home, "config.json")),
                                    (inbox, "INBOX_FILE", os.path.join(self.home, "inbox.json")),
                                    (daily, "DAILY_FILE", os.path.join(self.home, "daily.json")),
                                    (today_gui, "log", lambda msg: None),       # the real one writes gui.log
                                    (batch.verify, "page_text", fetch)]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        with open(batch.PROFILE_PATH, "w", encoding="utf-8") as f:
            json.dump({"variants": {"SWE": ["Skills: Python, SQL, TypeScript"]}}, f)
        self.api = today_gui.Api()

    def applied_and_rejected(self):
        """One Workday posting applied to through the tab before its page was read, the page read after
        (it wants a citizen: red), then a bare rejection from that company."""
        conn = self.conn()
        self.prepare(conn)
        self.assertEqual(self.api.jobs_report_through(1)["reported"], 1)
        batch.read_applied(conn)
        tr = tracker.load(self.home)
        tracker.ingest(tr, {"key": "m-rej", "kind": "rejection", "date": "2026-10-05", "company": "Acme Widgets",
                            "role": "Software Engineer Intern", "subject": "Update", "link": "", "account": "",
                            "platform": "", "source": "mail", "work_auth": "", "work_auth_kind": ""})
        tracker.save(self.home, tr)


class TheJobsTab(ApiHome):

    def test_the_tabs_payload_says_which_rows_are_on_workday_and_carries_their_skills(self):
        self.prepare(self.conn())
        row = self.api.jobs_state()["rows"][0]
        self.assertEqual(row["skills_form"], "Workday")
        self.assertEqual([s["name"] for s in row["detail"]["skills"]["skills"]], ["Python", "SQL", "TypeScript"])

    def test_reading_one_rows_skills_reports_what_it_found(self):
        self.prepare(self.conn())
        out = self.api._jobs_skills_work(lambda text: None, 1)
        self.assertEqual(out, {"kind": "skills", "position": 1, "matched": 2, "read": "page"})
        skills = self.api.jobs_state()["rows"][0]["detail"]["skills"]
        self.assertEqual([s["name"] for s in skills["skills"] if s["posting"]], ["Python", "SQL"])

    def test_asking_for_a_row_that_is_not_a_number_is_refused_without_starting_anything(self):
        self.assertIn("error", self.api.jobs_skills("first"))
        self.assertFalse(self.api._jobs.running)

    def test_the_tabs_payload_carries_the_do_not_apply_list(self):
        self.applied_and_rejected()
        bans = self.api.jobs_state()["bans"]
        self.assertEqual([(b["company"], b["source"], b["text"]) for b in bans],
                         [("Acme Widgets", "posting", CITIZENS)])


class Prepare(ApiHome):

    def test_prepare_also_reads_the_posting_of_an_application_nobody_had_read(self):
        conn = self.conn()
        self.prepare(conn)
        self.api.jobs_report_through(1)                         # applied to before any page was read
        self.assertNotIn("workauth", state.applied_rows(conn)[0]["detail"])
        said, real = [], batch.prepare
        with mock.patch.object(batch, "prepare", lambda conn, n=20, leftover="carry": real(
                conn, n=n, fetch=False, now=NOW, leftover=leftover)):
            out = self.api._jobs_prepare_work(said.append, 5)
        self.assertEqual(out["kind"], "prepare")
        self.assertTrue(any(line.startswith("Reading the postings you applied to: 1 of 1") for line in said), said)
        w = state.applied_rows(conn)[0]["detail"]["workauth"]
        self.assertEqual((w["stance"], w["kind"], w["text"], w["read"]), ("red", "citizenship", CITIZENS, "page"))
        del said[:]
        with mock.patch.object(batch, "prepare", lambda conn, n=20, leftover="carry": real(
                conn, n=n, fetch=False, now=NOW, leftover=leftover)):
            self.api._jobs_prepare_work(said.append, 5)
        self.assertFalse(any("you applied to" in line for line in said), said)     # once is enough


class TheApplicationsTab(ApiHome):

    def app(self):
        return self.api.apps()["apps"][0]

    def test_an_application_that_closed_its_company_says_so_and_why(self):
        self.applied_and_rejected()
        a = self.app()
        self.assertEqual((a["block"]["source"], a["block"]["text"], a["block"]["stance"]), ("posting", CITIZENS, "red"))
        self.assertIn("the posting says: citizens or permanent residents only", a["block"]["why"])
        self.assertEqual(a["work_auth_manual"], "")

    def test_an_ordinary_application_carries_no_block(self):
        self.prepare(self.conn())
        self.api.jobs_report_through(1)
        self.assertIsNone(self.app()["block"])

    def test_no_from_the_page_lifts_it_and_yes_puts_it_back(self):
        self.applied_and_rejected()
        app_id = self.app()["id"]
        self.assertEqual(self.api.app_update(app_id, {"work_auth": "no"}), {"ok": True})
        self.assertIsNone(self.app()["block"])
        self.assertEqual(self.app()["work_auth_manual"], "no")
        self.assertEqual(self.api.jobs_state()["bans"], [])
        self.api.app_update(app_id, {"work_auth": "yes"})
        self.assertEqual(self.app()["block"]["source"], "manual")
        self.assertEqual([b["source"] for b in self.api.jobs_state()["bans"]], ["marked"])

    def test_saving_the_other_fields_leaves_the_override_alone(self):
        self.applied_and_rejected()
        app_id = self.app()["id"]
        self.api.app_update(app_id, {"work_auth": "no"})
        self.api.app_update(app_id, {"note": "asked the recruiter"})
        self.assertEqual(self.app()["work_auth_manual"], "no")

    def test_a_value_the_page_should_never_send_is_an_error_not_a_crash(self):
        self.applied_and_rejected()
        self.assertIn("error", self.api.app_update(self.app()["id"], {"work_auth": "perhaps"}))

    def test_the_applications_are_still_listed_when_the_list_cannot_be_worked_out(self):
        self.applied_and_rejected()
        with mock.patch.object(batch, "work_auth_blocks", side_effect=RuntimeError("database is unwell")):
            out = self.api.apps()
        self.assertNotIn("error", out)
        self.assertEqual([(a["company"], a["status"], a["block"]) for a in out["apps"]],
                         [("Acme Widgets", "rejected", None)])


class TheMailScan(ApiHome):

    def test_the_scan_reports_the_companies_it_just_closed(self):
        conn = self.conn()
        self.prepare(conn)
        self.api.jobs_report_through(1)
        batch.read_applied(conn)

        def scan_all(cfg, progress=None, history=False):
            # What a real scan does when the rejection arrives: one more event in the tracker.
            tr = tracker.load(self.home)
            tracker.ingest(tr, {"key": "m-rej", "kind": "rejection", "date": "2026-10-05", "company": "Acme Widgets",
                                "role": "Software Engineer Intern", "subject": "Update", "link": "", "account": "",
                                "platform": "", "source": "mail", "work_auth": "", "work_auth_kind": ""})
            tracker.save(self.home, tr)
            return {"found": 1, "counts": {}, "errors": {}, "inbox": {}, "tracker": tracker.totals(tr)}

        with mock.patch.object(today_gui, "scan_all", scan_all):
            out = self.api._scan_work(lambda text: None, {"accounts": ["ada@example.test"]}, False)
            again = self.api._scan_work(lambda text: None, {"accounts": ["ada@example.test"]}, False)
        self.assertEqual(out["closed"], ["Acme Widgets"])
        self.assertEqual(again["closed"], [])                   # said once, when it happened

    def test_mail_is_still_checked_when_the_list_cannot_be_worked_out(self):
        ran = []

        def scan_all(cfg, progress=None, history=False):
            ran.append(cfg["accounts"])
            return {"found": 3, "counts": {}, "errors": {}, "inbox": {}, "tracker": None}

        with mock.patch.object(today_gui, "scan_all", scan_all), \
                mock.patch.object(batch, "closed_by_rejection", side_effect=RuntimeError("database is unwell")):
            out = self.api._scan_work(lambda text: None, {"accounts": ["ada@example.test"]}, False)
        self.assertEqual(ran, [["ada@example.test"]])
        self.assertEqual((out["found"], out["closed"]), (3, []))


if __name__ == "__main__":
    unittest.main()
