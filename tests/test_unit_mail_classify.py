# -*- coding: utf-8 -*-
"""mail.classify: which event one job message is, by the order of rules the 2026-10-19 corpus settled.

Each case is a shape that a real message took and the scan got wrong before (rewritten with invented people,
companies and domains): an application confirmation that describes the assessment that may follow, a
one-way video "interview", an interview invitation that opens by thanking him for the assessment, a link
that ran out, a reminder to finish an application he never sent. The last class pins mail.ambiguity, which
decides the few messages a second reading by the model is asked about.
"""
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


def kind(subject, body, **more):
    return mail.classify(head(subject, **more), body)[0]


class WhichEvent(unittest.TestCase):

    def test_a_confirmation_that_describes_what_may_follow_is_a_confirmation(self):
        body = ("Hi Ada,\nThank you for applying to the Software Engineer Intern position at Initech. Our team "
                "will review your application. If your background is a match, you will receive an invitation "
                "to complete an online assessment.\nBest,\nInitech Recruiting")
        self.assertEqual(kind("Thank you for applying to Initech", body), "applied")

    def test_an_invitation_asked_now_is_an_assessment(self):
        body = ("Hi Ada,\nWe'd like to invite you to complete an online assessment for the Software Engineer "
                "Intern role. Please complete it within 5 days of receiving this email.\n")
        self.assertEqual(kind("Next steps for your Initech application", body), "oa")

    def test_an_interview_with_nobody_on_the_other_end_is_an_assessment(self):
        body = ("Hi Ada,\nAs the next step, please record your answers to a one-way video interview for the "
                "Data Analyst Intern position. The link is below.\n")
        self.assertEqual(kind("Initech: your one-way video interview", body), "oa")

    def test_an_interview_invitation_that_thanks_him_for_the_assessment_is_an_interview(self):
        body = ("Hi Ada,\nThank you for completing the assessment. We would like to invite you to interview "
                "with the team. Please share your availability for next week.\n")
        self.assertEqual(kind("Initech - next steps", body), "interview")

    def test_a_finished_assessment(self):
        body = ("Hi Ada,\nThank you for completing the coding assessment for the Software Engineer Intern "
                "position. Our team will review your results.\n")
        self.assertEqual(kind("Assessment completed", body), "oa_done")

    def test_a_link_that_ran_out_closes_an_assessment_and_is_not_a_new_one(self):
        body = "Hi Ada,\nThe assessment invitation for the Software Engineer Intern role has expired.\n"
        self.assertEqual(kind("Your assessment invitation has expired", body), "oa_expired")

    def test_a_reminder_to_finish_an_application_he_never_sent_is_no_event(self):
        body = ("Hi Ada,\nYour application for the Software Engineer Intern position has not been submitted "
                "yet. Finish your application to be considered.\n")
        self.assertIsNone(kind("Your application is still incomplete", body))

    def test_a_rejection_beats_the_assessment_it_mentions(self):
        body = ("Hi Ada,\nThank you for taking the time to complete our assessment. After careful "
                "consideration, we have decided not to move forward with your application for the Software "
                "Engineer Intern role.\n")
        self.assertEqual(kind("Update on your Initech application", body), "rejection")

    def test_a_rejection_phrase_inside_a_condition_is_not_a_rejection(self):
        body = ("Hi Ada,\nThank you for applying to the Software Engineer Intern role. If you are not selected, "
                "we will keep your resume on file.\n")
        self.assertEqual(kind("Thank you for applying to Initech", body), "applied")

    def test_on_site_in_a_role_title_is_not_an_onsite_interview(self):
        body = ("Hi Ada,\nThank you for applying to the Software Co-Op - On-site position at Initech. We have "
                "received your application.\n")
        self.assertEqual(kind("Application received: Software Co-Op - On-site", body), "applied")

    def test_a_survey_in_the_footer_does_not_make_a_confirmation_a_survey(self):
        body = ("Hi Ada,\nThank you for applying to the Software Engineer Intern position. We have received your "
                "application and will be in touch.\n" + "More about our teams. " * 40 +
                "\nTell us about your candidate experience in this survey.\n")
        self.assertEqual(kind("Thank you for applying to Initech", body), "applied")

    def test_the_assessment_platforms_own_mail(self):
        invite = "Hi Ada,\nInitech has invited you to take the Software Engineer Intern assessment.\n"
        done = "Hi Ada,\nThank you for completing the assessment. Your submission has been sent to Initech.\n"
        self.assertEqual(mail.classify(head("Initech invites you to take an assessment",
                                            sender="support@hackerrankforwork.com", name="HackerRank"), invite),
                         ("oa", "HackerRank"))
        self.assertEqual(mail.classify(head("Thanks for taking the Initech coding assessment",
                                            sender="support@hackerrankforwork.com", name="HackerRank"), done),
                         ("oa_done", "HackerRank"))

    def test_an_action_required_from_a_company_he_buys_from_is_not_his_to_do(self):
        body = "Hi Ada,\nYour payment failed. Update your payment method to keep listening.\n"
        self.assertIsNone(kind("Action required: update your payment method", body,
                               sender="no-reply@spotify.com", name="Spotify"))
        self.assertEqual(kind("Action required: sign your lease renewal", "Hi Ada,\nPlease sign by Friday.\n",
                              sender="office@apartments.example", name="Leasing Office"), "important")


class WhenToAskTheModel(unittest.TestCase):

    def why(self, subject, body, **more):
        hd = head(subject, **more)
        kind_, platform = mail.classify(hd, body)
        item = mail.make_item("ada@example.test", hd, body, kind_, platform, auth=None) if kind_ else None
        return mail.ambiguity(hd, body, item)

    def test_a_plain_rejection_from_a_named_company_is_not_asked_about(self):
        body = ("Hi Ada,\nAfter careful consideration, we have decided not to move forward with your application "
                "for the Software Engineer Intern role.\n")
        self.assertEqual(self.why("Update on your Initech application", body), [])

    def test_job_mail_the_rules_read_as_nothing(self):
        body = ("Hi Ada,\nCould you tell me which office you prefer for the Software Engineer Intern role?\n"
                "Thanks,\nSam")
        self.assertEqual(self.why("Quick question about your candidacy", body), ["no event"])
        # The same words in a newsletter (it has an unsubscribe link) are not worth a call.
        body = "Hi Ada,\nRead how our interns spent the summer building tools for the internship program.\n"
        self.assertEqual(self.why("Inside Initech engineering", body, unsub=True), [])

    def test_two_events_in_one_mail(self):
        body = ("Hi Ada,\nUnfortunately we will not be moving forward with the Data Analyst Intern role. We would "
                "like to invite you to interview for the Business Analyst Intern role instead.\n")
        self.assertIn("conflict", self.why("Your Initech applications", body))

    def test_an_assessment_with_no_deadline_and_no_employer_named(self):
        body = "Hi Ada,\nHere is the link to your coding test. Please complete it at your convenience.\n"
        why = self.why("Your test link", body, sender="noreply@hackerrankforwork.com", name="HackerRank")
        self.assertIn("no deadline", why)
        self.assertIn("weak company", why)


if __name__ == "__main__":
    unittest.main()
