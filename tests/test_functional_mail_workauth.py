# -*- coding: utf-8 -*-
"""What the mail scan reads about work authorization, and how it catches up on mail it read before it
looked.

A message body is never kept, so the question "does this email say the job is closed to someone who needs
a visa?" is answered while the body is in hand, and the answer (one sentence, or nothing) is all that is
stored. Mail read before the scan asked that question is fetched once more and asked.

No network and no mail account: imaplib is replaced by a mailbox of a few messages that answers the
searches and fetches mail.py makes, in the shapes imaplib returns them.
"""
import email.message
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

import inbox                        # noqa: E402
import mail                         # noqa: E402
import tracker                      # noqa: E402

ME = "ada@example.test"
POSTING_LINE = ("At this time, we're not considering applicants that need any type of immigration sponsorship "
                "(additional work authorization or permanent work authorization) now or in the future to work "
                "in the United States.")

# Read under the 2026-10-19 rules, the confirmation's pasted posting is red: the refusal and then the sentence
# naming F1-OPT and F1-CPT among those refused, quoted together.
PASTED = POSTING_LINE + " This includes, but IS NOT LIMITED TO: F1-OPT, F1-CPT, H-1B, TN, L-1, J-1, etc."
CONFIRMATION_SAYS = {"kind": "f1", "text": PASTED}

CONFIRMATION = (
    "Hi Ada,\n\nThank you for applying to Initech. With your application complete for the following job, "
    "here is what you can expect as next steps.\n\nSoftware Engineer Internship (2026-52513)\n\n"
    "Job posting text...\n<p><strong>Work Authorization/Sponsorship </strong></p>\n"
    "<p><span style=\"font-size: 12pt;\">" + POSTING_LINE.replace("we're", "we&rsquo;re") + " This includes, "
    "but IS NOT LIMITED TO: F1-OPT, F1-CPT, H-1B, TN, L-1, J-1, etc.</span></p>\n"
    "<p>Initech is an equal opportunity employer and an E-Verify participant. All qualified applicants will "
    "receive consideration for employment without regard to race, national origin, citizenship status.</p>\n")
BARE_REJECTION = (
    "Hi Ada!\n\nUpon review of your application, we've noticed you didn't meet at least one of the "
    "qualifications listed for the Software Engineer Internship position. Unfortunately, we're unable to move "
    "you forward in the process without those qualifications.\n")
REJECTION_WITH_A_REASON = (
    "Dear Ada,\n\nThank you for your interest in the Software Engineer Intern position at Globex. "
    "Unfortunately, we are unable to sponsor work visas for this role, so we will not be moving forward with "
    "your application.\n")
ASSESSMENT = ("Hi Ada,\n\nHooli invites you to complete a coding assessment for the Software Engineer Intern "
              "position. Please complete it within 7 days.\n")


def message(uid, sender, subject, date, body, recent):
    m = email.message.EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"] = sender, ME, subject, date
    m["Message-ID"] = "<m%d@example.test>" % uid
    m.set_content(body)
    return {"uid": str(uid).encode(), "raw": m.as_bytes(), "recent": recent,
            "day": mail.msg_date(date), "key": "%s:m%d@example.test" % (ME, uid)}


def mailbox():
    return [
        message(1, "Initech Careers <initech@talent.example>", "Thank you for applying at Initech",
                "Thu, 10 Sep 2026 12:00:00 +0000", CONFIRMATION, recent=False),
        message(2, "Initech Careers <initech@talent.example>", "Application Status - Software Engineer Internship",
                "Fri, 11 Sep 2026 12:00:00 +0000", BARE_REJECTION, recent=False),
        message(3, "Globex Recruiting <careers@globex.example>", "Update on your application to Globex",
                "Tue, 06 Oct 2026 12:00:00 +0000", REJECTION_WITH_A_REASON, recent=True),
        message(4, "Hooli <recruiting@hooli.example>", "Hooli coding assessment invitation",
                "Mon, 05 Oct 2026 12:00:00 +0000", ASSESSMENT, recent=True),
    ]


