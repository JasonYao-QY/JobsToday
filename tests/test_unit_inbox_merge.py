# -*- coding: utf-8 -*-
"""inbox.merge_inbox and inbox.resolve_windows: one row per assessment, with the deadline he has to meet.

  - a window counted "from the time of application" is counted from the first mail about it
  - a reminder is the assessment it reminds of (one sent before it), and the latest mail's deadline is
    the one shown
  - a different platform is a different assessment
  - "completed" closes the assessments sent before it, not one sent after
  - an expired link closes its assessment and then hides itself

Items are built the way mail.make_item builds them, for invented companies. Dates are relative to today,
because the inbox keeps 90 days.
"""
import datetime as dt
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import inbox                        # noqa: E402

BASE = dt.datetime.now(dt.timezone.utc).replace(hour=14, minute=0, second=0, microsecond=0) - dt.timedelta(days=20)
_n = [0]


def at(days, hours=0):
    return BASE + dt.timedelta(days=days, hours=hours)


def local(t):
    return t.astimezone().strftime("%Y-%m-%d %H:%M")


def item(kind, company, sent, title="", due="", platform="", **more):
    _n[0] += 1
    return dict({"id": "i%d" % _n[0], "key": "ada@example.test:m%d" % _n[0], "account": "ada@example.test",
                 "date": sent.astimezone().date().isoformat(), "sent": sent.isoformat(), "company": company,
                 "kind": kind, "platform": platform, "title": title or kind, "role": "", "detail": "", "due": due,
                 "due_text": "", "mins": None, "status": "done" if kind == "oa_done" else "open", "link": ""},
                **more)


def merged(*found):
    box = {"items": [], "updated": "", "accounts": [], "errors": {}}
    inbox.merge_inbox(box, list(found), ["ada@example.test"], {})
    return box["items"]


def oas(items):
    return [i for i in items if i["kind"] == "oa"]


class CountedFromTheApplication(unittest.TestCase):

    def test_the_window_starts_at_the_first_mail_about_it(self):
        applied = item("applied", "Globex", at(0))
        reminder = item("oa", "Globex", at(3), title="Reminder: Globex assessment", due=local(at(10)),
                        due_from="application", due_window=[7, "days"])
        inbox.resolve_windows([applied, reminder])
        self.assertEqual(reminder["due"], local(at(7)))
        self.assertIn("closes", reminder["detail"])

    def test_mail_from_another_company_or_from_long_before_does_not_count(self):
        other = item("applied", "Hooli", at(0))
        old = item("applied", "Globex", at(-40))
        invite = item("oa", "Globex", at(3), due=local(at(10)), due_from="application", due_window=[7, "days"])
        inbox.resolve_windows([other, old, invite])
        self.assertEqual(invite["due"], local(at(10)))


class OneRowPerAssessment(unittest.TestCase):

    def test_a_reminder_is_the_assessment_it_reminds_of_and_its_deadline_wins(self):
        invite = item("oa", "Globex", at(0), title="Globex coding assessment", due=local(at(7)))
        reminder = item("oa", "Globex Corporation", at(9), title="Reminder: complete your assessment",
                        due=local(at(12)))
        rows = oas(merged(invite, reminder))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["due"], local(at(12)))

    def test_a_reminder_only_reminds_of_an_assessment_sent_before_it(self):
        # The second round arrives after the reminder; the reminder belongs with the invite, whose deadline
        # only it states.
        invite = item("oa", "Globex", at(0), title="Globex coding assessment")
        reminder = item("oa", "Globex", at(3), title="Reminder: complete your assessment", due=local(at(7)))
        second = item("oa", "Globex", at(5), title="Globex: your second-round assessment", due=local(at(12)))
        rows = oas(merged(invite, reminder, second))
        self.assertEqual(sorted(r["due"] for r in rows), [local(at(7)), local(at(12))])

    def test_the_invite_and_the_platform_mail_are_one_assessment(self):
        invite = item("oa", "Globex", at(0), title="Next steps")
        platform = item("oa", "Globex", at(0, 2), title="Globex invites you", due=local(at(7)),
                        platform="HackerRank")
        rows = oas(merged(invite, platform))
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["due"], rows[0]["platform"]), (local(at(7)), "HackerRank"))

    def test_a_different_platform_is_a_different_assessment(self):
        first = item("oa", "Globex", at(0), due=local(at(7)), platform="HackerRank")
        second = item("oa", "Globex", at(1), due=local(at(7)), platform="Codility")
        self.assertEqual(len(oas(merged(first, second))), 2)


class ClosedBy(unittest.TestCase):

    def test_completed_closes_what_was_sent_before_it(self):
        invite = item("oa", "Globex", at(0), due=local(at(7)))
        done = item("oa_done", "Globex Corporation", at(2), platform="HackerRank")
        later = item("oa", "Globex", at(5), title="Globex: your second-round assessment", due=local(at(12)),
                     platform="Codility")
        rows = {i["id"]: i for i in merged(invite, done, later)}
        self.assertEqual(rows[invite["id"]]["status"], "done")
        self.assertEqual(rows[later["id"]]["status"], "open")

    def test_an_expired_link_closes_its_assessment_and_hides_itself(self):
        invite = item("oa", "Globex", at(0), due=local(at(3)))
        expired = item("oa_expired", "Globex", at(4))
        rows = {i["id"]: i for i in merged(invite, expired)}
        self.assertEqual(rows[invite["id"]]["status"], "done")
        self.assertIn("expired", rows[invite["id"]]["detail"])
        self.assertEqual(rows[expired["id"]]["status"], "hidden")
        self.assertNotIn(expired["id"], [i["id"] for i in inbox.inbox_visible({"items": list(rows.values())})])



class ReadAgain(unittest.TestCase):
    """A message the scan reads again (new rules) replaces its row and keeps what was done to it."""

    def test_the_same_kind_keeps_its_status_another_kind_starts_fresh_and_hidden_stays_hidden(self):
        done = dict(item("oa", "Globex", at(0), due=local(at(7))), status="done")
        wrong = dict(item("interview", "Initech", at(1)), status="done")
        hidden = dict(item("interview", "Hooli", at(2)), status="hidden")
        box = {"items": [done, wrong, hidden], "updated": "", "accounts": [], "errors": {}}
        again = [dict(done, status="open", detail="read again"), dict(wrong, kind="applied", status="open"),
                 dict(hidden, kind="applied", status="open")]
        inbox.merge_inbox(box, again, ["ada@example.test"], {})
        rows = {i["id"]: i for i in box["items"]}
        self.assertEqual((rows[done["id"]]["status"], rows[done["id"]]["detail"]), ("done", "read again"))
        self.assertEqual((rows[wrong["id"]]["kind"], rows[wrong["id"]]["status"]), ("applied", "open"))
        self.assertEqual(rows[hidden["id"]]["status"], "hidden")


if __name__ == "__main__":
    unittest.main()
