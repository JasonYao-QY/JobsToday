# -*- coding: utf-8 -*-
"""The do-not-apply list and the yellow marks, through jobs/batch.py's public functions against a throwaway
data folder.

A company that turns him down over citizenship, a clearance or F-1 status is not offered again (red). One
that turns him down over sponsorship alone is marked yellow and still offered: CPT is still possible
(owner decision, 2026-10-19). Rejections do not say why, so the list is worked out: the email gives the
reason, or he was rejected with nothing in between and the posting he applied to says so. These tests walk
that through the way it happens (a batch, a report, a rejection arriving in the tracker, the next batch)
and pin that the list is never stored, so lifting an entry on the application is all it takes to bring a
company back.

No network, no key, no mail account: pages come from a fake fetch and a "rejection email" is an event
handed to the tracker, which is what the mail scan does with a real one.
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
import report                                               # noqa: E402
import tracker                                              # noqa: E402
from jobs import batch, state                               # noqa: E402
from tests._jobs import NEW, NOW, JobsHomeTest, posting     # noqa: E402

BODY = ("About the role. You will work with engineers on real systems and ship code that matters to the "
        "business. ") * 5
NO_SPONSOR = "Visa sponsorship is not available for this position."
CITIZENS = "This position requires U.S. citizenship."
AUTHORIZED = "All applicants must be authorized to work in the United States."
GLOBEX = BODY + "\n" + AUTHORIZED
LATER = posting("acme-data", "Acme Widgets", "Data Engineer Intern", "Denver, CO", NEW)   # posted after the rejection


class BansHome(JobsHomeTest):
    """JobsHomeTest, with the tracker and the daily counter in the same throwaway folder, so a report from
    the Jobs tab and a rejection from the mail meet in one applications.json. ACME_SAYS is what Acme's
    posting says about work authorization: red here, so a bare rejection bans."""

    FEED = [posting("acme-swe", "Acme Widgets", "Software Engineer Intern", "Denver, CO", NEW),
            posting("globex", "Globex", "Software Engineer Intern", "SF", NEW)]
    ACME_SAYS = CITIZENS

    def pages(self):
        return {"https://example.test/acme-swe": BODY + "\n" + self.ACME_SAYS + "\nPay: $40 per hour.",
                "https://example.test/globex": GLOBEX}

    def fake_fetch(self, url):
        pages = self.pages()
        if url not in pages:
            return {"url": url, "text": "", "readable": False, "error": "HTTPError: HTTP Error 403"}
        return {"url": url, "text": pages[url], "readable": True, "error": None}

    def setUp(self):
        super().setUp()
        for target, name, value in [(report, "APP_DIR", self.home),
                                    (daily, "DAILY_FILE", os.path.join(self.home, "daily.json"))]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    # ---- the steps of the story ----

    def apply_to_everything(self, conn, read=True):
        """A batch, every row reported as applied, and then (read=True) the postings read, the way a
        posting he applied to before anybody read it is read at the next Prepare. Reading first would
        take a red row out of the batch before he could report it. -> {company: application id}"""
        self.prepare(conn)
        n = len(batch.open_batch(conn)["rows"])
        batch.report_through(conn, n)
        if read:
            batch.read_applied(conn, fetch=self.fake_fetch)
        return {r["company"]: r["app_id"] for r in state.applied_rows(conn)}

    def mail(self, kind, company, date, role="Software Engineer Intern", **more):
        """What the mail scan does with one classified job email: hand it to the tracker."""
        tr = tracker.load(self.home)
        ev = dict({"key": "mail:%s:%s:%s:%s" % (kind, company, role, date), "kind": kind, "date": date, "company": company,
                   "role": role, "subject": "Update", "link": "", "account": "ada@example.test", "platform": "",
                   "source": "mail", "work_auth": "", "work_auth_kind": ""}, **more)
        app = tracker.ingest(tr, ev)
        tracker.save(self.home, tr)
        return app["id"]

    def override(self, app_id, value):
        tr = tracker.load(self.home)
        tracker.update(tr, app_id, {"work_auth": value})
        tracker.save(self.home, tr)

    def more_postings(self, *rows):
        with open(os.path.join(batch.CACHE_DIR, "simplify.json"), "w", encoding="utf-8") as f:
            json.dump(self.FEED + list(rows), f)

    @staticmethod
    def banned(conn):
        return [b["company"] for b in batch.bans(conn)]


class RejectedByAFirmThatWantsCitizens(BansHome):
    """Acme's posting wants a citizen: red. A bare rejection from Acme bans it, on the posting's words."""

    WHY = "rejected 2026-10-05 with no assessment or interview, and the posting says: citizens or permanent residents only"

    def test_the_posting_line_is_kept_on_the_row_when_the_postings_are_read(self):
        conn = self.conn()
        self.prepare(conn)
        batch.read_postings(conn, fetch=self.fake_fetch)
        rows = {r["company"]: r for r in batch.open_batch(conn)["rows"]}
        acme = rows["Acme Widgets"]["detail"]["workauth"]
        self.assertEqual((acme["stance"], acme["kind"], acme["text"], acme["read"]), ("red", "citizenship", CITIZENS, "page"))
        globex = rows["Globex"]["detail"]["workauth"]           # authorized-to-work is gray, kept as evidence
        self.assertEqual((globex["stance"], globex["kind"], globex["text"]), ("gray", "authorized", AUTHORIZED))
        self.assertEqual((rows["Acme Widgets"]["stance"]["stance"], rows["Acme Widgets"]["stance"]["blocked"]),
                         ("red", True))
        self.assertEqual(rows["Globex"]["stance"]["stance"], "gray")

    def test_applying_does_not_ban_anybody(self):
        conn = self.conn()
        self.apply_to_everything(conn)
        self.assertEqual(batch.bans(conn), [])

    def test_a_bare_rejection_from_that_firm_puts_it_on_the_list_with_the_postings_words(self):
        conn = self.conn()
        ids = self.apply_to_everything(conn)
        self.mail("rejection", "Acme Widgets", "2026-10-05")
        self.assertEqual(batch.bans(conn), [{
            "company": "Acme Widgets", "source": "posting", "text": CITIZENS, "date": "2026-10-05",
            "app_id": ids["Acme Widgets"], "role": "Software Engineer Intern", "why": self.WHY}])

    def test_a_bare_rejection_from_a_firm_whose_posting_closed_nothing_does_not(self):
        conn = self.conn()
        self.apply_to_everything(conn)
        self.mail("rejection", "Globex", "2026-10-05")
        self.assertEqual(batch.bans(conn), [])
        self.assertEqual(batch.yellow_marks(conn), [])

    def test_a_rejection_after_an_assessment_does_not(self):
        conn = self.conn()
        self.apply_to_everything(conn)
        self.mail("oa", "Acme Widgets", "2026-10-03")
        self.mail("rejection", "Acme Widgets", "2026-10-09")
        self.assertEqual(batch.bans(conn), [])

    def test_the_next_batch_leaves_that_company_out_and_says_why(self):
        conn = self.conn()
        self.apply_to_everything(conn)
        self.mail("rejection", "Acme Widgets", "2026-10-05")
        self.more_postings(LATER, posting("hooli", "Hooli", "Software Engineer Intern", "SF", NEW))
        out = self.prepare(conn)
        self.assertEqual(self.companies(out), ["Hooli"])
        dropped = {d["company"]: d for d in out["dropped"]}
        self.assertEqual(dropped["Acme Widgets"]["code"], "banned")
        self.assertIn("do-not-apply list", dropped["Acme Widgets"]["text"])
        self.assertIn("the posting says: citizens or permanent residents only", dropped["Acme Widgets"]["text"])

    def test_the_search_box_gives_the_same_reason(self):
        conn = self.conn()
        self.apply_to_everything(conn)
        self.mail("rejection", "Acme Widgets", "2026-10-05")
        self.more_postings(LATER)
        self.prepare(conn)
        answers = {a["title"]: a for a in batch.why_dropped(conn, "Acme")}
        self.assertEqual(answers["Data Engineer Intern"]["status"], "excluded")
        self.assertIn("rejected 2026-10-05", answers["Data Engineer Intern"]["text"])

    def test_without_the_rejection_a_second_role_there_is_still_offered(self):
        conn = self.conn()
        self.apply_to_everything(conn)
        self.more_postings(LATER)
        self.assertEqual(self.companies(self.prepare(conn)), ["Acme Widgets"])

    def test_status_carries_the_list_for_the_tab(self):
        conn = self.conn()
        self.apply_to_everything(conn)
        self.mail("rejection", "Acme Widgets", "2026-10-05")
        self.assertEqual([b["company"] for b in batch.status()["bans"]], ["Acme Widgets"])


class RejectedByAFirmThatWouldNotSponsor(BansHome):
    """Acme's posting will not sponsor: yellow. A bare rejection marks Acme yellow; it is not banned and its
    next posting is still offered, with the yellow chip and the rejection as evidence."""

    ACME_SAYS = NO_SPONSOR

    def test_the_row_is_yellow_and_stays_in_the_batch(self):
        conn = self.conn()
        self.prepare(conn)
        batch.read_postings(conn, fetch=self.fake_fetch)
        acme = next(r for r in batch.open_batch(conn)["rows"] if r["company"] == "Acme Widgets")
        self.assertEqual((acme["stance"]["stance"], acme["stance"]["blocked"], acme["stance"]["text"]),
                         ("yellow", False, NO_SPONSOR))
        self.assertIn(acme["position"], batch.open_batch(conn)["unreported"])

    def test_a_bare_rejection_marks_the_company_yellow_and_bans_nobody(self):
        conn = self.conn()
        ids = self.apply_to_everything(conn)
        self.mail("rejection", "Acme Widgets", "2026-10-05")
        self.assertEqual(batch.bans(conn), [])
        self.assertEqual(batch.closed_by_rejection(), [])
        marks = batch.yellow_marks(conn)
        self.assertEqual([(m["company"], m["app_id"], m["text"]) for m in marks],
                         [("Acme Widgets", ids["Acme Widgets"], NO_SPONSOR)])
        self.assertEqual(batch.work_auth_blocks()[ids["Acme Widgets"]]["stance"], "yellow")

    def test_the_next_posting_there_is_offered_with_a_yellow_chip(self):
        conn = self.conn()
        self.apply_to_everything(conn)
        self.mail("rejection", "Acme Widgets", "2026-10-05")
        self.more_postings(LATER)
        out = self.prepare(conn)
        self.assertEqual(self.companies(out), ["Acme Widgets"])
        row = next(r for r in out["rows"] if r["status"] == "shown")
        self.assertEqual(row["stance"]["stance"], "yellow")
        self.assertEqual([e["source"] for e in row["stance"]["evidence"]], ["rejection"])


class ARedRowGoesBackToThePool(BansHome):
    """A row whose posting turns out red does not count, a report passes over it, and it stays in its place
    until he skips it or the next Prepare, which returns it to the pool whatever he picks (his call,
    2026-11-23; from 2026-11-06 it rode along at the bottom of every batch until he skipped it). In the pool
    it is a candidate like any other: if it still ranks it comes back, and its posting is read again."""

    def test_a_red_row_does_not_count_and_a_report_passes_over_it(self):
        conn = self.conn()
        self.prepare(conn)
        batch.read_postings(conn, fetch=self.fake_fetch)
        b = batch.open_batch(conn)
        acme = next(r for r in b["rows"] if r["company"] == "Acme Widgets")
        self.assertNotIn(acme["position"], b["unreported"])
        got = batch.report_through(conn, 2)
        self.assertEqual((got["reported"], got["passed_over"]), (1, [acme["position"]]))
        answers = batch.why_dropped(conn, "Acme")
        self.assertIn("not eligible", answers[0]["text"])
        self.assertIn("until you skip it or the next Prepare returns it to the pool", answers[0]["text"])

    def test_the_next_prepare_returns_it_and_it_comes_back_red_while_it_still_ranks(self):
        conn = self.conn()
        first = self.prepare(conn)
        batch.read_postings(conn, fetch=self.fake_fetch)
        batch.report_through(conn, 2)                                        # Globex; Acme is passed over
        self.more_postings(posting("hooli", "Hooli", "Software Engineer Intern", "SF", NEW))
        out = self.prepare(conn)
        self.assertEqual((out["red_released"], out["red_back"]), (1, 1))
        self.assertEqual(sorted(self.companies(out)), ["Acme Widgets", "Hooli"])
        acme = next(r for r in out["rows"] if r["company"] == "Acme Widgets")
        self.assertEqual(acme["detail"]["returned_from"], first["batch_id"])
        batch.read_postings(conn, fetch=self.fake_fetch)                     # its posting, read again
        b = batch.open_batch(conn)
        acme = next(r for r in b["rows"] if r["company"] == "Acme Widgets")
        self.assertEqual((acme["stance"]["stance"], acme["stance"]["blocked"]), ("red", True))
        self.assertNotIn(acme["position"], b["unreported"])

    def test_skip_still_retires_it_for_good(self):
        conn = self.conn()
        self.prepare(conn)
        batch.read_postings(conn, fetch=self.fake_fetch)
        acme = next(r for r in batch.open_batch(conn)["rows"] if r["company"] == "Acme Widgets")
        batch.skip(conn, [acme["position"]])                                 # Skip, and only Skip, retires it
        self.assertIn("you skipped it", batch.why_dropped(conn, "Acme")[0]["text"])
        batch.report_through(conn, 2)
        out = self.prepare(conn)
        self.assertNotIn("Acme Widgets", self.companies(out))
        self.assertEqual(out["red_released"], 0)

    def test_a_red_row_no_longer_rides_along_past_the_number_asked_for(self):
        conn = self.conn()
        self.prepare(conn)
        batch.read_postings(conn, fetch=self.fake_fetch)
        batch.report_through(conn, 2)                                        # Globex; Acme is passed over
        self.more_postings(posting("hooli", "Hooli", "Software Engineer Intern", "SF", NEW),
                           posting("initech", "Initech", "Software Engineer Intern", "SF", NEW))
        out = batch.prepare(conn, n=2, fetch=False, now=NOW)
        self.assertEqual(len(out["rows"]), 2)                                # no red tail past the two
        self.assertTrue(all(r["detail"].get("carried_from") is None for r in out["rows"]))
        self.assertEqual(out["red_released"], 1)
        self.assertFalse(out["short"])

    def test_one_he_keeps_stays_red_and_counts(self):
        conn = self.conn()
        self.prepare(conn)
        batch.read_postings(conn, fetch=self.fake_fetch)
        acme = next(r for r in batch.open_batch(conn)["rows"] if r["company"] == "Acme Widgets")
        st = batch.keep_row(conn, acme["position"])
        self.assertEqual((st["stance"], st["blocked"], st["kept"]), ("red", False, True))
        self.assertIn(acme["position"], batch.open_batch(conn)["unreported"])
        self.assertEqual(batch.report_through(conn, 2)["reported"], 2)


class TheVerifiersReading(BansHome):
    """A row he had verified carries the verifier's quoted evidence. In a verdict from before the stances,
    a failed check counts only when the quote itself says so; red bans, yellow marks."""

    def verdict(self, conn, company, check, ok, evidence):
        r = next(r for r in state.applied_rows(conn) if r["company"] == company)
        state.set_row_detail(conn, r["batch_id"], r["position"], "verdict", {
            "eligible": False, "readable": True, "summary": "Read.", "pay": None, "page_hash": "h",
            "checks": {check: {"ok": ok, "evidence": evidence}}})

    def run_case(self, check, ok, evidence):
        conn = self.conn()
        self.prepare(conn)
        batch.report_through(conn, 2)
        self.verdict(conn, "Globex", check, ok, evidence)
        self.mail("rejection", "Globex", "2026-10-05")
        return batch.bans(conn), batch.yellow_marks(conn)

    def test_a_failed_citizenship_check_whose_quote_says_so_bans(self):
        bans, marks = self.run_case("citizenship", False, "'This position requires U.S. citizenship.' F-1 "
                                                          "holders are ruled out.")
        self.assertEqual([(b["company"], b["source"], b["text"]) for b in bans],
                         [("Globex", "posting", "This position requires U.S. citizenship.")])
        self.assertEqual(marks, [])

    def test_a_failed_sponsorship_check_whose_quote_says_so_marks_yellow(self):
        bans, marks = self.run_case("sponsorship", False, "'We are unable to sponsor or take over sponsorship of "
                                                          "an employment Visa at this time.' F-1 holders need CPT.")
        self.assertEqual(bans, [])
        self.assertEqual([m["text"] for m in marks],      # the posting's words, without the verifier's remark
                         ["We are unable to sponsor or take over sponsorship of an employment Visa at this time."])

    def test_a_failed_check_over_being_authorized_to_work_does_not(self):
        # The verifier is stricter than the facts: CPT is authorization to work.
        self.assertEqual(self.run_case("sponsorship", False, AUTHORIZED), ([], []))

    def test_a_check_that_was_not_failed_is_not_evidence_whatever_it_quotes(self):
        self.assertEqual(self.run_case("citizenship", None, CITIZENS), ([], []))


class WhatTheMailItselfSays(BansHome):
    """An application made outside the Jobs tab has no row. Its own mail can still say enough."""

    FEED = []

    def test_a_rejection_that_gives_a_red_reason_bans_with_no_jobs_database_at_all(self):
        self.mail("applied", "Initech", "2026-09-10")
        app_id = self.mail("rejection", "Initech", "2026-09-11",
                           work_auth="This position requires U.S. citizenship, so we cannot proceed.",
                           work_auth_kind="citizenship")
        self.assertFalse(os.path.exists(batch.DB_PATH))
        self.assertEqual(batch.bans(None), [{
            "company": "Initech", "source": "email", "date": "2026-09-11", "app_id": app_id,
            "role": "Software Engineer Intern", "text": "This position requires U.S. citizenship, so we cannot proceed.",
            "why": "the rejection of 2026-09-11 gives the reason (citizens or permanent residents only)"}])
        self.assertEqual([b["company"] for b in batch.status()["bans"]], ["Initech"])
        self.assertEqual(batch.closed_by_rejection(), ["Initech"])
        self.assertEqual(list(batch.work_auth_blocks()), [app_id])
        self.assertFalse(os.path.exists(batch.DB_PATH))            # asking never creates the database

    def test_a_rejection_over_sponsorship_alone_marks_yellow(self):
        self.mail("applied", "Initech", "2026-09-10")
        self.mail("rejection", "Initech", "2026-09-11", work_auth="We are unable to sponsor work visas for this role.",
                  work_auth_kind="sponsorship")
        self.assertEqual(batch.bans(None), [])
        self.assertEqual([m["company"] for m in batch.yellow_marks(None)], ["Initech"])
        self.assertFalse(os.path.exists(batch.DB_PATH))

    def test_a_confirmation_that_pastes_the_posting_is_held_against_a_bare_rejection(self):
        quoted = ("At this time, we're not considering applicants that need any type of immigration "
                  "sponsorship now or in the future to work in the United States. This includes, but is not "
                  "limited to, F1-OPT, F1-CPT, H-1B, TN, L-1, J-1, etc.")
        self.mail("applied", "Initech", "2026-09-10", work_auth=quoted, work_auth_kind="sponsorship")
        self.assertEqual(batch.bans(None), [])                     # not until they say no
        self.mail("rejection", "Initech", "2026-09-11")
        got = batch.bans(None)
        self.assertEqual([(b["company"], b["source"], b["text"]) for b in got], [("Initech", "posting", quoted)])
        self.assertIn("excludes F-1/CPT/OPT students", got[0]["why"])

    def test_one_rejection_closes_the_company_once_however_many_roles_he_applied_to(self):
        self.mail("applied", "Initech", "2026-09-10", role="Software Engineer Intern")
        self.mail("applied", "Initech", "2026-09-10", role="Data Scientist Intern")
        self.mail("rejection", "Initech", "2026-09-11", role="Software Engineer Intern",
                  work_auth="This role requires U.S. citizenship.", work_auth_kind="citizenship")
        self.assertEqual(batch.closed_by_rejection(), ["Initech"])
        self.assertEqual(len(batch.bans(None)), 1)


class LiftingAndMarking(BansHome):

    def test_no_on_the_application_lifts_the_ban_and_the_company_is_offered_again(self):
        conn = self.conn()
        ids = self.apply_to_everything(conn)
        self.mail("rejection", "Acme Widgets", "2026-10-05")
        self.more_postings(LATER)
        self.assertEqual(self.companies(self.prepare(conn)), [])
        self.override(ids["Acme Widgets"], "no")
        self.assertEqual(batch.bans(conn), [])
        self.assertEqual(self.companies(self.prepare(conn)), ["Acme Widgets"])

    def test_yes_on_an_application_bans_a_company_the_rules_would_not(self):
        conn = self.conn()
        ids = self.apply_to_everything(conn)
        self.override(ids["Globex"], "yes")
        got = batch.bans(conn)
        self.assertEqual([(b["company"], b["source"], b["why"]) for b in got],
                         [("Globex", "marked", "you marked it as a visa or citizenship rejection")])

    def test_clearing_the_override_goes_back_to_what_the_rules_say(self):
        conn = self.conn()
        ids = self.apply_to_everything(conn)
        self.mail("rejection", "Acme Widgets", "2026-10-05")
        self.override(ids["Acme Widgets"], "no")
        self.override(ids["Acme Widgets"], "")
        self.assertEqual(self.banned(conn), ["Acme Widgets"])


class OneApplicationTwoRecords(BansHome):
    """A confirmation email can word the role so differently that the tracker files it as a second
    record, and the rejection then lands on that one, not on the one the row was reported as."""

    def test_the_row_is_found_by_company_and_role_when_the_ids_do_not_match(self):
        conn = self.conn()
        ids = self.apply_to_everything(conn)
        tr = tracker.load(self.home)
        other = tracker.new_app({"company": "Acme Widgets", "role": "Software Engineer Intern", "date": "2026-10-04"})
        other["events"].append({"key": "m-rej", "kind": "rejection", "date": "2026-10-05", "source": "mail",
                                "company": "Acme Widgets", "role": "Software Engineer Intern"})
        tr["apps"].append(other)
        tracker.save(self.home, tr)
        self.assertNotEqual(other["id"], ids["Acme Widgets"])
        self.assertEqual([(b["company"], b["app_id"]) for b in batch.bans(conn)], [("Acme Widgets", other["id"])])

    def test_a_record_for_a_different_role_there_is_not_matched_to_the_row(self):
        conn = self.conn()
        self.apply_to_everything(conn)
        tr = tracker.load(self.home)
        other = tracker.new_app({"company": "Acme Widgets", "role": "Marketing Analyst Intern", "date": "2026-10-04"})
        other["events"].append({"key": "m-rej", "kind": "rejection", "date": "2026-10-05", "source": "mail",
                                "company": "Acme Widgets", "role": "Marketing Analyst Intern"})
        tr["apps"].append(other)
        tracker.save(self.home, tr)
        self.assertEqual(batch.bans(conn), [])      # that posting was never read; nothing says why


class AppliedBeforeThePostingWasRead(BansHome):
    """A rejection is held against what the posting said. For a row he applied to before anybody read
    that (not Prepare, not a verifier), the page is read once, after the fact."""

    def test_the_posting_of_such_an_application_is_read_and_then_counts(self):
        conn, calls = self.conn(), []
        ids = self.apply_to_everything(conn, read=False)
        self.mail("rejection", "Acme Widgets", "2026-10-05")
        self.assertEqual(batch.bans(conn), [])                  # nothing is known about the posting yet

        def fetch(url):
            calls.append(url)
            return self.fake_fetch(url)

        self.assertEqual(batch.read_applied(conn, fetch=fetch), {"rows": 2, "fetched": 2, "unreadable": 0})
        self.assertEqual(sorted(calls), sorted(self.pages()))
        self.assertEqual([(b["company"], b["source"], b["text"], b["app_id"]) for b in batch.bans(conn)],
                         [("Acme Widgets", "posting", CITIZENS, ids["Acme Widgets"])])

    def test_each_is_asked_once_whatever_came_back(self):
        conn, calls = self.conn(), []
        self.apply_to_everything(conn, read=False)

        def gone(url):
            calls.append(url)
            return {"url": url, "text": "", "readable": False, "error": "HTTPError: HTTP Error 404"}

        self.assertEqual(batch.read_applied(conn, fetch=gone), {"rows": 2, "fetched": 2, "unreadable": 2})
        self.assertEqual(batch.read_applied(conn, fetch=gone), {"rows": 0, "fetched": 0, "unreadable": 0})
        self.assertEqual(len(calls), 2)
        self.mail("rejection", "Acme Widgets", "2026-10-05")
        self.assertEqual(batch.bans(conn), [])                  # a page nobody could read proves nothing

    def test_a_fetch_that_blows_up_costs_only_its_own_row(self):
        conn = self.conn()
        self.apply_to_everything(conn, read=False)

        def fetch(url):
            if url.endswith("globex"):
                raise OSError("connection reset")
            return self.fake_fetch(url)

        self.assertEqual(batch.read_applied(conn, fetch=fetch), {"rows": 2, "fetched": 2, "unreadable": 1})
        read = {r["company"]: r["detail"]["workauth"]["read"] for r in state.applied_rows(conn)}
        self.assertEqual(read, {"Acme Widgets": "page", "Globex": "unreadable"})

    def test_a_row_already_read_or_verified_is_left_alone(self):
        conn, calls = self.conn(), []
        self.prepare(conn)
        batch.read_postings(conn, fetch=lambda url: self.fake_fetch(url) if url.endswith("acme-swe") else
                            {"url": url, "text": "", "readable": False, "error": "HTTPError: HTTP Error 403"})
        globex = next(r for r in batch.open_batch(conn)["rows"] if r["company"] == "Globex")
        self.assertEqual(globex["detail"]["workauth"]["read"], "unreadable")     # tried while it was open
        acme = next(r for r in batch.open_batch(conn)["rows"] if r["company"] == "Acme Widgets")
        batch.keep_row(conn, acme["position"])                  # red, so it is reported only if kept
        batch.report_through(conn, 2)
        self.assertEqual(batch.read_applied(conn, fetch=calls.append)["rows"], 0)

        conn2 = self.conn()                                     # and one a verifier read, with no pattern read
        row = state.applied_rows(conn2)[0]
        conn2.execute("UPDATE shown SET detail=? WHERE batch_id=? AND position=?",
                      (json.dumps({"verdict": {"readable": True, "checks": {}}}), row["batch_id"], row["position"]))
        conn2.commit()
        self.assertEqual(batch.read_applied(conn2, fetch=calls.append)["rows"], 0)
        self.assertEqual(calls, [])

    def test_rows_still_open_or_skipped_are_not_its_business(self):
        conn, calls = self.conn(), []
        self.prepare(conn)
        batch.skip(conn, [1])
        self.assertEqual(batch.read_applied(conn, fetch=calls.append), {"rows": 0, "fetched": 0, "unreadable": 0})
        self.assertEqual(calls, [])

    def test_no_applications_no_work(self):
        self.assertEqual(batch.read_applied(self.conn()), {"rows": 0, "fetched": 0, "unreadable": 0})


class TheSeedIsOnTheListToo(BansHome):

    def test_seed_and_rejection_entries_are_one_list_and_only_the_latter_can_be_lifted_here(self):
        with open(batch.SEED_PATH, "w", encoding="utf-8") as f:
            json.dump({"taken": "2026-10-01", "exclusions": [
                {"company": "Vandelay", "kind": "banned", "note": "sponsorship policy"},
                {"company": "Pendant", "title": "Software Engineer Intern", "kind": "ineligible"}]}, f)
        conn = self.conn()
        self.apply_to_everything(conn)
        self.mail("rejection", "Acme Widgets", "2026-10-05")
        got = batch.bans(conn)
        self.assertEqual([(b["company"], b["source"], b["app_id"] is None) for b in got],
                         [("Acme Widgets", "posting", False), ("Vandelay", "seed", True)])
        self.assertEqual(got[1]["why"], "sponsorship policy")


if __name__ == "__main__":
    unittest.main()
