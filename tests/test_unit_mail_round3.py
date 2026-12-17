# -*- coding: utf-8 -*-
"""mail: round 3 of the 2026-10-31 re-check of every job message since Aug 18 (560 labelled messages).

1. Confirmations the rules dropped: a Workday confirmation that says "log into your candidate account", a
   receipt with a word between "your" and "application", a subject with two spaces, a status note while the
   review goes on, and a thank-you from an applicant-tracking service that names no job word.
2. Notices taken for events: a reminder that only links to the application, a new candidate login, a meet and
   greet, a coffee chat.
3. Rejections said another way ("pursuing candidates whose...", "does not provide the location you shared"),
   and a confirmation's "if we don't have the right role for you, we'll keep your information on file" that is
   not one.
4. Replies: the subject is the thread's, and the quoted history is the mail he answered.
5. Employer names: the end of a subject ("... at Initech"), a job title is not a company, the sender's own
   address breaks a tie, a mailbox name is not a company name.

Invented people, companies and domains throughout.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mail                         # noqa: E402


def head(subject, sender="careers@initech.example", name="", unsub=False):
    return {"uid": b"1", "subject": mail.clean_subject(subject), "reply": mail.is_reply(subject), "from_name": name,
            "from_addr": sender, "date": "2026-10-05", "sent": "2026-10-05T14:00:00+00:00",
            "msgid": "<m1@example.test>", "unsub": unsub}


def kind(subject, body, **kw):
    return mail.classify(head(subject, **kw), mail.tidy_text(body))[0]


def read(subject, body, **kw):
    item = mail.read_one("ada@example.test", head(subject, **kw), mail.tidy_text(body))
    return item["kind"] if item else None


def company(subject, body, sender="careers@initech.example", name=""):
    return mail.company_from(head(subject, sender=sender, name=name), mail.tidy_text(body),
                             mail.classify(head(subject, sender=sender, name=name), mail.tidy_text(body))[1])


class Confirmations(unittest.TestCase):

    def test_a_workday_confirmation_that_mentions_the_candidate_account_is_a_confirmation(self):
        body = ("Dear Ada,\nThank you for applying to the position of Data Intern - Summer 2027.\nYou can review "
                "the status of your application at any time by logging into your candidate account here: "
                "https://initech.wd1.myworkdayjobs.example/careers")
        self.assertEqual(kind("Thank you for your Application", body, sender="initech@myworkday.com"), "applied")

    def test_a_new_candidate_login_is_still_not_an_event(self):
        body = "Hi Ada,\nPlease verify your candidate account with the code below."
        self.assertIsNone(kind("Verify your candidate account", body, sender="initech@otp.workday.com"))

    def test_a_word_between_your_and_application_still_confirms_it(self):
        body = ("Hi Ada,\nThank you for applying to the Software Engineering Internship role. Our team will be "
                "in touch.")
        self.assertEqual(kind("Thank you – we’ve received your Initech application", body), "applied")
        body = "Dear Ada,\nWe received your job application for Data Intern - 1234. We will get back to you soon."
        self.assertEqual(kind("Your recent job application for Data Intern - 1234", body,
                              sender="donotreply@people.initech.example"), "applied")

    def test_two_spaces_in_the_subject_do_not_hide_it(self):
        body = ("We appreciate your interest in Initech and the Data Intern position. In the event that we wish "
                "to discuss your background further, we will contact you.\n[Click Here to Log Into Your "
                "Candidate Account](https://initech.wd5.myworkdayjobs.example/login)")
        self.assertEqual(kind("Thank  you for applying!", body, sender="initech@myworkday.com"), "applied")

    def test_a_note_that_the_review_goes_on_is_a_confirmation(self):
        body = ("Dear Ada,Thank you again for your interest in Initech! We’re still actively reviewing "
                "applications and wanted to let you know your candidacy is still very much under consideration.")
        self.assertEqual(kind("Application Update 1234 Data Science Intern", body,
                              sender="initech@trm.brassring.com"), "applied")

    def test_a_tracking_service_needs_no_job_word_but_a_bank_still_does(self):
        body = ("Dear Ada,\nThank you so much for applying! Your application will be taken into careful "
                "consideration and you will hear back from us after we review your application.")
        self.assertEqual(kind("Thank You For Applying!", body, sender="initech@myworkday.com"), "applied")
        card = "Thank you so much for applying! We will review your application and mail your card."
        self.assertIsNone(kind("Thank you for applying!", card, sender="cards@globexbank.example"))

    def test_a_thank_you_that_names_the_position_is_a_confirmation_even_with_an_unsubscribe_link(self):
        body = ("Dear Ada,\nThank you for your interest in the Software Engineer Intern position at Initech! We "
                "truly appreciate the time and effort you put into your application.")
        self.assertEqual(kind("Thank you for your interest in Initech!", body,
                              sender="initech+autoreply@talent.icims.com", unsub=True), "applied")
        news = "Thanks for your interest in Initech! Join our talent community to hear about new jobs."
        self.assertIsNone(kind("Join Our Talent Community Today!", news, sender="news@initech.example",
                               unsub=True))

    def test_links_do_not_push_the_words_out_of_reach(self):
        links = "".join("[https://link.initech.example/ls/click?upn=%s]\n" % ("u001.x" * 60) for _ in range(4))
        body = ("Initech\n" + links + "Hi Ada,\nThank you for your interest in Initech. Unfortunately, we have "
                "decided to move forward with other candidates for the Data Intern role.")
        self.assertEqual(kind("Ada Thank you for your interest in Initech", body), "rejection")


class Rejections(unittest.TestCase):

    def test_pursuing_candidates_whose_experience_more_closely_matches_is_a_rejection(self):
        body = ("Hi Ada,\nThank you for taking the time to complete our online assessments for the Software "
                "Engineering Internship role. While we were impressed by your qualifications and experience, at "
                "this time, we are pursuing candidates whose abilities and experience more closely match the "
                "particular needs of this position.")
        self.assertEqual(kind("Initech - Decision on Application", body), "rejection")

    def test_a_location_the_position_does_not_offer_is_a_rejection(self):
        body = ("Hello Ada, Career journeys are about timing and opportunity. At this time this position for "
                "RQ1234 Initech Summer Internship does not provide the location you shared you were looking for. "
                "We have other exciting opportunities currently available.")
        self.assertEqual(kind("Update Regarding Initech RQ1234", body, sender="initech@myworkday.com"),
                         "rejection")

    def test_what_a_confirmation_says_may_happen_is_not_a_rejection(self):
        body = ("Hi Ada, You have officially applied for the Summer 2027 Intern - Data opening at Globex. We’ll "
                "review your application and reach out if you’re a potential match. If we don’t have the "
                "right role for you, don’t worry — we’ll keep your information on file for future "
                "opportunities.")
        self.assertEqual(kind("Great News! We’ve Received Your Application for the Summer 2027 Intern",
                              body, sender="globex@myworkday.com"), "applied")


    def test_goodbyes_alone_do_not_make_a_confirmation_a_rejection(self):
        body = ("Dear Ada Lovelace,\nThank you for your interest in joining us!. We received your application for "
                "the Software Engineering Intern - Summer 2027 ( R12345 ) position, and our hiring team is reviewing "
                "your information. If your skills and experience are a match, you\u2019ll be contacted by our team.\n"
                "To update your information or be automatically notified of future opportunities, please visit the "
                "Initech careers site.\nWe wish you the best of luck in your job search.")
        self.assertEqual(kind("Thank you in your interest in Software Engineering Intern - Summer 2027", body,
                              sender="initech@myworkday.com", unsub=True), "applied")
        body = ("Dear Ada,\nThank you for your interest in Initech. Unfortunately, we have decided to go in a "
                "different direction for this role. We wish you the best in your job search.")
        self.assertEqual(kind("Your Initech application", body), "rejection")


class Notices(unittest.TestCase):

    def test_a_rental_application_is_not_a_job(self):
        body = ("Hello Ada,\nWe regret to inform you that your rental application to 12 Elm Court has not been "
                "approved.")
        self.assertIsNone(kind("Your Rental Application to 12 Elm Court (ReferenceID: 123)", body,
                               sender="noreply@rentals.example"))

    def test_a_reminder_that_links_to_the_application_is_not_a_confirmation(self):
        body = ("Hi Ada, Thank you for your interest in Data Intern (ID: 1234). If you have completed the "
                "application: Great! You can now check the application status here.")
        self.assertIsNone(kind("Keep track of your application", body, sender="noreply@mail.initech.example"))

    def test_a_new_account_is_not_an_application(self):
        body = ("Dear Ada,\nThank you for your interest in Initech.\nPlease see details below:\nCareer Site: "
                "https://career.initech.example\nUsername: ada@example.test")
        self.assertIsNone(kind("Welcome / Thanks for Creating Account", body))

    def test_a_meet_and_greet_or_a_coffee_chat_is_an_event_not_an_interview(self):
        body = ("Hi Ada,\nThank you for applying to Initech! We'd love for you to join us at our Lobby Day "
                "tomorrow. Grab some swag and meet with our recruiting team.")
        self.assertIsNone(kind("Meet and Greet with the Initech Team! | Tuesday, Oct. 27", body))
        body = ("Dear Ada,\nThank you for your interest in Initech and for submitting your application! We're "
                "excited to invite you to sign up for an in-person coffee chat with a member of our team!")
        self.assertIsNone(kind("Initech Labs: Coffee Chat Invitation", body, unsub=True))


class Replies(unittest.TestCase):

    def test_the_subject_is_the_thread_s_not_what_the_reply_says(self):
        self.assertTrue(mail.is_reply("RE:  Re: Initech Interview Confirmation"))
        self.assertFalse(mail.is_reply("Regarding your Initech application"))
        self.assertIsNone(kind("Re:  Re: Re: Initech Interview Confirmation",
                               "Hi Ada,\nMy pleasure! I will send your note to the team.\nBest,\nJordan"))

    def test_a_reply_that_offers_times_for_the_interview_is_an_interview(self):
        body = ("Hi Ada,\nThank you for your response! Let me know if any of these times will work.\nEastern "
                "Time:\nWednesday, October 14th\n9:00 - 9:45 AM\n9:45 - 10:30 AM")
        self.assertEqual(kind("Re: Re: Interview Availability - Initech Summer 2027", body), "interview")

    def test_a_reply_acknowledging_a_finished_assessment_is_done(self):
        body = ("Hi Ada,\nThank you for providing your completed assessment. This email confirms that we have "
                "received it.\nBest regards,\nJordan")
        self.assertEqual(kind("RE:  Re: Initech – Technical Assessment", body), "oa_done")

    def test_a_short_reply_with_no_event_gets_no_second_reading(self):
        hd = head("Re:  Re: Initech Interview Confirmation")
        self.assertEqual(mail.ambiguity(hd, "Great, thank you!\\nJordan Lee\\nRecruiting Coordinator", None), [])

    def test_the_quoted_invitation_is_not_read_again(self):
        body = ("Thanks, Ada!\n\nOn Mon, Oct 12, 2026 at 9:00 AM Jordan Lee <jordan.lee@initech.example> "
                "wrote:\n> Please schedule your interview here: https://calendly.com/initech/30min")
        self.assertIsNone(read("Re: Your Initech application", body))
        outlook = ("Received, thank you.\n________________________________\nFrom: Ada <ada@example.test>\nSent: "
                   "Monday, October 12, 2026 9:00 AM\nSubject: Initech\nPlease schedule your interview.")
        self.assertEqual(mail.strip_quoted(outlook), "Received, thank you.")


class Search(unittest.TestCase):

    def test_mail_from_a_tracking_service_is_searched_by_sender(self):
        class FakeIMAP:
            calls = []

            def uid(self, *args):
                self.calls.append(args)
                return "OK", [b"7"]
        M = FakeIMAP()
        mail.imap_search(M, 30)
        q = M.calls[0][2]
        self.assertIn("from:myworkday.com", q)
        self.assertIn("interview", q)


class Employers(unittest.TestCase):

    def test_the_end_of_the_subject_names_the_employer_after_the_role(self):
        self.assertEqual(company("We've got it! Your application for Performance Engineer Intern - Summer 2027 "
                                 "at Initech", "Hi Ada,\nThanks for applying.", sender="no-reply@us.greenhouse-mail.io"),
                         "Initech")
        self.assertEqual(company("Full-Stack Engineering Application Follow Up @ Initech", "Hi Ada,",
                                 sender="no-reply@hire.lever.co"), "Initech")

    def test_the_start_of_a_job_title_is_not_a_company(self):
        self.assertEqual(company("Thank you for applying to the Tools Programmer Intern role",
                                 "Hi Ada, thank you for applying."), "Initech")
        self.assertEqual(company("Your recent job application for Data Agent Development Co-op - 1234",
                                 "Dear Ada,\nWe received your job application for Data-Agent Development Co-op - "
                                 "1234.", sender="donotreply@people.initech.example"), "Initech")

    def test_a_mailbox_name_is_not_a_company_name(self):
        self.assertEqual(company("Thank you for applying to Initech", "Hi Ada,", sender="hrss@myworkday.com",
                                 name="HRSS Do_Not_Reply_Automated"), "Initech")
        self.assertEqual(company("Thank you for your Application", "Dear Ada,\nThank you for your interest in "
                                 "Initech.", sender="meridian@myworkday.com", name="initechwd"), "Initech")

    def test_the_sender_s_own_address_breaks_a_tie(self):
        body = ("Hi Ada,\nThank you for your interest in the Tech & Data Program Summer 2027 – Data Engineer "
                "Intern position here at The Initech.")
        self.assertEqual(company("Thank You for Your Application!", body, sender="myworkday@theinitech.example"),
                         "Initech")

    def test_a_team_signature_that_starts_with_a_generic_word_is_not_the_employer(self):
        body = "Hello Ada,\nThank you for applying.\nThank you for exploring your career.\nGlobal Enterprise Recruiting"
        self.assertEqual(company("Thank you for applying!", body, sender="initech@myworkday.com"), "Initech")

    def test_a_season_a_time_or_new_is_never_a_company(self):
        for word in ("Spring", "New", "3PM ET", "11:30 am"):
            self.assertFalse(mail.plausible_company(word), word)
        self.assertTrue(mail.plausible_company("Spring Initech"))

    def test_a_skills_assessment_platform_names_the_employer_in_the_body(self):
        body = ("Dear Ada,\nWe noticed you haven't yet completed part 2 of your Initech application - a skills "
                "assessment hosted by SHL. Please complete the assessment as soon as possible.")
        subject = "Reminder: Complete your Initech skills assessment"
        self.assertEqual(kind(subject, body, sender="talentcentral@shl.com"), "oa")
        self.assertEqual(company(subject, body, sender="talentcentral@shl.com"), "Initech")

    def test_a_video_interview_platform_names_the_employer_in_its_links(self):
        body = ("Ada,\nThis is a reminder that you have not yet submitted your on-demand responses for the Data "
                "Intern opportunity.\nIf you need technical assistance, please visit the [HireVue Help Center]"
                "(https://initech.hirevue-app.com/router/help).")
        self.assertEqual(company("Initech Data Intern opportunity", body,
                                 sender="noreply@mail.modernhire.com"), "Initech")

    def test_a_recruiter_over_a_shared_or_a_service_mailbox_is_not_the_employer(self):
        self.assertEqual(company("Initech Application Next Steps", "Hi Ada,\\nPlease complete the next step.",
                                 sender="initech+email+abc12-3f@talent.icims.com", name="Jordan Lee"), "Initech")
        self.assertEqual(company("Initech Interactive Assessment Request", "Ada,\\nPlease record your answers.",
                                 sender="noreply@mail.modernhire.com", name="Jordan Lee"), "Initech")
        self.assertEqual(company("Jordan Lee | Thank you for applying", "Hi Ada,\\nThanks for applying.",
                                 sender="careers@jordanlee.example", name="Jordan Lee"), "Jordan Lee")

    def test_a_mailbox_name_with_a_label_or_a_domain_is_not_a_company_name(self):
        self.assertEqual(company("Thank you for your Application", "Dear Ada,\\nThank you for your interest in "
                                 "Initech.", sender="meridian@myworkday.com", name="initechwd Notifications"), "Initech")
        self.assertEqual(company("Your invite expires in 5 days", "Hello,\\nThis is a friendly reminder that you "
                                 "were invited to take this challenge.", sender="support@hackerrankforwork.com",
                                 name="recruitment initechcapital.com"), "Initechcapital")
        self.assertFalse(mail.plausible_company("recruitment initechcapital.com"))

    def test_a_panel_is_not_a_company(self):
        self.assertEqual(company("Panel Interview Invitation - Data Summer 2027 Internship",
                                 "Hi Ada,\nWe would like to invite you to a panel interview.",
                                 sender="jordan.lee@initech.example", name="Lee, Jordan"), "Initech")


if __name__ == "__main__":
    unittest.main()
