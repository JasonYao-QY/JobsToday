# -*- coding: utf-8 -*-
"""Mail read under older rules is read once more, and the records take the new reading.

The scan reads only mail it has not seen, so a better reading of mail it already holds would never reach
the records: a confirmation once read as an interview would stay an interview. When applications.json was
read under an older mail.RULES_VERSION, the next scan reads the account's mail again from history_since,
keeps a copy of the records first, and hands the new reading to tracker.reread. Deleted applications stay
deleted, and the second scan reads nothing again.

The mailbox and the fake IMAP server are the ones the work-authorization tests use. Everything is invented.
"""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import inbox                        # noqa: E402
import mail                         # noqa: E402
import tracker                      # noqa: E402
from tests.test_functional_mail_workauth import ME, FakeIMAP, mailbox      # noqa: E402


class ReadAgainUnderNewRules(unittest.TestCase):

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="today-reread-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.box = mailbox()
        self.M = FakeIMAP(self.box)
        self.key = {m["uid"]: m["key"] for m in self.box}
        import imaplib
        import mailai
        for target, name, value in [(mail, "APP_DIR", self.home),
                                    (inbox, "INBOX_FILE", os.path.join(self.home, "inbox.json")),
                                    (imaplib, "IMAP4_SSL", lambda *a, **k: self.M),
                                    (mailai, "from_env", lambda *a, **k: None)]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.cfg = {"accounts": [ME], "hosts": {}, "scan_days": 30, "history_since": "2026-06-01",
                    "passwords": {ME: "app-password"}}

    def seed(self):
        """Records as the older rules left them: Initech's confirmation read as an interview, Hooli's
        assessment filed under the platform's name, and Initech's rejection's application deleted by hand."""
        tr = tracker.load(self.home)
        old = [(b"1", "interview", "Initech", "2026-09-10"), (b"4", "oa", "CodeSignal", "2026-10-05")]
        for uid, kind, company, day in old:
            tracker.ingest(tr, {"key": self.key[uid], "kind": kind, "date": day, "company": company, "role": "",
                                "subject": "x", "link": "", "account": ME, "platform": "", "source": "mail"})
        tr["seen"][self.key[b"2"]] = "deleted"
        tr["history"][ME] = {"since": "2026-06-01", "done": "2026-09-30 12:00"}
        tracker.save(self.home, tr)

    def test_the_records_take_the_new_reading_once(self):
        self.seed()
        res = mail.scan_all(self.cfg)
        self.assertEqual(res["errors"], {})
        tr = tracker.load(self.home)
        apps = {tracker.app_company(a): a for a in tr["apps"]}
        self.assertEqual([e["kind"] for e in apps["Initech"]["events"]], ["applied"])   # not an interview
        self.assertNotIn("CodeSignal", apps)
        self.assertEqual([e["kind"] for e in apps["Hooli"]["events"]], ["oa"])
        self.assertEqual(tr["seen"][self.key[b"2"]], "deleted")                       # stays deleted
        self.assertEqual(tr["rules"], {ME: mail.RULES_VERSION})
        self.assertEqual(res["reread"][ME]["moved"], 1)
        # The records as they were are kept, once.
        backup = os.path.join(self.home, "backup-before-reread-%s" % mail.RULES_VERSION, "applications.json")
        self.assertTrue(os.path.exists(backup))

        fetched = len(self.M.body_fetches)
        mail.scan_all(self.cfg)
        self.assertEqual(len(self.M.body_fetches), fetched)                         # nothing is read again

    def test_an_application_filed_under_a_recruiters_name_goes_to_the_employer(self):
        """Older rules took the display name "Lee, Jordan" for the employer. The new reading names Initech, and
        the interview joins Initech's application; the application named after the recruiter goes."""
        from tests.test_functional_mail_workauth import message
        self.box.append(message(5, '"Lee, Jordan" <jordan.lee@initech.example>', "Initech Interview Confirmation",
                                "Wed, 07 Oct 2026 12:00:00 +0000",
                                "Hi Ada,\nYour interview with Initech is scheduled for Friday at 2 PM ET.\n", recent=True))
        self.M = FakeIMAP(self.box)
        self.key = {m["uid"]: m["key"] for m in self.box}
        self.seed()
        tr = tracker.load(self.home)
        tracker.ingest(tr, {"key": self.key[b"5"], "kind": "interview", "date": "2026-10-07", "company": "Lee Jordan",
                            "role": "", "subject": "Initech Interview Confirmation", "link": "", "account": ME,
                            "platform": "", "source": "mail"})
        tracker.save(self.home, tr)
        mail.scan_all(self.cfg)
        apps = {tracker.app_company(a): a for a in tracker.load(self.home)["apps"]}
        self.assertNotIn("Lee Jordan", apps)
        self.assertEqual([e["kind"] for e in apps["Initech"]["events"]], ["applied", "interview"])

    def test_a_first_scan_needs_no_second_reading(self):
        mail.scan_all(self.cfg)
        tr = tracker.load(self.home)
        self.assertEqual(tr["rules"], {ME: mail.RULES_VERSION})
        self.assertFalse(os.path.exists(os.path.join(self.home, "backup-before-reread-%s" % mail.RULES_VERSION)))


if __name__ == "__main__":
    unittest.main()
