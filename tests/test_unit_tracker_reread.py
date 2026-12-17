# -*- coding: utf-8 -*-
"""tracker.reread: the records take the reading the mail scan now makes of mail it read again.

When the reading rules change (mail.RULES_VERSION), the scan reads an account's mail once more and this
gives the records the new reading. What is pinned: an event takes it where it is filed; only an event
filed under a platform's name moves to the company the mail turns out to be from; mail that is no longer
a job event is dropped; nothing done by hand is undone, and a deleted application stays deleted.
Every company, role and address is invented.
"""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import tracker                      # noqa: E402

ME = "ada@example.test"
PLATFORMS = ("CodeSignal", "?")


def misfiled(company):
    return company in PLATFORMS


def ev(n, kind, company, date, role="", **more):
    return dict({"key": "%s:m%d@example.test" % (ME, n), "kind": kind, "date": date, "company": company,
                 "role": role, "subject": "s%d" % n, "link": "", "account": ME, "platform": "", "source": "mail"},
                **more)


def item(n, kind, company, date, role=""):
    """An inbox item as the scan makes it now."""
    return {"key": "%s:m%d@example.test" % (ME, n), "kind": kind, "date": date, "company": company,
            "role": role, "title": "s%d" % n, "link": "", "account": ME, "platform": "", "status": "open",
            "work_auth": "", "work_auth_kind": ""}


def records(*apps):
    d = {"apps": [], "seen": {}, "history": {ME: {"since": "2026-06-01", "done": "x"}}}
    for i, (company, role, events) in enumerate(apps):
        a = {"id": "a%d" % i, "company": company, "role": role, "created": events[0]["date"] if events else "",
             "events": list(events), "manual": {}, "note": ""}
        d["apps"].append(a)
        for e in events:
            d["seen"][e["key"]] = a["id"]
    return d


def by_company(d):
    return {tracker.app_company(a): a for a in d["apps"]}


def key(n):
    return "%s:m%d@example.test" % (ME, n)


class ANewReading(unittest.TestCase):

    def test_an_event_takes_it_where_it_is_filed(self):
        d = records(("Initech", "reviewing your application for Data Intern",
                     [ev(1, "interview", "Initech", "2026-09-10", "reviewing your application for Data Intern")]))
        got = tracker.reread(d, ME, {key(1)}, [item(1, "applied", "Initech", "2026-09-10", "Data Intern")],
                             misfiled=misfiled)
        a = by_company(d)["Initech"]
        self.assertEqual([(e["kind"], e["role"]) for e in a["events"]], [("applied", "Data Intern")])
        self.assertEqual(a["role"], "Data Intern")              # its role came from that email's old reading
        self.assertEqual(got, {"updated": 1, "moved": 0, "dropped": 0, "added": 0})

    def test_an_event_filed_under_a_platform_goes_to_its_company(self):
        d = records(("Globex", "Analyst Intern", [ev(1, "applied", "Globex", "2026-09-01", "Analyst Intern")]),
                    ("CodeSignal", "", [ev(2, "oa", "CodeSignal", "2026-09-05")]))
        got = tracker.reread(d, ME, {key(2)}, [item(2, "oa", "Globex", "2026-09-05")], misfiled=misfiled)
        apps = by_company(d)
        self.assertNotIn("CodeSignal", apps)                    # nothing else held it
        self.assertEqual([e["kind"] for e in apps["Globex"]["events"]], ["applied", "oa"])
        self.assertEqual(d["seen"][key(2)], apps["Globex"]["id"])
        self.assertEqual(got["moved"], 1)

    def test_a_real_companys_event_stays_put_when_the_mail_names_another(self):
        d = records(("Hooli", "ML Intern", [ev(1, "applied", "Hooli", "2026-09-01", "ML Intern"),
                                            ev(2, "oa_done", "Hooli", "2026-09-10")]))
        self.assertFalse(tracker.same_company("Hooli", "Pied Piper"))
        tracker.reread(d, ME, {key(2)}, [item(2, "oa", "Pied Piper", "2026-09-10")], misfiled=misfiled)
        a = by_company(d)["Hooli"]
        self.assertEqual([e["kind"] for e in a["events"]], ["applied", "oa"])
        self.assertEqual(a["events"][1]["company"], "Pied Piper")
        self.assertEqual(len(d["apps"]), 1)

    def test_mail_that_is_no_longer_a_job_event_is_dropped(self):
        d = records(("Umbrella", "", [ev(1, "interview", "Umbrella", "2026-08-30")]),
                    ("Vandelay", "", [ev(2, "interview", "Vandelay", "2026-08-31")]))
        d["apps"][1]["note"] = "met them at the fair"
        got = tracker.reread(d, ME, {key(1), key(2)}, [], misfiled=misfiled)
        apps = by_company(d)
        self.assertNotIn("Umbrella", apps)                      # a job alert was its only email
        self.assertEqual(apps["Vandelay"]["events"], [])        # kept for its note
        self.assertNotIn(key(1), d["seen"])
        self.assertEqual(got["dropped"], 2)

    def test_mail_newly_read_as_an_event_is_filed(self):
        d = records(("Initech", "Data Intern", [ev(1, "applied", "Initech", "2026-09-10", "Data Intern")]))
        got = tracker.reread(d, ME, {key(1), key(2)}, [item(1, "applied", "Initech", "2026-09-10", "Data Intern"),
                                                       item(2, "interview", "Initech", "2026-09-20")],
                             misfiled=misfiled)
        self.assertEqual([e["kind"] for e in by_company(d)["Initech"]["events"]], ["applied", "interview"])
        self.assertEqual(got["added"], 1)