class FakeIMAP(object):
    """As much of imaplib.IMAP4_SSL as mail.py uses. A search is answered from its date term alone
    ("newer_than:30d" is the recent mail, "after:Y/M/D" everything from that day); a fetch returns
    (envelope, payload) pairs and the closing b")" the way imaplib does."""

    def __init__(self, messages):
        self.messages = {m["uid"]: m for m in messages}
        self.searches, self.body_fetches = [], []
        self.windows = []                   # (uid, bytes asked for) of every body fetch
        self.refuse = ()                    # body fetches of this many bytes fail, as a dropped line would

    def login(self, user, password):
        return "OK", [b"LOGIN completed"]

    def select(self, box, readonly=False):
        return "OK", [b"4"]

    def logout(self):
        return "BYE", [b"LOGOUT"]

    def uid(self, command, *args):
        if command == "SEARCH":
            query = args[1]
            self.searches.append(query)
            after = re.search(r"after:(\d{4})/(\d{2})/(\d{2})", query)
            if after:
                hits = [m for m in self.messages.values() if m["day"] >= "-".join(after.groups())]
            else:
                hits = [m for m in self.messages.values() if m["recent"]]
            return "OK", [b" ".join(sorted((m["uid"] for m in hits), key=int))]
        assert command == "FETCH", command
        wanted, what = args[0].split(b","), args[1]
        data = []
        for uid in wanted:
            m = self.messages.get(uid)
            if m is None:
                continue
            if "HEADER.FIELDS" in what:
                payload = m["raw"].split(b"\n\n", 1)[0] + b"\n\n"
            else:
                window = int(re.search(r"<0\.(\d+)>", what).group(1))
                if window in self.refuse:
                    raise OSError("connection reset")
                self.body_fetches.append(uid)
                self.windows.append((uid, window))
                payload = m["raw"][:window]
            data.append((b"%s (UID %s BODY[] {%d}" % (uid, uid, len(payload)), payload))
            data.append(b")")
        return "OK", data


def head(m):
    """The header dict mail.fetch_headers builds for a message."""
    return mail.fetch_headers(FakeIMAP([m]), [m["uid"]])[0]


class ReadingOneMessage(unittest.TestCase):

    def test_a_rejection_is_read_for_a_reason_given(self):
        found = mail.read_work_auth("rejection", "Update", REJECTION_WITH_A_REASON)
        self.assertEqual(found["kind"], "sponsorship")
        self.assertTrue(found["text"].startswith("Unfortunately, we are unable to sponsor work visas"))
        self.assertIsNone(mail.read_work_auth("rejection", "Application Status", BARE_REJECTION))

    def test_other_job_mail_is_read_for_the_posting_it_pastes(self):
        found = mail.read_work_auth("applied", "Thank you for applying at Initech", CONFIRMATION)
        self.assertEqual(found, CONFIRMATION_SAYS)
        self.assertIsNone(mail.read_work_auth("oa", "Hooli coding assessment invitation", ASSESSMENT))

    def test_only_a_rejection_is_read_the_lenient_way(self):
        # "Requires work authorization" is a reason in a rejection and a formality anywhere else.
        line = "This role requires work authorization in the United States."
        self.assertIsNotNone(mail.read_work_auth("rejection", "", line))
        self.assertIsNone(mail.read_work_auth("applied", "", line))


class TheItemTheScanMakes(unittest.TestCase):

    def item(self, n, kind):
        m = mailbox()[n - 1]
        body = mail.fetch_bodies(FakeIMAP([m]), [m["uid"]])[m["uid"]]["text"]
        return mail.make_item(ME, head(m), body, kind, "")

    def test_a_rejection_that_gives_the_reason_says_so_on_its_inbox_row(self):
        it = self.item(3, "rejection")
        self.assertEqual(it["work_auth_kind"], "sponsorship")
        self.assertTrue(it["work_auth"].startswith("Unfortunately, we are unable to sponsor work visas"))
        self.assertEqual(it["detail"], "gives the reason: no visa sponsorship")

    def test_a_bare_rejection_is_marked_as_read_with_nothing_found(self):
        it = self.item(2, "rejection")
        self.assertEqual((it["work_auth"], it["work_auth_kind"], it["detail"]), ("", "", ""))

    def test_a_confirmation_that_pastes_the_posting_keeps_its_sponsorship_line(self):
        it = self.item(1, "applied")
        self.assertEqual((it["work_auth"], it["work_auth_kind"]), (PASTED, "f1"))
        self.assertEqual(it["detail"], "")                  # not a reason given: nothing to announce yet

    def test_mail_that_is_not_about_an_application_is_not_read_for_it(self):
        m = mailbox()[3]
        it = mail.make_item(ME, head(m), ASSESSMENT, "important", "")
        self.assertNotIn("work_auth", it)

    def test_the_tracker_event_carries_it(self):
        e = tracker.event_from_item(self.item(3, "rejection"))
        self.assertEqual(e["work_auth_kind"], "sponsorship")


