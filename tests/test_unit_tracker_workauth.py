# -*- coding: utf-8 -*-
"""tracker.py: was this application turned down over a visa, citizenship or a clearance?

Rejection mail almost never says why, so work_auth_block() cannot stop at the email. These tests pin the
three ways it can answer yes, in the order it trusts them (your own say, the email's words, a posting that
would not sponsor plus a rejection with nothing in between), and the cases that must stay a no.

Each answer carries a stance (owner decision, 2026-10-19): red when the reason is citizenship, a clearance
or F-1 students excluded by name, or he marked it himself (the company is banned); yellow when it is
sponsorship alone (the company is marked, not banned).
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import tracker                      # noqa: E402

NO_SPONSOR = "Visa sponsorship is not available for this position."
POSTING = {"kind": "sponsorship", "text": NO_SPONSOR}


def ev(kind, date, **more):
    return dict({"key": "%s-%s" % (kind, date), "kind": kind, "date": date, "source": "mail",
                 "account": "ada@example.test", "company": "Acme", "role": "Software Engineer Intern"}, **more)


def app(*events, **manual):
    return {"id": "a1", "company": "Acme", "role": "Software Engineer Intern", "created": "2026-09-10",
            "events": list(events), "manual": dict(manual), "note": ""}


APPLIED = ev("applied", "2026-09-10")
REJECTED = ev("rejection", "2026-09-11")


class TheRule(unittest.TestCase):

    def block(self, a, posting=None):
        return tracker.work_auth_block(a, posting=posting)

    # ---- no ----

    def test_an_open_application_is_never_a_block(self):
        self.assertIsNone(self.block(app(APPLIED)))
        self.assertIsNone(self.block(app(APPLIED), posting=POSTING))        # even at a firm that will not sponsor

    def test_an_ordinary_rejection_is_not_a_block(self):
        self.assertIsNone(self.block(app(APPLIED, REJECTED)))

    # ---- the email says so ----

    def test_a_rejection_that_gives_the_reason_is_a_block_and_quotes_it(self):
        said = ev("rejection", "2026-09-11", work_auth="We are unable to sponsor work visas for this role.",
                  work_auth_kind="sponsorship")
        self.assertEqual(self.block(app(APPLIED, said)),
                         {"source": "email", "kind": "sponsorship", "date": "2026-09-11", "stance": "yellow",
                          "text": "We are unable to sponsor work visas for this role."})

    def test_the_emails_own_words_count_even_after_an_interview(self):
        said = ev("rejection", "2026-10-01", work_auth="This role requires U.S. citizenship.",
                  work_auth_kind="citizenship")
        got = self.block(app(APPLIED, ev("interview", "2026-09-20"), said))
        self.assertEqual((got["source"], got["kind"], got["stance"]), ("email", "citizenship", "red"))

    def test_a_reason_recorded_under_the_old_reading_is_read_again(self):
        # Recorded as "sponsorship" before F-1 exclusions had a kind of their own.
        said = ev("rejection", "2026-09-11", work_auth="Unfortunately we are unable to hire students on CPT "
                                                       "or OPT for this program.", work_auth_kind="sponsorship")
        got = self.block(app(APPLIED, said))
        self.assertEqual((got["kind"], got["stance"]), ("f1", "red"))

    # ---- the posting would not sponsor, and nothing came in between ----

    def test_a_posting_quoted_in_the_confirmation_plus_a_bare_rejection_is_a_block(self):
        confirmed = ev("applied", "2026-09-10", work_auth=NO_SPONSOR, work_auth_kind="sponsorship")
        self.assertEqual(self.block(app(confirmed, REJECTED)),
                         {"source": "posting", "kind": "sponsorship", "text": NO_SPONSOR, "date": "2026-09-11",
                          "stance": "yellow"})

    def test_the_posting_as_the_jobs_tab_read_it_counts_the_same(self):
        got = self.block(app(APPLIED, REJECTED), posting=POSTING)
        self.assertEqual((got["source"], got["text"], got["date"]), ("posting", NO_SPONSOR, "2026-09-11"))

    def test_the_applications_own_mail_is_preferred_to_what_was_passed_in(self):
        confirmed = ev("applied", "2026-09-10", work_auth="We do not sponsor.", work_auth_kind="sponsorship")
        self.assertEqual(self.block(app(confirmed, REJECTED), posting=POSTING)["text"], "We do not sponsor.")

    def test_a_rejection_after_an_assessment_or_interview_is_not_put_down_to_the_posting(self):
        # They looked at him: whatever the posting says, this was not a screen on work authorization.
        for step in ("oa", "oa_done", "interview"):
            with self.subTest(step=step):
                a = app(APPLIED, ev(step, "2026-09-12"), ev("rejection", "2026-09-20"))
                self.assertIsNone(self.block(a, posting=POSTING))

    def test_a_mail_that_says_nothing_about_work_authorization_is_not_evidence(self):
        looked = ev("applied", "2026-09-10", work_auth="", work_auth_kind="")
        self.assertIsNone(self.block(app(looked, REJECTED)))

    # ---- his own say ----

    def test_yes_by_hand_is_a_block_whatever_the_mail_says(self):
        got = self.block(app(APPLIED, work_auth="yes"))
        self.assertEqual((got["source"], got["text"], got["stance"]), ("manual", "", "red"))

    def test_no_by_hand_lifts_any_block(self):
        said = ev("rejection", "2026-09-11", work_auth="We are unable to sponsor.", work_auth_kind="sponsorship")
        self.assertIsNone(self.block(app(APPLIED, said, work_auth="no")))
        self.assertIsNone(self.block(app(APPLIED, REJECTED, work_auth="no"), posting=POSTING))

    def test_a_status_set_by_hand_is_the_status_the_rule_goes_by(self):
        # He marked it active again (the rejection was for another role): no block.
        self.assertIsNone(self.block(app(APPLIED, REJECTED, status="active"), posting=POSTING))
        # He marked it rejected with no email to show for it: the posting is still held against it.
        got = self.block(app(APPLIED, status="rejected"), posting=POSTING)
        self.assertEqual((got["source"], got["date"]), ("posting", "2026-09-10"))


class TheOverride(unittest.TestCase):

    def test_update_sets_and_clears_the_override(self):
        d = {"apps": [app(APPLIED)], "seen": {}, "history": {}}
        tracker.update(d, "a1", {"work_auth": "yes"})
        self.assertEqual(d["apps"][0]["manual"]["work_auth"], "yes")
        self.assertEqual(tracker.derive(d["apps"][0])["work_auth_manual"], "yes")
        tracker.update(d, "a1", {"work_auth": "no"})
        self.assertEqual(d["apps"][0]["manual"]["work_auth"], "no")
        tracker.update(d, "a1", {"work_auth": ""})
        self.assertNotIn("work_auth", d["apps"][0]["manual"])
        self.assertEqual(tracker.derive(d["apps"][0])["work_auth_manual"], "")

    def test_update_refuses_anything_else(self):
        d = {"apps": [app(APPLIED)], "seen": {}, "history": {}}
        with self.assertRaises(ValueError):
            tracker.update(d, "a1", {"work_auth": "maybe"})

    def test_an_update_that_does_not_mention_it_leaves_it_alone(self):
        d = {"apps": [app(APPLIED, work_auth="yes")], "seen": {}, "history": {}}
        tracker.update(d, "a1", {"note": "recruiter: Grace"})
        self.assertEqual(d["apps"][0]["manual"]["work_auth"], "yes")


class WhatTheScanRecorded(unittest.TestCase):

    def test_an_inbox_item_carries_what_the_scan_read_into_the_event(self):
        item = {"key": "k1", "kind": "rejection", "date": "2026-09-11", "company": "Acme", "title": "Update",
                "role": "Software Engineer Intern", "work_auth": "We are unable to sponsor.",
                "work_auth_kind": "sponsorship"}
        e = tracker.event_from_item(item)
        self.assertEqual((e["work_auth"], e["work_auth_kind"]), ("We are unable to sponsor.", "sponsorship"))

    def test_an_item_from_before_the_scan_looked_leaves_the_event_unmarked(self):
        item = {"key": "k1", "kind": "rejection", "date": "2026-09-11", "company": "Acme", "title": "Update",
                "role": "Software Engineer Intern"}
        self.assertNotIn("work_auth", tracker.event_from_item(item))

    def test_the_derived_view_shows_it_per_email(self):
        said = ev("rejection", "2026-09-11", work_auth="We are unable to sponsor.", work_auth_kind="sponsorship")
        shown = tracker.derive(app(APPLIED, said))["events"]
        self.assertEqual([e["work_auth"] for e in shown], ["", "We are unable to sponsor."])


class CatchingUpOnOldMail(unittest.TestCase):

    def data(self):
        return {"apps": [
            app(ev("applied", "2026-09-10"), ev("rejection", "2026-09-11")),
            dict(app(ev("applied", "2026-09-12", work_auth="", work_auth_kind=""),          # already read
                     ev("applied", "2026-09-13", source="reported", account=""),              # not a mail
                     ev("oa", "2026-09-14", account="other@example.test")), id="a2"),         # another account
        ], "seen": {}, "history": {}}

    def test_only_this_accounts_unread_mail_is_asked_for(self):
        self.assertEqual(tracker.work_auth_unread(self.data(), "ada@example.test"),
                         {"applied-2026-09-10": ("applied", "2026-09-10"),
                          "rejection-2026-09-11": ("rejection", "2026-09-11")})
        self.assertEqual(list(tracker.work_auth_unread(self.data(), "other@example.test")), ["oa-2026-09-14"])

    def test_what_a_reread_found_is_recorded_and_a_blank_is_recorded_too(self):
        d = self.data()
        n = tracker.set_work_auth(d, {"applied-2026-09-10": {"kind": "sponsorship", "text": NO_SPONSOR},
                                      "rejection-2026-09-11": None})
        self.assertEqual(n, 2)
        first = d["apps"][0]["events"]
        self.assertEqual((first[0]["work_auth"], first[0]["work_auth_kind"]), (NO_SPONSOR, "sponsorship"))
        self.assertEqual((first[1]["work_auth"], first[1]["work_auth_kind"]), ("", ""))
        self.assertEqual(tracker.work_auth_unread(d, "ada@example.test"), {})      # nothing is read a third time
        self.assertEqual(tracker.work_auth_block(d["apps"][0])["source"], "posting")


if __name__ == "__main__":
    unittest.main()
