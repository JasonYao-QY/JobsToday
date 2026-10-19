# -*- coding: utf-8 -*-
"""mailai.py: the model's second reading of the job mail the rules find ambiguous.

What is pinned here is what keeps it safe to have: it is asked only when mail.ambiguity says so; what it
is sent is the subject, the sender's domain, the send time and a trimmed, masked body; an answer is used
only when its quoted evidence is in the mail, and then only for the fields that need it; each message is
asked once; and any failure leaves the rules' reading as it was.

The model is a fake transport: no key, no network. Every message is invented.
"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mail                         # noqa: E402
import mailai                       # noqa: E402

ME = "ada@example.test"
SENT = "2026-10-05T14:00:00+00:00"
_TZ = os.environ.get("TZ")


def setUpModule():
    os.environ["TZ"] = "America/New_York"       # deadlines are shown on his clock
    time.tzset()


def tearDownModule():
    if _TZ is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = _TZ
    time.tzset()


def head(subject, sender="careers@initech.example", name="Initech Careers", msgid="<m1@example.test>"):
    return {"uid": b"1", "subject": subject, "from_name": name, "from_addr": sender, "date": "2026-10-05",
            "sent": SENT, "msgid": msgid, "unsub": False}


# The rules read nothing in it: job mail, no event they know.
QUESTION = head("Quick question about your candidacy")
QUESTION_BODY = ("Hi Ada,\nCould you tell me which office you prefer for the Software Engineer Intern role? "
                 "We would like to set up your onsite loop next week.\nThanks,\nSam")

# An assessment on a platform, the employer named only in a way the rules do not catch, and no deadline.
TEST_LINK = head("Your test link", sender="noreply@hackerrankforwork.com", name="HackerRank", msgid="<m2@example.test>")
TEST_BODY = ("Hi Ada,\nGlobex Dynamics has partnered with HackerRank for this test.\nHere is the link to your "
             "coding test. Please finish it soon.\n")


def answer(**fields):
    base = {"kind": "other", "company": "", "role": "", "due_iso": None, "tz": None, "confidence": 0.9,
            "evidence": ""}
    base.update(fields)
    return json.dumps(base)


class CutOff(str):
    """A reply that ran out of tokens before it finished."""


class Fake(object):
    """Answers each call with the next reply; a reply that is an exception is raised instead."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.sent = []

    def __call__(self, payload):
        self.sent.append(payload)
        reply = self.replies[min(len(self.sent), len(self.replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return {"content": [{"type": "text", "text": str(reply)}],
                "stop_reason": "max_tokens" if isinstance(reply, CutOff) else "end_turn"}


class Base(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.cache = os.path.join(self.dir, "mailai.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def reader(self, fake):
        return mailai.Reader("test-key", cache_path=self.cache, transport=fake)

    def read(self, fake, hd, body):
        return mail.read_one(ME, hd, body, auth=None, ai=self.reader(fake))


class WhatIsSent(Base):

    def test_the_subject_the_senders_domain_the_time_and_a_trimmed_masked_body(self):
        body = ("Hi Ada,\nCould you tell me which office you prefer for the Software Engineer Intern role? Call me "
                "at (212) 555-0199 or write to sam.recruiter@initech.example.\nThanks\n\n"
                "Sam Rivera\nUniversity Recruiting\n\nOn Mon, Oct 5, 2026 at 9:00 AM Ada <ada@example.test> "
                "wrote:\n> Here is my resume.\n")
        fake = Fake(answer(evidence="which office you prefer"))
        self.read(fake, QUESTION, body)
        payload = fake.sent[0]
        user = payload["messages"][0]["content"]
        self.assertEqual(payload["model"], "claude-haiku-5-5")
        self.assertEqual(payload["thinking"], {"type": "disabled"})     # thinking would eat the budget
        self.assertIn("From domain: initech.example", user)
        self.assertNotIn("careers@", user)
        self.assertIn("Sent: " + SENT, user)
        self.assertIn("[phone]", user)
        self.assertIn("[email]", user)
        self.assertNotIn("555-0199", user)
        self.assertNotIn("Here is my resume", user)          # quoted history
        self.assertNotIn("University Recruiting", user)      # the signature
        self.assertNotIn("test-key", json.dumps(payload))   # the key goes in a header, never the payload

    def test_the_body_is_cut_to_four_thousand_characters(self):
        self.assertEqual(len(mailai.trimmed("word " * 2000)), 4000)

    def test_the_key_never_shows(self):
        self.assertNotIn("test-key", repr(mailai.Reader("test-key", cache_path=self.cache)))


class WhenItIsAsked(Base):

    def test_not_when_the_rules_are_sure(self):
        fake = Fake(answer(kind="interview", evidence="not move forward"))
        hd = head("Update on your Initech application")
        body = ("Hi Ada,\nAfter careful consideration, we have decided not to move forward with your application "
                "for the Software Engineer Intern role.\n")
        item = self.read(fake, hd, body)
        self.assertEqual(fake.sent, [])
        self.assertEqual(item["kind"], "rejection")

    def test_once_per_message(self):
        fake = Fake(answer(kind="interview", evidence="set up your onsite loop"))
        reader = self.reader(fake)
        mail.read_one(ME, QUESTION, QUESTION_BODY, auth=None, ai=reader)
        mail.read_one(ME, QUESTION, QUESTION_BODY, auth=None, ai=self.reader(fake))   # a later scan
        self.assertEqual(len(fake.sent), 1)


class WhatIsUsed(Base):

    def test_an_event_the_rules_missed(self):
        item = self.read(Fake(answer(kind="interview", evidence="set up your onsite loop next week")),
                         QUESTION, QUESTION_BODY)
        self.assertEqual(item["kind"], "interview")
        self.assertEqual(item["ai"]["changed"], ["kind"])

    def test_nothing_when_the_quote_is_not_in_the_mail(self):
        item = self.read(Fake(answer(kind="interview", evidence="We are pleased to invite you to interview")),
                         QUESTION, QUESTION_BODY)
        self.assertIsNone(item)

    def test_nothing_when_it_is_unsure(self):
        item = self.read(Fake(answer(kind="interview", confidence=0.4, evidence="set up your onsite loop")),
                         QUESTION, QUESTION_BODY)
        self.assertIsNone(item)

    def test_other_does_not_undo_an_event_the_rules_saw(self):
        hd = head("Your Initech applications")
        body = ("Hi Ada,\nUnfortunately we will not be moving forward with the Data Analyst Intern role. We would "
                "like to invite you to interview for the Business Analyst Intern role instead.\n")
        item = self.read(Fake(answer(kind="other", evidence="invite you to interview")), hd, body)
        self.assertEqual(item["kind"], "rejection")

    def test_the_employer_and_the_deadline_when_the_rules_found_neither(self):
        fake = Fake(answer(kind="oa", company="Globex Dynamics", due_iso="2026-10-09T23:59:00-04:00",
                           evidence="Globex Dynamics has partnered with HackerRank"))
        item = self.read(fake, TEST_LINK, TEST_BODY)
        self.assertEqual(item["company"], "Globex Dynamics")
        self.assertEqual(item["due"], "2026-10-09 23:59")
        self.assertIn("closes", item["detail"])
        self.assertNotIn("no deadline found", item["detail"])
        self.assertEqual(sorted(item["ai"]["changed"]), ["company", "due"])

    def test_never_a_platform_and_no_change_for_the_same_company(self):
        item = self.read(Fake(answer(kind="oa", company="HackerRank", evidence="partnered with HackerRank")),
                         TEST_LINK, TEST_BODY)
        self.assertEqual(item["company"], "HackerRank")              # the rules' guess, still marked weak
        self.assertNotIn("ai", item)
        hd = head("Thank you for applying", sender="noreply@hooli.example", name="no-reply")
        body = "Hi Ada,\nThank you for applying to the Software Engineer Intern role at hooli.\n"
        item = self.read(Fake(answer(kind="applied", company="Hooli Inc", evidence="Thank you for applying")),
                         hd, body)
        self.assertEqual(item["company"], "Hooli")
        self.assertNotIn("ai", item)

    def test_not_a_company_the_mail_does_not_name_nor_a_deadline_before_it_was_sent(self):
        fake = Fake(answer(kind="oa", company="Hooli", due_iso="2026-10-05T09:00:00-04:00",
                           evidence="Here is the link to your coding test"))
        item = self.read(fake, TEST_LINK, TEST_BODY)
        self.assertEqual((item["company"], item["due"]), ("HackerRank", ""))
        self.assertNotIn("ai", item)


class WhenItFails(Base):

    def test_the_rules_reading_stands_and_the_message_is_asked_again_next_time(self):
        fake = Fake(urllib.error.URLError("offline"), answer(kind="interview", evidence="set up your onsite loop"))
        self.assertIsNone(self.read(fake, QUESTION, QUESTION_BODY))
        self.assertEqual(self.read(fake, QUESTION, QUESTION_BODY)["kind"], "interview")
        self.assertEqual(len(fake.sent), 2)

    def test_an_answer_cut_off_is_not_used_and_is_asked_again(self):
        cut = CutOff(answer(kind="interview", evidence="set up your onsite loop"))
        fake = Fake(cut, answer(kind="interview", evidence="set up your onsite loop"))
        self.assertIsNone(self.read(fake, QUESTION, QUESTION_BODY))
        self.assertEqual(self.read(fake, QUESTION, QUESTION_BODY)["kind"], "interview")

    def test_an_answer_that_is_not_the_json_asked_for(self):
        for reply in ("I think this is an interview.", json.dumps({"kind": "meeting", "evidence": "onsite"})):
            with self.subTest(reply=reply):
                hd = dict(QUESTION, msgid="<%s@example.test>" % len(reply))
                self.assertIsNone(self.read(Fake(reply), hd, QUESTION_BODY))

    def test_no_key_no_reader(self):
        with mock.patch.object(mailai.env, "get", return_value=""):
            self.assertIsNone(mailai.from_env(cache_path=self.cache))
        with mock.patch.object(mailai.env, "get", return_value="test-key"):
            self.assertIsInstance(mailai.from_env(cache_path=self.cache), mailai.Reader)


if __name__ == "__main__":
    unittest.main()