class CatchingUp(unittest.TestCase):
    """reread_work_auth: old job mail, fetched once more and asked."""

    def setUp(self):
        self.box = mailbox()
        self.M = FakeIMAP(self.box)
        self.key = {m["uid"]: m["key"] for m in self.box}

    def test_a_message_this_scan_already_has_the_header_of_needs_no_second_search(self):
        heads = mail.fetch_headers(self.M, [b"3", b"4"])
        out = mail.reread_work_auth(self.M, ME, heads, {self.key[b"4"]: ("oa", "2026-10-05")}, 30)
        self.assertEqual(out, {self.key[b"4"]: None})
        self.assertEqual(self.M.searches, [])
        self.assertEqual(self.M.body_fetches, [b"4"])

    def test_an_older_one_is_found_by_one_search_from_the_day_before_the_oldest(self):
        wanted = {self.key[b"1"]: ("applied", "2026-09-10"), self.key[b"2"]: ("rejection", "2026-09-11")}
        out = mail.reread_work_auth(self.M, ME, [], wanted, 30)
        self.assertEqual(out, {self.key[b"1"]: CONFIRMATION_SAYS, self.key[b"2"]: None})
        self.assertEqual(len(self.M.searches), 1)
        self.assertIn("after:2026/09/09", self.M.searches[0])
        self.assertEqual(sorted(self.M.body_fetches), [b"1", b"2"])     # and only the wanted bodies are read

    def test_a_message_no_longer_in_the_mailbox_is_answered_so_it_is_not_looked_for_again(self):
        gone = ME + ":deleted@example.test"
        out = mail.reread_work_auth(self.M, ME, [], {gone: ("applied", "2026-08-01")}, 30)
        self.assertEqual(out, {gone: None})

    def test_a_body_that_could_not_be_fetched_is_left_for_the_next_scan(self):
        wanted = {self.key[b"1"]: ("applied", "2026-09-10")}
        with mock.patch.object(mail, "fetch_bodies", lambda M, uids, progress=None: {}):
            self.assertEqual(mail.reread_work_auth(self.M, ME, [], wanted, 30), {})


# A confirmation with the whole posting pasted under it: the sponsorship paragraph is well past what a scan
# reads of a message, as it is in the real ones.
LONG_CONFIRMATION = (
    "Hi Ada,\n\nThank you for applying to Initech. With your application complete for the following job, "
    "here is what you can expect as next steps.\n\nSoftware Engineer Internship (2026-52513)\n\n"
    + "What you will do: build and operate services with the team that owns them. " * 500
    + "\n\nWork Authorization/Sponsorship\n\n" + POSTING_LINE + "\n")
LONG_REJECTION = BARE_REJECTION + "\n" + "Other roles you may like: Analyst Intern, Platform Intern. " * 600
LONG_AND_SILENT = ("Hi Ada,\n\nThank you for applying to Hooli for the Software Engineer Intern position.\n\n"
                   + "About Hooli: we make the world a better place. " * 700)


def long_mailbox():
    return [
        message(1, "Initech Careers <initech@talent.example>", "Thank you for applying at Initech",
                "Thu, 10 Sep 2026 12:00:00 +0000", LONG_CONFIRMATION, recent=True),
        message(2, "Initech Careers <initech@talent.example>", "Application Status - Software Engineer Internship",
                "Fri, 11 Sep 2026 12:00:00 +0000", LONG_REJECTION, recent=True),
        message(3, "Hooli <recruiting@hooli.example>", "Thank you for applying to Hooli",
                "Mon, 05 Oct 2026 12:00:00 +0000", LONG_AND_SILENT, recent=True),
        message(4, "Globex Careers <careers@globex.example>", "Thank you for applying at Globex",
                "Tue, 06 Oct 2026 12:00:00 +0000", CONFIRMATION, recent=True),
    ]


