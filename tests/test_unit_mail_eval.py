# -*- coding: utf-8 -*-
"""mail_eval.py, the harness that measures the mail scan on his private labeled corpus: here on three
invented messages, so the counts it prints can be trusted when the corpus is his."""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mail_eval                    # noqa: E402

_TZ = os.environ.get("TZ")


def setUpModule():
    os.environ["TZ"] = "America/New_York"
    time.tzset()


def tearDownModule():
    if _TZ is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = _TZ
    time.tzset()


def case(id_, subject, body, kind, company="Initech", role="", due=None, sender="careers@initech.example"):
    return {"id": id_, "subject": subject, "from": sender, "date": "2026-10-05T14:00:00Z", "body": body,
            "kind": kind, "company": company, "role": role, "due": due, "flags": [], "unsure": False, "note": ""}


CASES = [
    case("c1", "Initech coding assessment", "Hi Ada,\nPlease complete the coding assessment for the Software "
         "Engineer Intern position within 72 hours.\n", "oa", role="Software Engineer Intern",
         due="2026-10-08T10:00:00-04:00"),
    case("c2", "Update on your application", "Hi Ada,\nAfter careful consideration, we have decided not to move "
         "forward with your application.\n", "rejection"),
    # Labeled an interview, and the rules read it as nothing: a miss that must be counted.
    case("c3", "Quick question", "Hi Ada,\nCould we find a time for you to meet the team next week?\n",
         "interview"),
]


class TheReport(unittest.TestCase):

    def test_the_counts(self):
        text, numbers = mail_eval.report(mail_eval.run(CASES))
        self.assertEqual((numbers["messages"], numbers["kind_right"], numbers["missed"]), (3, 2, 1))
        self.assertEqual((numbers["due_labeled"], numbers["due_exact"], numbers["due_invented"]), (1, 1, 0))
        self.assertEqual((numbers["company_wrong"], numbers["role_wrong"]), (0, 0))
        self.assertEqual(numbers["matrix"]["interview>other"], 1)
        self.assertIn("Missed OAs, interviews and rejections: 1", text)


if __name__ == "__main__":
    unittest.main()
