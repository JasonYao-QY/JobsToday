# -*- coding: utf-8 -*-
"""Functional: Check mail looks in Gmail for the applications no email backs yet, one search each.

A scan reads only the recent mail, so a confirmation that came while Check mail sat unpressed for weeks
is never read. After the scan, each reported application with no email gets one search of its own: the
employer's name, the job words the scan searches by, from a week before the report to six weeks after.
What turns up is read the way the scan reads mail, and only mail about that employer is filed. Each
application is looked for once (again a week after the report, if the first look came sooner), and the
panel says when and what came of it.

The mailbox is a fake IMAP server, as in the work-authorization tests, whose lookup searches go by their
date window and employer names the way Gmail's would. Everything is invented."""
import datetime as dt
import email.utils
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import confirm                      # noqa: E402
import inbox                        # noqa: E402
import mail                         # noqa: E402
import tracker                      # noqa: E402
from tests.test_functional_mail_workauth import ME, FakeIMAP, message      # noqa: E402

TODAY = dt.date.today()
REPORTED = TODAY - dt.timedelta(days=50)          # well past the 30 days a scan reads


def day(offset):
    return (REPORTED + dt.timedelta(days=offset)).isoformat()


def when(offset):
    return email.utils.format_datetime(dt.datetime.combine(REPORTED + dt.timedelta(days=offset), dt.time(15, 0),
                                                           tzinfo=dt.timezone.utc))


CONFIRMATION = ("Hi Ada,\n\nThank you for applying to the Software Engineer Intern position at Initech. We have "
                "received your application and our team will review it.\n\nBest,\nInitech Recruiting\n")
OTHER = ("Hi Ada,\n\nThank you for applying to the Data Analyst Intern position at Globex. We have received your "
         "application, and your internship at Initech caught our eye.\n\nGlobex Talent\n")
OLDER = ("Hi Ada,\n\nThank you for your interest in the Data Engineer Intern position at Initech. Unfortunately, "
         "we have decided to move forward with other candidates.\n")


def mailbox():
    return [
        message(11, "Initech Careers <careers@initech.example>", "Thank you for applying to Initech", when(1),
                CONFIRMATION, recent=False),
        message(12, "Globex Talent <talent@globex.example>", "Thank you for applying to Globex", when(2),
                OTHER, recent=False),
        message(13, "Initech Careers <careers@initech.example>", "Your application to Initech", when(-20),
                OLDER, recent=False),
    ]


class GmailIMAP(FakeIMAP):
    """A lookup's search ("after:… before:… (names) (job words)") is answered from its window and its first
    group of terms; a scan's own search, as before, from its date term."""

    def uid(self, command, *args):
        if command == "SEARCH" and "before:" in args[1]:
            q = args[1]
            self.searches.append(q)
            since, until = ("-".join(re.search(r"%s:(\d{4})/(\d{2})/(\d{2})" % w, q).groups()) for w in ("after", "before"))
            names = [t.strip().strip('\\"').lower() for t in re.search(r"\((.*?)\)", q).group(1).split(" OR ")]
            hits = [m for m in self.messages.values()
                    if since <= m["day"] < until and any(n in m["raw"].decode("utf-8", "replace").lower() for n in names)]
            return "OK", [b" ".join(sorted((m["uid"] for m in hits), key=int))]
        return FakeIMAP.uid(self, command, *args)


def reported(company, role, date):
    return {"key": "reported:%s:%s:%s" % (tracker.company_key(company), tracker.company_key(role), date),
            "date": date, "kind": "applied", "company": company, "role": role, "subject": "Reported: applied",
            "link": "", "account": "", "platform": "", "source": "reported"}


