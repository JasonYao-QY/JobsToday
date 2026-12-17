# -*- coding: utf-8 -*-
"""mail: what the 2026-10-31 re-check of every job message since Aug 18 found the rules misreading.

1. Wrapped text. An HTML message's source is wrapped wherever the sender's tool wrapped it. Those breaks are
   not line breaks, and keeping them cut sentences in two: "...instructions to complete the coding" /
   "assessment." read as an invitation on its own, so an application confirmation became an assessment, and
   "other applicants" / "who have..." hid a rejection. A plain-text message wrapped at 72 columns did the same.
2. A recruiter writing under her own name is not the employer ("Lee, Jordan" filed an interview under
   "Lee Jordan", apart from the application it belonged to).
3. School mail full of job words (a memo about a teaching-assessment initiative) is not an assessment.

Invented people, companies and domains throughout.
"""
import email.message
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mail                         # noqa: E402


def head(subject, sender="careers@initech.example", name="Initech Careers", unsub=False):
    return {"uid": b"1", "subject": subject, "from_name": name, "from_addr": sender, "date": "2026-10-05",
            "sent": "2026-10-05T14:00:00+00:00", "msgid": "<m1@example.test>", "unsub": unsub}


def html_body(html):
    """The text a scan reads out of a message whose only part is this HTML."""
    m = email.message.EmailMessage()
    m.set_content(html, subtype="html")
    return mail.body_text(m)


def plain_body(text):
    m = email.message.EmailMessage()
    m.set_content(text)
    return mail.body_text(m)


# The shape of a Workday-sent confirmation: the source is wrapped mid-sentence, with indentation.
CONFIRMATION_HTML = (
    "<!doctype html><html><head><style type=\"text/css\">div {\r\n  padding-top:5px;\r\n}</style></head>\r\n"
    "   <body><div>Dear Ada ,<br><br>Thanks for applying to Initech, where we are working to make our world better\r\n"
    "      for all.<br><br>If you are applying to a role that requires coding skills, you may receive an invitation\r\n"
    "      to take a coding assessment. You will receive a separate email within 24 hours (make\r\n"
    "      sure to check your SPAM folder) providing further instructions to complete the coding\r\n"
    "      assessment.<br><br>Sincerely,<br><br>Initech Talent Acquisition Team</div>\r\n"
    "      <!--[if mso | IE]><table><tr><td><![endif]--></body></html>")

REJECTION_HTML = (
    "<html><body><div>Dear Ada ,<br><br>Thank you for your interest in Globex and your recent application for our\r\n"
    "      Summer 2027 Internship - Data Engineering position.<br><br>While we appreciate your interest in Globex, we\r\n"
    "      have other applicants\r\n      who have a background and experiences that more closely fit our needs for\r\n"
    "      this particular position.<br><br>Sincerely,<br><br>Globex Talent Acquisition Team</div></body></html>")


class WrappedText(unittest.TestCase):

    def test_a_break_in_the_html_source_is_a_space_and_a_block_end_is_a_line(self):
        self.assertEqual(html_body("<div>one two\r\n   three.<br>four</div>"), "one two three.\nfour")

    def test_a_confirmation_whose_source_wraps_the_assessment_sentence_is_a_confirmation(self):
        body = html_body(CONFIRMATION_HTML)
        self.assertIn("instructions to complete the coding assessment.", body)
        self.assertEqual(mail.classify(head("Your application to 2027 Summer Intern - Software Engineering is in!",
                                            sender="initech@myworkday.example", name=""), body)[0], "applied")

    def test_a_rejection_whose_phrase_wraps_in_the_source_is_a_rejection(self):
        body = html_body(REJECTION_HTML)
        self.assertEqual(mail.classify(head("Application Status Update", sender="globex@myworkday.example",
                                            name="Globex"), body)[0], "rejection")

    def test_a_plain_message_wrapped_at_72_columns_reads_as_one_sentence(self):
        body = plain_body("Hi Ada,\n\nThank you for applying to Initech. If you are selected, we will send you a\n"
                          "separate email with instructions to complete the online\nassessment.\n\nInitech Recruiting\n")
        self.assertIn("complete the online assessment.", body)
        self.assertEqual(mail.classify(head("Thank you for applying to Initech"), body)[0], "applied")

    def test_lines_that_end_a_sentence_or_start_a_new_one_stay_apart(self):
        self.assertEqual(mail.tidy_text("Please complete it by Friday.\nnext steps\n\nBest,\nInitech"),
                         "Please complete it by Friday.\nnext steps\nBest,\nInitech")
        self.assertEqual(mail.tidy_text("Software Engineer Intern\nNew York, NY"), "Software Engineer Intern\nNew York, NY")