class ALongMessageIsReadFurther(unittest.TestCase):
    """A scan reads the first 24 KB of a message, which is enough to tell what it is. The sentence that
    closes a posting to visa holders sits at the end of a posting pasted under a confirmation, so job mail
    that was cut off and has said nothing is fetched once more, further."""

    def setUp(self):
        self.box = long_mailbox()
        self.M = FakeIMAP(self.box)
        self.key = {m["uid"]: m["key"] for m in self.box}
        self.assertGreater(len(self.box[0]["raw"]), mail.BODY_WINDOW)
        self.assertLess(len(self.box[0]["raw"]), mail.LONG_WINDOW)

    def parts(self, *uids):
        return mail.fetch_bodies(self.M, list(uids))

    def test_a_fetch_says_whether_the_message_ran_past_the_window(self):
        got = self.parts(b"1", b"4")
        self.assertEqual((got[b"1"]["cut"], got[b"4"]["cut"]), (True, False))
        self.assertNotIn("immigration sponsorship", got[b"1"]["text"])           # the window stopped short of it
        whole = mail.fetch_bodies(self.M, [b"1"], window=mail.LONG_WINDOW)[b"1"]
        self.assertEqual(whole["cut"], False)
        self.assertIn("immigration sponsorship", whole["text"])

    def test_the_line_past_the_window_is_found_by_reading_further(self):
        got = self.parts(b"1")
        out = mail.read_work_auth_of(self.M, [("a", "applied", "Thank you for applying", b"1", got[b"1"])])
        self.assertEqual(out, {"a": {"kind": "sponsorship", "text": POSTING_LINE}})
        self.assertEqual(self.M.windows, [(b"1", mail.BODY_WINDOW), (b"1", mail.LONG_WINDOW)])

    def test_only_what_could_still_say_something_is_fetched_again(self):
        got = self.parts(b"1", b"2", b"3", b"4")
        del self.M.windows[:]
        out = mail.read_work_auth_of(self.M, [("a", "applied", "s", b"1", got[b"1"]),       # long, silent so far
                                              ("b", "rejection", "s", b"2", got[b"2"]),     # long, but a rejection
                                              ("c", "applied", "s", b"3", got[b"3"]),       # long, silent throughout
                                              ("d", "applied", "s", b"4", got[b"4"])])      # short: all of it was read
        self.assertEqual(sorted(self.M.windows), [(b"1", mail.LONG_WINDOW), (b"3", mail.LONG_WINDOW)])
        self.assertEqual(out["a"]["kind"], "sponsorship")
        self.assertEqual((out["b"], out["c"]), (None, None))
        self.assertEqual(out["d"], CONFIRMATION_SAYS)

    def test_a_longer_read_that_fails_leaves_the_message_unanswered(self):
        got = self.parts(b"1", b"4")
        self.M.refuse = (mail.LONG_WINDOW,)
        out = mail.read_work_auth_of(self.M, [("a", "applied", "s", b"1", got[b"1"]),
                                              ("d", "applied", "s", b"4", got[b"4"])])
        self.assertEqual(list(out), ["d"])                  # nothing is claimed about the one not read to the end

    def test_the_scan_reads_a_new_long_confirmation_to_its_sponsorship_line(self):
        items = {i["key"]: i for i in self.scan()}
        self.assertEqual(items[self.key[b"1"]]["work_auth"], POSTING_LINE)
        self.assertEqual(items[self.key[b"2"]]["work_auth"], "")
        self.assertEqual(items[self.key[b"3"]]["work_auth"], "")
        self.assertEqual(sorted(u for u, w in self.M.windows if w == mail.LONG_WINDOW), [b"1", b"3"])

    def test_a_new_message_whose_longer_read_failed_is_left_unmarked_for_the_next_scan(self):
        self.M.refuse = (mail.LONG_WINDOW,)
        items = {i["key"]: i for i in self.scan()}
        self.assertNotIn("work_auth", items[self.key[b"1"]])
        self.assertNotIn("work_auth", tracker.event_from_item(items[self.key[b"1"]]))
        self.assertEqual(items[self.key[b"2"]]["work_auth"], "")                  # the rejection was read in full
        self.assertEqual(items[self.key[b"4"]]["work_auth"], PASTED)

    def test_catching_up_reads_an_old_long_confirmation_further_too(self):
        wanted = {self.key[b"1"]: ("applied", "2026-09-10"), self.key[b"2"]: ("rejection", "2026-09-11")}
        out = mail.reread_work_auth(self.M, ME, mail.fetch_headers(self.M, [b"1", b"2"]), wanted, 30)
        self.assertEqual(out, {self.key[b"1"]: {"kind": "sponsorship", "text": POSTING_LINE}, self.key[b"2"]: None})
        self.M.refuse = (mail.LONG_WINDOW,)
        again = mail.reread_work_auth(self.M, ME, mail.fetch_headers(self.M, [b"1", b"2"]), wanted, 30)
        self.assertEqual(again, {self.key[b"2"]: None})     # the long one waits for a scan that can read it

    def scan(self):
        import imaplib
        cfg = {"accounts": [ME], "hosts": {}, "scan_days": 30, "history_since": "2026-06-01"}
        with mock.patch.object(imaplib, "IMAP4_SSL", lambda *a, **k: self.M):
            return mail.scan_account(ME, "pw", cfg, 30, lambda t: None, known=set(), read={})