class LookingInGmail(unittest.TestCase):

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="today-lookup-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.box = mailbox()
        self.M = GmailIMAP(self.box)
        import imaplib
        import mailai
        for target, name, value in [(mail, "APP_DIR", self.home),
                                    (inbox, "INBOX_FILE", os.path.join(self.home, "inbox.json")),
                                    (imaplib, "IMAP4_SSL", lambda *a, **k: self.M),
                                    (mailai, "from_env", lambda *a, **k: None)]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.cfg = {"accounts": [ME], "hosts": {}, "scan_days": 30, "history_since": "2026-01-01",
                    "passwords": {ME: "app-password"}}
        tr = tracker.load(self.home)
        for company, role in (("Initech", "Software Engineer Intern"), ("Vandelay Industries", "Import Analyst Intern")):
            tracker.ingest(tr, reported(company, role, day(0)))
        tr["history"][ME] = {"since": "2026-01-01", "done": day(-60) + " 12:00"}       # read in full before
        tr["rules"] = {ME: mail.RULES_VERSION}                                          # under today's rules
        tracker.save(self.home, tr)

    def lookups(self):
        return [q for q in self.M.searches if "before:" in q]

    def test_a_confirmation_the_scan_missed_is_found_and_filed(self):
        res = mail.scan_all(self.cfg)
        self.assertEqual(res["errors"], {})
        self.assertEqual(res["looked_up"], 2)
        self.assertEqual(len(self.lookups()), 2)                          # one search per application
        self.assertTrue(any("newer_than:30d" in q for q in self.M.searches))    # the scan read the recent mail only
        initech = [q for q in self.lookups() if "Initech" in q][0]
        self.assertIn("after:%s before:%s" % (day(-7).replace("-", "/"), day(45).replace("-", "/")), initech)

        tr = tracker.load(self.home)
        apps = {tracker.app_company(a): a for a in tr["apps"]}
        self.assertEqual(sorted(apps), ["Initech", "Vandelay Industries"])    # Globex's mail only named Initech
        a = apps["Initech"]
        ev = tracker.evidence(a)
        self.assertEqual((ev["confirmed"], ev["by"], ev["step"], ev["auto"]), (True, "mail", "received", True))
        self.assertEqual(ev["event"]["date"], day(1))
        self.assertEqual((a["lookup"]["searched"], a["lookup"]["found"]), (2, 1))   # its confirmation and Globex's
        self.assertEqual(a["lookup"]["version"], confirm.LOOKUP_VERSION)
        self.assertEqual(len([e for e in a["events"] if e["source"] == "mail"]), 1)  # not the older rejection

        v = apps["Vandelay Industries"]
        self.assertFalse(tracker.evidence(v)["confirmed"])
        self.assertEqual((v["lookup"]["searched"], v["lookup"]["found"], v["lookup"]["on"]),
                         (0, 0, TODAY.isoformat()))
        self.assertEqual(res["tracker"]["unconfirmed"], 1)

        # The next Check mail looks for neither: one is backed now, and the other was looked for well after
        # its report. Nothing found is read twice.
        fetched = len(self.M.body_fetches)
        mail.scan_all(self.cfg)
        self.assertEqual(len(self.lookups()), 2)
        self.assertEqual(len(self.M.body_fetches), fetched)

    def test_a_first_or_full_read_looks_for_nothing(self):
        tr = tracker.load(self.home)
        tr["history"] = {}
        tracker.save(self.home, tr)
        res = mail.scan_all(self.cfg)
        self.assertEqual(res["looked_up"], 0)
        self.assertEqual(self.lookups(), [])

    def test_a_search_that_fails_is_tried_again_next_time(self):
        real = GmailIMAP.uid

        def flaky(this, command, *args):
            if command == "SEARCH" and "before:" in args[1] and "Vandelay" in args[1]:
                raise OSError("connection reset")
            return real(this, command, *args)

        with mock.patch.object(GmailIMAP, "uid", flaky):
            res = mail.scan_all(self.cfg)
        self.assertEqual(res["looked_up"], 1)
        tr = tracker.load(self.home)
        self.assertNotIn("lookup", [a for a in tr["apps"] if tracker.app_company(a) == "Vandelay Industries"][0])
        self.assertEqual([t["company"] for t in confirm.lookup_targets(tr)], ["Vandelay Industries"])


if __name__ == "__main__":
    unittest.main()
