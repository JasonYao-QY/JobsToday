# -*- coding: utf-8 -*-
"""mail.read_due: the deadline one job mail sets, by his rules of 2026-10-19.

  - never the send time, and nothing at or before it
  - a relative window counts from when the mail was sent, to the minute
  - a time is read in the zone the mail names; "EST" written in October means Eastern time as it is then
  - when a mail gives several, the earliest wins, but an exact date beats the rounder window it spells out
  - no deadline is better than a wrong one: "no firm deadline", a time limit once started, a promise to
    write back, a forwarded header's date

Every sentence is invented, in the shapes the labeled corpus showed. Read on New York's clock, as the scan
reads mail on his Mac.
"""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mail                         # noqa: E402

SENT = "2026-10-05T14:00:00+00:00"      # a Monday, 10:00 in New York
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


def due(text, sent=SENT):
    return mail.read_due(text, sent[:10], sent)["due"]


class Windows(unittest.TestCase):

    def test_counted_from_the_send_time_to_the_minute(self):
        self.assertEqual(due("Please complete the assessment within 72 hours."), "2026-10-08 10:00")
        self.assertEqual(due("You will have 7 days to complete it once you receive your link."), "2026-10-12 10:00")
        self.assertEqual(due("The test will remain open for 30 days from the date it is received."),
                         "2026-11-04 09:00")                 # 30 days later, after the clocks go back

    def test_numbers_in_words_and_in_markdown(self):
        self.assertEqual(due("Please complete the pre-interview assessment within *5 days* of receiving this."),
                         "2026-10-10 10:00")
        self.assertEqual(due("Complete the online assessment no later than one week from now."), "2026-10-12 10:00")

    def test_business_days_skip_the_weekend(self):
        self.assertEqual(due("Please complete the assessment within 5 business days."), "2026-10-12 10:00")

    def test_counted_from_the_application_is_marked_so_the_inbox_can_recount_it(self):
        got = mail.read_due("Please complete it within 7 days from the time of application.", SENT[:10], SENT)
        self.assertEqual((got["from"], got["window"]), ("application", (7, "days")))

    def test_a_window_about_something_else_is_not_a_deadline(self):
        for text in ("If you don't receive this email within 2 days, please contact us.",
                     "Once you begin, you will have 2 hours to complete and submit your work.",
                     "We will get back to you within 5 business days.",
                     "We recommend completing this assessment within 7 days, although there is no firm deadline."):
            with self.subTest(text=text):
                self.assertEqual(due(text), "")


class Dates(unittest.TestCase):

    def test_est_written_in_october_is_eastern_daylight_time(self):
        self.assertEqual(due("Please complete the assessment by October 9, 2026 at 11:59 PM EST."),
                         "2026-10-09 23:59")

    def test_another_zone_is_converted_to_his_clock(self):
        self.assertEqual(due("Your current assessment will expire on 18 October 2026 07:04:19 UTC if not "
                             "completed."), "2026-10-18 03:04")
        self.assertEqual(due("You have until the following time to start your assessment:\n"
                             "- 00:04, 18 October 2026 (PDT)\n- 03:04, 18 October 2026 (EDT)"), "2026-10-18 03:04")

    def test_an_interview_time(self):
        self.assertEqual(due("You are scheduled for Friday, October 16th from 9:00 - 9:45 AM ET with the team."),
                         "2026-10-16 09:00")

    def test_a_day_with_no_time_is_that_day(self):
        self.assertEqual(due("The deadline to complete the challenge is October 12, 2026."), "2026-10-12")


class SeveralDeadlines(unittest.TestCase):

    def test_the_earliest_wins(self):
        text = ("Please complete the assessment within the next 7 days.\n"
                "End Login Date/Time: 29 Oct 2026 04:46 PM GMT")
        self.assertEqual(due(text), "2026-10-12 10:00")

    def test_an_exact_date_beats_the_window_it_spells_out(self):
        text = "Your assessments will expire in 7 days at 11:00pm PT on Monday, October 12, 2026."
        self.assertEqual(due(text), "2026-10-13 02:00")


class NeverTheSendTime(unittest.TestCase):

    def test_the_header_lines_of_quoted_mail_are_history(self):
        text = ("Thanks, Ada, that works.\n-----Original Message-----\nFrom: Initech Recruiting\n"
                "Sent: Tuesday, October 6, 2026 10:00 AM\nSubject: Interview availability by October 9, 2026\n")
        self.assertEqual(due(text), "")

    def test_a_date_at_or_before_the_send_time_is_about_something_else(self):
        self.assertEqual(due("We received your application on October 1, 2026 and it is under review by October "
                             "5, 2026 at 10:00 AM ET."), "")


if __name__ == "__main__":
    unittest.main()