class WhoItIsFrom(unittest.TestCase):

    def company(self, name, sender, subject, body="Hi Ada,\nThank you for your time.\n"):
        hd = head(subject, sender=sender, name=name)
        return mail.company_from(hd, body, mail.classify(hd, body)[1])

    def test_a_recruiter_writing_under_her_own_name_is_not_the_employer(self):
        self.assertTrue(mail._person_name("Lee, Jordan", "jordan.lee@initech.example"))
        self.assertTrue(mail._person_name("Jordan Lee", "jlee@initech.example"))
        self.assertEqual(self.company("Lee, Jordan", "jordan.lee@initech.example", "Initech Interview Confirmation"),
                         "Initech")
        self.assertEqual(self.company("Jordan Lee", "jlee@globex.example", "Your interview"), "Globex")

    def test_an_outside_recruiter_carries_the_employer_in_the_name(self):
        self.assertEqual(self.company("Sam Rivera EXT-Globex", "sam.rivera.ext@globex.example",
                                      "Next Steps in Your Application Process"), "Globex")

    def test_a_company_that_signs_with_its_own_name_is_the_company(self):
        self.assertFalse(mail._person_name("Harbor Street", "recruiting@harborstreet.example"))
        self.assertFalse(mail._person_name("Morgan Hale", "morganhale@mh.example"))     # the name run together
        self.assertFalse(mail._person_name("Initech Careers", "jordan.lee@initech.example"))
        self.assertEqual(self.company("Harbor Street", "recruiting@harborstreet.example", "Thank you for applying"),
                         "Harbor Street")

    def test_a_team_or_a_possessive_is_not_part_of_the_name(self):
        self.assertEqual(mail.tidy_company("Careers at Initech"), "Initech")
        self.assertEqual(mail.tidy_company("Careers Initech"), "Initech")
        self.assertEqual(mail.tidy_company("Initech Human Resources"), "Initech")
        self.assertEqual(mail.tidy_company("Initech\u2019s Assessment Team"), "Initech")
        self.assertEqual(mail.tidy_company("Global Payments"), "Global Payments")

    def test_a_month_or_a_visa_is_never_a_company(self):
        for word in ("January", "October", "F-1", "H-1B", "OPT"):
            self.assertFalse(mail.plausible_company(word), word)


class SchoolMail(unittest.TestCase):

    def test_a_memo_about_teaching_assessment_is_not_an_assessment(self):
        body = ("Dear colleagues and students,\nWe are launching a teaching assessment initiative. Please complete "
                "the short assessment of your course by Nov 10. Faculty in a teaching role will receive details.\n")
        self.assertIsNone(mail.classify(head("Announcing the Teaching Assessment Initiative",
                                             sender="pkim@university.edu", name="Pat Kim"), body)[0])

    def test_a_meeting_with_a_professor_is_not_an_interview(self):
        body = "Hi students,\nYou will meet with Professor Rivera to talk about careers and roles in industry.\n"
        self.assertNotEqual(mail.classify(head("Exclusive meeting with Professor Rivera", sender="jlee@university.edu",
                                               name="Jordan Lee"), body)[0], "interview")

    def test_an_application_to_the_school_still_counts(self):
        body = "Hi Ada,\nThank you for applying to the teaching assistant position. We will review your application.\n"
        self.assertEqual(mail.classify(head("Your application for the TA position", sender="jlee@cs.university.edu",
                                            name="Jordan Lee"), body)[0], "applied")


if __name__ == "__main__":
    unittest.main()