class AScanOfTheAccount(unittest.TestCase):
    """scan_account and scan_all with the mailbox above: uid 3 is new mail, the rest is mail the tracker
    already holds from before the scan read for work authorization."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="today-mail-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.box = mailbox()
        self.M = FakeIMAP(self.box)
        self.key = {m["uid"]: m["key"] for m in self.box}
        import imaplib
        import mailai
        for target, name, value in [(mail, "APP_DIR", self.home),
                                    (inbox, "INBOX_FILE", os.path.join(self.home, "inbox.json")),
                                    (imaplib, "IMAP4_SSL", lambda *a, **k: self.M),
                                    # the rules alone, whatever key the .env next to these tests holds
                                    (mailai, "from_env", lambda *a, **k: None)]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.cfg = {"accounts": [ME], "hosts": {}, "scan_days": 30, "history_since": "2026-06-01",
                    "passwords": {ME: "app-password"}}

    def test_scan_account_reads_new_mail_and_rereads_what_it_is_asked_to(self):
        known = {self.key[u] for u in (b"1", b"2", b"4")}
        again = {self.key[b"1"]: ("applied", "2026-09-10"), self.key[b"2"]: ("rejection", "2026-09-11"),
                 self.key[b"4"]: ("oa", "2026-10-05")}
        out, said = {}, []
        items = mail.scan_account(ME, "pw", self.cfg, 30, said.append, known=known, read={},
                                  reread=again, reread_out=out)
        self.assertEqual([(i["kind"], i["work_auth_kind"]) for i in items], [("rejection", "sponsorship")])
        self.assertEqual(out, {self.key[b"1"]: CONFIRMATION_SAYS, self.key[b"2"]: None, self.key[b"4"]: None})
        self.assertTrue(any("reading 3 earlier job messages again" in t for t in said))

    def test_a_reread_that_fails_does_not_cost_the_scan(self):
        out = {}
        with mock.patch.object(mail, "reread_work_auth", side_effect=OSError("connection reset")):
            items = mail.scan_account(ME, "pw", self.cfg, 30, lambda t: None, known=set(), read={},
                                      reread={self.key[b"1"]: ("applied", "2026-09-10")}, reread_out=out)
        self.assertEqual([i["kind"] for i in items], ["rejection", "oa"])       # the window's mail, all of it
        self.assertEqual(out, {})

    def seed_tracker(self):
        """applications.json as an install has it today: Initech's confirmation and rejection read long
        ago, with nothing recorded about work authorization either way."""
        tr = tracker.load(self.home)
        for uid, kind, day in ((b"1", "applied", "2026-09-10"), (b"2", "rejection", "2026-09-11")):
            tracker.ingest(tr, {"key": self.key[uid], "kind": kind, "date": day, "company": "Initech",
                                "role": "Software Engineer Internship", "subject": "x", "link": "",
                                "account": ME, "platform": "", "source": "mail"})
        tr["history"][ME] = {"since": "2026-06-01", "done": "2026-09-30 12:00"}
        tracker.save(self.home, tr)

    def test_scan_all_records_what_old_mail_says_and_the_company_is_blocked_for_it(self):
        self.seed_tracker()
        before = tracker.load(self.home)
        self.assertIsNone(tracker.work_auth_block(before["apps"][0]))

        res = mail.scan_all(self.cfg)

        self.assertEqual(res["errors"], {})
        tr = tracker.load(self.home)
        apps = {tracker.app_company(a): a for a in tr["apps"]}
        initech = {e["kind"]: e for e in apps["Initech"]["events"]}
        self.assertEqual(initech["applied"]["work_auth"], PASTED)
        self.assertEqual(initech["rejection"]["work_auth"], "")
        self.assertEqual(tracker.work_auth_block(apps["Initech"]),
                         {"source": "posting", "kind": "f1", "text": PASTED, "date": "2026-09-11", "stance": "red"})
        # The new rejection was read as it came in, and gives its own reason.
        globex = tracker.work_auth_block(apps["Globex"])
        self.assertEqual((globex["source"], globex["kind"], globex["stance"]), ("email", "sponsorship", "yellow"))
        self.assertEqual(tracker.work_auth_unread(tr, ME), {})

    def test_the_second_scan_rereads_nothing(self):
        self.seed_tracker()
        mail.scan_all(self.cfg)
        fetched = len(self.M.body_fetches)
        searches = len(self.M.searches)
        mail.scan_all(self.cfg)
        self.assertEqual(len(self.M.body_fetches), fetched)             # no body is read again
        self.assertEqual(len(self.M.searches), searches + 1)            # just the scan's own search


if __name__ == "__main__":
    unittest.main()