class NothingDoneByHandIsUndone(unittest.TestCase):

    def test_a_hand_moved_event_stays_where_it_was_moved(self):
        d = records(("Globex", "", [ev(1, "applied", "Globex", "2026-09-01")]),
                    ("CodeSignal", "", [ev(2, "oa", "CodeSignal", "2026-09-05", moved=True)]))
        tracker.reread(d, ME, {key(2)}, [item(2, "oa", "Globex", "2026-09-05")], misfiled=misfiled)
        apps = by_company(d)
        self.assertEqual(len(apps["CodeSignal"]["events"]), 1)
        self.assertTrue(apps["CodeSignal"]["events"][0]["moved"])

    def test_a_deleted_applications_mail_stays_gone(self):
        d = records(("Initech", "", [ev(1, "applied", "Initech", "2026-09-10")]))
        d["seen"][key(9)] = "deleted"
        tracker.reread(d, ME, {key(1), key(9)}, [item(1, "applied", "Initech", "2026-09-10"),
                                                 item(9, "interview", "Initech", "2026-09-12")], misfiled=misfiled)
        self.assertEqual([e["kind"] for e in by_company(d)["Initech"]["events"]], ["applied"])
        self.assertEqual(d["seen"][key(9)], "deleted")

    def test_other_mail_and_reported_applications_are_left_alone(self):
        reported = dict(ev(3, "applied", "Initech", "2026-09-09"), source="reported")
        other = dict(ev(4, "interview", "Initech", "2026-09-11"), account="other@example.test")
        d = records(("Initech", "", [reported, ev(1, "applied", "Initech", "2026-09-10"), other]))
        before = copy.deepcopy(d)
        tracker.reread(d, ME, {key(3), key(4)}, [], misfiled=misfiled)
        self.assertEqual(d, before)

    def test_reading_the_same_mail_twice_changes_nothing_the_second_time(self):
        d = records(("CodeSignal", "", [ev(2, "oa", "CodeSignal", "2026-09-05")]))
        items = [item(2, "oa", "Globex", "2026-09-05")]
        tracker.reread(d, ME, {key(2)}, items, misfiled=misfiled)
        after = copy.deepcopy(d)
        self.assertEqual(tracker.reread(d, ME, {key(2)}, items, misfiled=misfiled),
                         {"updated": 0, "moved": 0, "dropped": 0, "added": 0})
        self.assertEqual(d, after)


class AnApplicationNamedByAMisreading(unittest.TestCase):
    """tracker.reread, 2026-10-31: an application whose own mail no longer names its company was named by the
    old reading ("Performance" out of "Your application for Performance Engineer Intern ... at Initech")."""

    def test_its_mail_goes_to_the_company_the_mail_now_names(self):
        d = records(("Performance", "Performance Engineer Intern",
                     [ev(1, "applied", "Performance", "2026-09-10", "Performance Engineer Intern")]))
        got = tracker.reread(d, ME, {key(1)}, [item(1, "applied", "Initech", "2026-09-10",
                                                    "Performance Engineer Intern")], misfiled=misfiled)
        apps = by_company(d)
        self.assertNotIn("Performance", apps)
        self.assertEqual([e["kind"] for e in apps["Initech"]["events"]], ["applied"])
        self.assertEqual(got["moved"], 1)

    def test_one_email_that_still_names_it_keeps_it(self):
        d = records(("Hooli", "ML Intern", [ev(1, "applied", "Hooli", "2026-09-01", "ML Intern"),
                                            ev(2, "oa", "Hooli", "2026-09-10")]))
        tracker.reread(d, ME, {key(1), key(2)}, [item(1, "applied", "Hooli", "2026-09-01", "ML Intern"),
                                                 item(2, "oa", "Pied Piper", "2026-09-10")], misfiled=misfiled)
        self.assertEqual(len(d["apps"]), 1)
        self.assertEqual([e["kind"] for e in by_company(d)["Hooli"]["events"]], ["applied", "oa"])

    def test_an_event_under_an_address_written_out_moves_to_the_employer(self):
        d = records(("Initech", "", [ev(1, "applied", "Initech", "2026-09-01")]),
                    ("?", "", [ev(2, "oa", "?", "2026-09-05")]))
        tracker.reread(d, ME, {key(2)}, [item(2, "oa", "Initech", "2026-09-05")], misfiled=misfiled)
        apps = by_company(d)
        self.assertNotIn("?", apps)
        self.assertEqual([e["kind"] for e in apps["Initech"]["events"]], ["applied", "oa"])

    def test_a_note_or_a_platform_reading_keeps_it(self):
        d = records(("Performance", "", [ev(1, "applied", "Performance", "2026-09-10")]),
                    ("Globex Labs", "", [ev(2, "oa_done", "Globex Labs", "2026-09-12")]))
        d["apps"][0]["note"] = "asked about the team"
        tracker.reread(d, ME, {key(1), key(2)}, [item(1, "applied", "Initech", "2026-09-10"),
                                                 item(2, "oa_done", "CodeSignal", "2026-09-12")], misfiled=misfiled)
        apps = by_company(d)
        self.assertEqual(len(apps["Performance"]["events"]), 1)
        self.assertEqual(len(apps["Globex Labs"]["events"]), 1)


if __name__ == "__main__":
    unittest.main()
