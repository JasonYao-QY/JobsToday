# -*- coding: utf-8 -*-
"""Unit: which email confirms an application (tracker.evidence), the counts the panel shows for it
(tracker.totals), and the hand override (tracker.update with "confirm").

An application is confirmed when an email is filed under it: a confirmation (received), an assessment,
an interview or an offer (being dealt with), or a rejection (ended). Your own report is not an email."""
import unittest

import tests._support  # noqa: F401
import tracker as TR


def ev(kind, date, source="mail", **kw):
    e = {"key": "%s:%s:%s" % (source, kind, date), "date": date, "kind": kind, "company": "Initech", "role": "",
         "subject": "Re: your application", "link": "https://mail.example/%s" % date, "account": "me@example.test",
         "platform": "", "source": source, "uncertain": False}
    e.update(kw)
    return e


def app(*events, **kw):
    a = {"id": "a1", "company": "Initech", "role": "Software Engineer Intern", "created": events[0]["date"],
         "events": list(events), "manual": {}, "note": ""}
    a.update(kw)
    return a


class Evidence(unittest.TestCase):
    def test_a_report_alone_is_not_confirmed(self):
        r = TR.evidence(app(ev("applied", "2026-11-01", "reported")))
        self.assertEqual((r["confirmed"], r["by"], r["step"], r["event"]), (False, "", "", None))

    def test_the_furthest_email_says_how_far_it_went(self):
        a = app(ev("applied", "2026-11-01", "reported"), ev("applied", "2026-11-01"), ev("applied", "2026-11-02"),
                ev("oa", "2026-11-05"), ev("interview", "2026-11-09"))
        r = TR.evidence(a)
        self.assertEqual((r["confirmed"], r["by"], r["step"], r["label"]), (True, "mail", "progress", "In process"))
        self.assertEqual(r["event"]["kind"], "interview")                       # the latest of the progress mail
        self.assertEqual(r["steps"]["received"]["date"], "2026-11-01")          # the first confirmation
        self.assertTrue(r["receipt"])
        a["events"].append(ev("rejection", "2026-11-12"))
        self.assertEqual(TR.evidence(a)["step"], "ended")

    def test_a_rejection_alone_confirms_it_too(self):
        r = TR.evidence(app(ev("applied", "2026-11-01", "reported"), ev("rejection", "2026-11-04")))
        self.assertEqual((r["confirmed"], r["step"], r["receipt"]), (True, "ended", False))

    def test_mail_seeded_from_the_inbox_counts(self):
        self.assertTrue(TR.evidence(app(ev("applied", "2026-11-01", "seed")))["confirmed"])

    def test_mail_filed_by_matching_says_so(self):
        why = {"by": "reconcile", "on": "2026-11-17", "why": "same posting tenant (glimmergroup)"}
        r = TR.evidence(app(ev("applied", "2026-11-01", "reported"), ev("applied", "2026-11-01", matched=why)))
        self.assertTrue(r["auto"])
        self.assertEqual(r["event"]["matched"], why["why"])
        self.assertFalse(TR.evidence(app(ev("applied", "2026-11-01")))["auto"])

    def test_by_hand(self):
        r = TR.evidence(app(ev("applied", "2026-11-01", "reported"), manual={"confirm": "yes"}))
        self.assertEqual((r["confirmed"], r["by"], r["hand"]), (True, "hand", True))
        # An email outranks the hand: it says what happened.
        r = TR.evidence(app(ev("applied", "2026-11-01"), manual={"confirm": "yes"}))
        self.assertEqual((r["by"], r["hand"]), ("mail", True))

    def test_derive_carries_it(self):
        r = TR.derive(app(ev("applied", "2026-11-01", "reported")))
        self.assertIs(r["confirmed"], False)
        self.assertEqual(r["evidence"]["by"], "")
        self.assertIn("lookup", r)


class Counts(unittest.TestCase):
    def test_totals(self):
        d = {"apps": [app(ev("applied", "2026-11-01", "reported"), id="r"),
                      app(ev("applied", "2026-11-01"), id="m"),
                      app(ev("applied", "2026-11-01", "reported"), id="h", manual={"confirm": "yes"})],
             "seen": {}, "history": {}}
        t = TR.totals(d, today="2026-11-17")
        self.assertEqual((t["applications"], t["confirmed"], t["unconfirmed"], t["confirmed_by_hand"]), (3, 2, 1, 1))


class ByHand(unittest.TestCase):
    def test_update_confirm(self):
        d = {"apps": [app(ev("applied", "2026-11-01", "reported"))], "seen": {}, "history": {}}
        TR.update(d, "a1", {"confirm": "yes"})
        self.assertEqual(d["apps"][0]["manual"], {"confirm": "yes"})
        TR.update(d, "a1", {"confirm": ""})
        self.assertEqual(d["apps"][0]["manual"], {})
        with self.assertRaises(ValueError):
            TR.update(d, "a1", {"confirm": "maybe"})

    def test_moving_or_merging_by_hand_pins_the_mail(self):
        why = {"by": "reconcile", "on": "2026-11-17", "why": "x"}
        d = {"apps": [app(ev("applied", "2026-11-01", "reported"), id="r"),
                      app(ev("applied", "2026-11-01", matched=why), ev("oa", "2026-11-05", matched=why), id="m")],
             "seen": {}, "history": {}}
        d["seen"] = {e["key"]: a["id"] for a in d["apps"] for e in a["events"]}
        TR.move_event(d, "mail:oa:2026-11-05", "r")
        oa = [e for e in TR.find(d, "r")["events"] if e["kind"] == "oa"][0]
        self.assertTrue(oa["moved"])
        self.assertNotIn("matched", oa)
        TR.merge(d, "m", "r")
        got = [e for e in TR.find(d, "r")["events"] if e["source"] == "mail"]
        self.assertEqual(len(got), 2)
        self.assertTrue(all(e.get("moved") and "matched" not in e for e in got))
        self.assertIsNone(TR.find(d, "m"))


if __name__ == "__main__":
    unittest.main()
