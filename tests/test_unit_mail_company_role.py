# -*- coding: utf-8 -*-
"""Which employer a job message is from (mail._company_how) and which role it names (tracker.extract_role).

The employer is read from the strongest place that has it: the sender's display name, then the subject and
the body (the body first for an assessment platform's mail, whose subject is often its own name), then a
Workday or iCIMS tenant in the sender's address, and only then the sender's domain. A platform or ATS is
never the employer. The second value says where the name came from; "domain" and "platform" are weak, and
mail.ambiguity asks the model about those.

All companies, people and addresses are invented (vendor domains aside, which the rules key on).
"""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mail                         # noqa: E402
import tracker                      # noqa: E402


def head(subject, sender, name=""):
    return {"uid": b"1", "subject": subject, "from_name": name, "from_addr": sender, "date": "2026-10-05",
            "sent": "2026-10-05T14:00:00+00:00", "msgid": "<m1@example.test>", "unsub": False}


def company(subject, sender, name="", body="Hi Ada,\nThank you.", platform=""):
    return mail._company_how(head(subject, sender, name), body, platform)


class TheEmployer(unittest.TestCase):

    def test_the_display_name_without_its_team_words(self):
        self.assertEqual(company("Thank you for applying", "jobs@initech.example", "Initech Recruiting Team"),
                         ("Initech", "name"))

    def test_platform_mail_names_the_employer_in_the_body_or_the_subject(self):
        self.assertEqual(company("Your assessment invitation", "support@hackerrankforwork.com", "HackerRank",
                                 "Hi Ada,\nYou have been invited by Globex to take a coding test.", "HackerRank"),
                         ("Globex", "body"))
        self.assertEqual(company("Globex invites you to take an assessment", "support@hackerrankforwork.com",
                                 "HackerRank Team", "Hi Ada,\nPlease take the test.", "HackerRank"),
                         ("Globex", "subject"))

    def test_the_platform_is_never_the_employer_and_says_it_is_a_guess(self):
        self.assertEqual(company("Your test link", "noreply@hackerrankforwork.com", "HackerRank",
                                 "Hi Ada,\nHere is your test link.", "HackerRank"), ("HackerRank", "platform"))

    def test_a_workday_tenant(self):
        self.assertEqual(company("Thank you for applying", "myglobexhr@myworkday.com", "Workday"),
                         ("Globex", "workday"))

    def test_the_sender_domain_is_the_last_resort(self):
        self.assertEqual(company("Thank you for applying", "noreply@hooli.example", "no-reply"),
                         ("Hooli", "domain"))

    def test_an_address_in_the_display_name_is_not_a_name(self):
        self.assertEqual(company("Thank you for applying", "talent@hooli.example", "talent@hooli.example"),
                         ("Hooli", "domain"))

    def test_the_team_named_in_the_signature(self):
        body = "Hi Ada,\nThank you for your interest in the Data Science Intern position.\nThank you!\n" \
               "Early Talent Programs at Globex"
        self.assertEqual(company("Thank you for your application", "no-reply@us.greenhouse-mail.io", "", body),
                         ("Globex", "body"))
        long_body = "Hi Ada,\nThank you for completing the assessment.\n" + "Your results are private. " * 80 + \
            "\nBest regards,Globex Campus Recruiting Team\n"
        self.assertEqual(company("Thank You: Assessment Completion", "noreply@criteriacorp.com", "", long_body,
                                 "Criteria"), ("Globex", "body"))

    def test_the_name_he_is_greeted_by_is_not_a_company(self):
        self.assertEqual(company("Ada Lovelace - Software Engineer Intern", "jobs@greenhouse-mail.io", "",
                                 "Hi Ada,\nThank you for your application to Hooli."), ("Hooli", "body"))

    def test_a_short_name_is_shown_as_the_name_its_applications_are_under(self):
        with mock.patch.dict(tracker.ALIASES, {"gx": "Globex Corporation"}):
            self.assertEqual(tracker.canonical_company("GX"), "Globex Corporation")
            self.assertTrue(tracker.same_company("GX", "Globex Corporation"))
            self.assertEqual(company("Coding assessment", "x@codesignal.com", "CodeSignal",
                                     "Hi Ada,\nThe assessment from GX is ready.", "CodeSignal"),
                             ("Globex Corporation", "body"))


class FiledUnderNoEmployer(unittest.TestCase):

    def test_a_platform_a_mail_service_or_a_stray_word(self):
        for name in ("CodeSignal", "Greenhouse-mail", "Qualtrics Survey", "OA", "?", ""):
            self.assertTrue(mail.misfiled(name), name)
        for name in ("Initech", "The Globex Group", "Hooli Capital"):
            self.assertFalse(mail.misfiled(name), name)


def role(body, subject="Thank you", company_="Initech"):
    return tracker.extract_role(subject, body, company_)


class TheRole(unittest.TestCase):

    def test_workdays_receipt_line(self):
        self.assertEqual(role("Business Process: Job Application: Ada Lovelace - R-12345 Software Engineer Intern\n"
                              "Subject: Ada Lovelace"), "Software Engineer Intern")

    def test_the_following_position(self):
        self.assertEqual(role("Thank you for applying for the following position: Data Science Intern - Summer "
                              "2027\nWe will review."), "Data Science Intern - Summer 2027")
        self.assertEqual(role("We have received your application for the following position:\n\nResearch "
                              "Scientist - Intern\n\nWhat happens next"), "Research Scientist - Intern")

    def test_the_role_after_a_dash_in_the_subject(self):
        self.assertEqual(role("Hi Ada,\nThanks.", subject="Your application – Quantitative Research Intern"),
                         "Quantitative Research Intern")

    def test_the_role_an_assessment_is_for(self):
        self.assertEqual(role("Hi Ada,\nInitech invites you to take the coding assessment for the Software "
                              "Engineer Intern position."), "Software Engineer Intern")

    def test_the_company_and_requisition_words_are_not_part_of_it(self):
        self.assertEqual(role("Hi Ada,\nThank you for applying to Initech's 2027 Summer Internship Program."),
                         "2027 Summer Internship Program")
        self.assertEqual(role("Hi Ada,\nThank you for applying to the Initech Req R530117 Data Engineering "
                              "Internship position."), "Data Engineering Internship")

    def test_where_it_stops(self):
        self.assertEqual(role("Hi Ada,\nWe are reviewing your application for Machine Learning Intern on "
                              "10/02/2026."), "Machine Learning Intern")
        self.assertEqual(role("Hi Ada,\nThank you for applying to Data Analyst Intern positions which we review "
                              "weekly."), "Data Analyst Intern")

    def test_html_entities_are_read(self):
        self.assertEqual(role("Hi Ada,\nThank you for your application for the Software Engineer Intern &ndash; "
                              "Platform role."), "Software Engineer Intern – Platform")

    def test_a_mail_that_names_no_role(self):
        self.assertEqual(role("Hi Ada,\nThank you for your application to the internship program."), "")


if __name__ == "__main__":
    unittest.main()
