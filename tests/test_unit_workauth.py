# -*- coding: utf-8 -*-
"""workauth.py: what does a sentence say about work authorization for someone on F-1 who works on CPT?

The sentences here are the ones postings and ATS mail really use, most of them word for word from
postings read through the Jobs tab, with the company's name taken out where it was not the point. They
are the specification: a pattern in workauth.py changes only together with the sentence that justifies
it. A wrong "red" here hides a posting or a whole company from the Jobs tab, so the sentences that must NOT
count get as much room as the ones that must.

The kinds follow the four stances the owner set on 2026-10-19: "sponsorship" (yellow: will not sponsor, CPT
still possible), "f1" (red: F-1, J-1, CPT or OPT students excluded by name), "citizenship" and "clearance"
(red), "sponsors" (green), and the gray "hedged" / "authorized" evidence.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import workauth                     # noqa: E402


def kind(found):
    return found["kind"] if found else None


class PostingText(unittest.TestCase):
    """restriction(): the strict reading, for posting text."""

    def check(self, cases):
        for text, want in cases:
            with self.subTest(text=text[:70]):
                self.assertEqual(kind(workauth.restriction(text)), want)

    def test_a_posting_that_will_not_sponsor(self):
        self.check([(s, "sponsorship") for s in (
            "However, please note that Acme Group is not able to provide visa sponsorship for this position.",
            "Visa sponsorship is not available for this position.",
            "This position is not eligible for visa sponsorship.",
            "We do not sponsor visas for this position or internship conversions.",
            "Sponsorship will not be considered for this position unless specified in the posting",
            "We are unable to sponsor or take over sponsorship of an employment Visa at this time.",
            "Acme will not offer sponsorship or take over sponsorship of an employment VISA for this position",
            "Authorized to work in the United States on a full-time basis without employer sponsorship",
            "Must be legally authorized to work in the United States without the need for employer "
            "sponsorship, now or at any time in the future.",
            "At this time, we're not considering applicants that need any type of immigration sponsorship "
            "(additional work authorization or permanent work authorization) now or in the future to work "
            "in the United States.",
            "U.S. citizenship or current authorization to work in the U.S. required and no current or "
            "future work authorization sponsorship available.",
            "**This position is not open to visa sponsorship**",
            "This role is not eligible for sponsorship.",
            "We are unable to sponsor candidates for this internship.",
            "The Company will not sponsor applicants for work visas.",
            "We do not offer sponsorship for internships.",
            "This internship does not provide immigration sponsorship.",
            "Must be eligible to work in the United States without sponsorship.",
            "Applicants requiring sponsorship will not be considered.",
        )])

    def test_the_terse_ways_a_posting_says_it(self):
        self.check([(s, "sponsorship") for s in (
            "No sponsorship available.",
            "Sponsorship not available.",
            "Sponsorship unavailable",
            "No sponsorship.",
            "No visa sponsorship.",
            "Not eligible for sponsorship.",
        )])

    def test_a_structured_field_that_says_no(self):
        self.check([("Visa Sponsorship Available: No", "sponsorship"),
                    ("Sponsorship Available: No", "sponsorship"),
                    ("Visa Sponsorship: No", "sponsorship"),
                    ("Visa sponsorship: Not available", "sponsorship"),
                    ("Visa Sponsorship Available: Yes", None),
                    ("Visa Sponsorship: Yes", None),
                    ("Sponsorship: No experience selling packages is needed", None)])

    def test_cpt_and_opt_refused_by_name_is_red(self):
        # Owner decision 2026-10-19: a posting that excludes F-1, J-1, CPT or OPT students by name is red.
        self.check([(s, "f1") for s in (
            "The company will not support the STEM OPT I-983 Training Plan endorsement for this position.",
            "Candidates on CPT or OPT are not eligible for this position.",
            "Candidates must have work authorization that does not now or in the future require "
            "sponsorship of a visa for employment authorization in the United States (e.g., H1B, OPT, "
            "STEM OPT).",
            "Individuals with temporary visas such as E, F-1 (including those with OPT or CPT), H-1, H-2, "
            "L-1, B, J or TN, or who need sponsorship for work authorization now or in the future, are "
            "not eligible for hire.",
            # Fictionalized from a real posting (an insurer's): the refusal, then who it covers.
            "Northwind is not considering applicants for this role that require any type of immigration "
            "sponsorship either now or in the future. This includes, but is not limited to, F1-OPT, "
            "F1-CPT, H-1B, TN, L-1, J-1, etc.",
            # Fictionalized from a real posting (a pharma research program).
            "Students currently on CPT, OPT, or STEM OPT \u2026 do not meet the requirements for this "
            "program.",
        )])

    def test_unrestricted_or_permanent_authorization_is_one_cpt_cannot_meet(self):
        self.check([
            ("Candidates must have unrestricted authorization to work in the United States.", "sponsorship"),
            ("Permanent U.S. work authorization is required.", "sponsorship"),
            # CPT is authorization for one employer, so "any employer" is one CPT cannot meet either.
            ("Applicants must be authorized to work for any employer in the U.S.", "sponsorship"),
            ("We sponsor permanent work authorization for exceptional hires.", None),
        ])

    def test_being_authorized_to_work_is_not_a_restriction(self):
        # CPT and OPT are authorization to work, so these rule nobody out.
        self.check([(s, None) for s in (
            "All applicants must be authorized to work in the United States.",
            "Candidates must be legally authorized to work in the United States",
            "We welcome all qualified candidates who are currently eligible to work full-time in the "
            "United States to apply.",
            "Must have authorization to work in the United States as defined by the Immigration Reform "
            "Act of 1986.",
            "Employment is contingent upon successful completion of a background check and proof of "
            "eligibility to work in the U.S.",
        )])

    def test_a_posting_that_wants_a_citizen_a_resident_or_a_us_person(self):
        self.check([(s, "citizenship") for s in (
            "Candidate must be a US citizen, reside in the U.S., be authorized to work in the U.S., and "
            "all work must be performed in the U.S. per contract requirements",
            "Requirement: U.S. Citizen or Permanent Residency",
            "Must be a U.S. citizen or national, U.S. permanent resident (current Green Card holder), or "
            "lawfully admitted into the U.S. as a refugee or granted asylum.",
            "All applicants must be U.S. persons within the meaning of ITAR.",
            "This position requires use of information which is subject to the International Traffic in "
            "Arms Regulations (ITAR).",
            "This position must meet export control compliance requirements; a U.S. Person as defined by "
            "22 C.F.R. 120.62 is required.",
        )])

    def test_citizenship_as_one_way_in_is_not_a_restriction(self):
        self.check([(s, None) for s in (
            "U.S. citizenship or current authorization to work in the U.S. required.",
            "To conform to U.S. Government export regulations, applicant must be a (i) U.S. citizen or "
            "national, (ii) U.S. lawful, permanent resident (aka green card holder), (iii) Refugee under "
            "8 U.S.C. 1157, or (iv) Asylee under 8 U.S.C. 1158, or be eligible to obtain the required "
            "authorizations from the U.S. Department of State.",
            "Must be a US Citizen, permanent resident or be an MS student with work authorization (F1 "
            "Visa on CPT accepted only for masters-level students).",
            "U.S. citizenship is not required for this role.",
            "Certain roles may require U.S. citizenship.",
            "ITAR Requirements:",
        )])

    def test_export_control_notices_and_new_hire_paperwork_are_not_restrictions(self):
        self.check([(s, None) for s in (
            "This position requires access to information that is subject to U.S. export controls.",
            "Non-U.S. persons may require an export license before starting, which the company will "
            "apply for.",
            "On your first day you must provide proof of identity and eligibility to work, such as a "
            "U.S. passport or permanent resident card.",
        )])

    def test_a_clearance(self):
        self.check([
            ("Ability to obtain and maintain a U.S. Security Clearance", "clearance"),
            ("No security clearance is required.", None),
            ("Some projects may require a security clearance.", None),
            ("Position may require additional screening requirements due to the information accessed "
             "while performing the job", None),
        ])

    def test_equal_opportunity_boilerplate_never_counts(self):
        self.check([(s, None) for s in (
            "We do not discriminate on the basis of race, ethnicity, citizenship, national origin, color, "
            "religion or religious creed, age, sex (including pregnancy), gender identity",
            "All qualified applicants will receive consideration for employment without regard to age, "
            "race, color, religion, national origin, ancestry, citizenship status, mental or physical "
            "disability",
            "Acme is an equal opportunity employer and an E-Verify participant.",
        )])

    def test_a_question_on_the_application_form_is_not_the_companys_answer(self):
        self.check([(s, None) for s in (
            "Will you now or in the future require sponsorship for employment visa status (e.g., H-1B "
            "visa status)?",
            "Do you require visa sponsorship now or in the future",
            "Are you legally authorized to work in the United States? Yes Will you now or in the future "
            "require sponsorship? Yes",
        )])

    def test_his_own_answers_mailed_back_to_him_are_not_the_companys_rule(self):
        # The copy of the application form one ATS sends: answer first, then the question.
        copy = ('Answers\n\n["Yes"] Are you legally authorized to work in the United States?\n\n'
                '["No"] Will you now, or in the future, require sponsorship for employment visa status?\n\n'
                'Were you referred to this job by an employee? If so, who?\nNo, I was not referred.')
        self.check([(copy, None),
                    ("Q: Will you require visa sponsorship? A: No, I will not require sponsorship.", None),
                    ("Sponsorship required: No", None)])

    def test_a_posting_that_welcomes_cpt_is_not_closed_by_its_own_h1b_sentence(self):
        self.check([(s, None) for s in (
            "H-1B sponsorship is not available; CPT and OPT are accepted.",
            "We do not sponsor work visas for interns; however, students on F-1 are welcome and may work "
            "on CPT.",
            "This position is open to candidates with CPT/OPT.",
            "Attached, you will find a guide designed specifically for F-1 visa holders requiring "
            "Curricular Practical Training (CPT) to participate in an internship at Acme.",
            "We sponsor visas for this role, including H-1B transfers.",
            "This is not a remote role and visa sponsorship is available.",
        )])

    def test_the_other_kind_of_sponsorship(self):
        self.check([(s, None) for s in (
            "No prior experience in sponsorship analytics is required.",
            "The intern will not own sponsorship sales but will support the partnerships team.",
            "This assessment is not sponsored or endorsed by HackerRank.",
            "You may opt out at any time; we do not share your data with sponsors.",
            "You will manage sponsorship deals with our brand partners.",
            "The team does not manage sponsorships for events.",
            "No sponsorship experience needed.",
            "We do not sponsor events outside our region.",
            "Tuition sponsorship is not available for part-time employees.",
            "Relocation sponsorship is not offered for internships.",
        )])

    def test_a_company_called_visa_is_not_a_visa(self):
        self.check([("Thank you for your interest in joining Visa! We are not able to offer feedback at "
                     "this stage.", None)])

    def test_a_verifiers_own_remark_is_not_the_posting(self):
        # The verifier quotes the posting and then comments on it; only the posting's words count.
        self.check([(s, None) for s in (
            "'All applicants must be authorized to work in the United States.' No mention of CPT/OPT or "
            "visa sponsorship; F-1 students need explicit authorization language.",
            "Must be legally authorized to work in the US on a full-time basis during the duration of "
            "the internship. F-1 students require CPT/OPT authorization; this posting does not "
            "explicitly state it accepts visa sponsorship or CPT.",
            "Will you now or in the future require company sponsorship for a visa or work authorization "
            "to work in the country where this role is based? [required field]. Acme does not explicitly "
            "state F-1 CPT/OPT acceptance in the posting",
            "No explicit citizenship or permanent residency requirement stated.",
        )])
        self.check([("\"Visa sponsorship is not available for this position.\" Candidate on F-1 visa "
                     "requires CPT/OPT sponsorship.", "sponsorship")])


class WhatIsQuoted(unittest.TestCase):

    def test_the_sentence_is_returned_as_written(self):
        found = workauth.restriction("Great team. Work in our U.S. office. We do not sponsor visas. Apply!")
        self.assertEqual(found, {"kind": "sponsorship", "text": "We do not sponsor visas."})

    def test_markup_and_entities_are_read_through_and_a_heading_stays_out_of_the_quote(self):
        # Some ATS mail pastes the posting, tags and all, under the thank-you.
        page = ('<p style="margin: 0px;"><strong>Work Authorization/Sponsorship </strong></p>'
                '<p style="margin: 0px;"><span style="font-size: 12pt;">At this time, we&rsquo;re not '
                'considering applicants that need any type of immigration sponsorship (additional work '
                'authorization or permanent work authorization) now or in the future to work in the United '
                'States. This includes, but IS NOT LIMITED TO: F1-OPT, F1-CPT, H-1B, TN, L-1, J-1, etc.'
                '</span></p>')
        found = workauth.restriction(page)
        # The refusal and the sentence naming F1-OPT and F1-CPT among those refused, quoted together.
        self.assertEqual(found["kind"], "f1")
        self.assertTrue(found["text"].startswith("At this time, we're not considering applicants"))
        self.assertIn("F1-CPT", found["text"])
        self.assertNotIn("<", found["text"])

    def test_the_quotation_marks_a_verifier_wrapped_it_in_come_off(self):
        found = workauth.restriction("'Visa sponsorship is not available for this position.' F-1 visa "
                                     "holders need CPT.")
        self.assertEqual(found["text"], "Visa sponsorship is not available for this position.")
        found = workauth.restriction('"Acme is not able to provide visa sponsorship for this position"')
        self.assertEqual(found["text"], "Acme is not able to provide visa sponsorship for this position")

    def test_a_long_sentence_is_cut(self):
        text = "We do not sponsor visas and " + "we really mean it " * 40 + "."
        self.assertLessEqual(len(workauth.restriction(text)["text"]), workauth.MAX_QUOTE)

    def test_nothing_in_nothing_out(self):
        for empty in ("", None, "   \n "):
            self.assertIsNone(workauth.restriction(empty))
            self.assertIsNone(workauth.reason(empty))


class RejectionMail(unittest.TestCase):
    """reason(): in a rejection, a sentence about work authorization is the reason being given."""

    def test_a_rejection_that_says_so(self):
        for text, want in [
            ("Based on your responses to the application questions regarding work authorization, we are "
             "unable to move forward with your candidacy.", "sponsorship"),
            ("Because you indicated that you will require sponsorship, we are unable to consider your "
             "application for this role.", "sponsorship"),
            ("At this time we are not able to move forward due to your visa status.", "sponsorship"),
            ("Unfortunately we are unable to hire students on CPT or OPT for this program.", "f1"),
            ("Unfortunately, this position requires U.S. citizenship due to federal contract requirements, "
             "so we cannot proceed.", "citizenship"),
            ("The role requires an active security clearance, which we understand you do not hold.",
             "clearance"),
        ]:
            with self.subTest(text=text[:60]):
                self.assertEqual(kind(workauth.reason(text)), want)

    def test_the_rejections_that_really_arrive_say_nothing_of_the_kind(self):
        # The three shapes nearly every rejection takes. None of them names a reason.
        other_candidates = (
            "Dear Ada Lovelace,\nThank you for your interest in the Internship in Technology - Software "
            "Engineer position. After careful consideration, we have decided to move forward with other "
            "candidates for the position at this time. Although we will not be moving forward, we will "
            "keep your resume on file and contact you should your experience align with a future "
            "opportunity.")
        no_feedback = (
            "We have carefully reviewed your submission for the Software Engineer Intern, 2027 Summer "
            "U.S. role and, unfortunately, have made the difficult decision not to move forward with your "
            "application at this time.\nWe understand this news may be disappointing, and we regret that "
            "we cannot provide more specific feedback at this stage.")
        qualifications = (
            "Upon review of your application, we've noticed you didn't meet at least one of the "
            "qualifications listed for the Software Engineer Internship position. Unfortunately, we're "
            "unable to move you forward in the process without those qualifications.\n"
            "Acme is an Affirmative Action and Equal Opportunity Employer. All qualified applicants will "
            "receive consideration for employment without regard to race, color, religion, sex, sexual "
            "orientation, gender identity, national origin, disability, or veteran status.\n"
            "Terms of Use |  Disclosures |  Privacy |  Security |  Report Fraud")
        for text in (other_candidates, no_feedback, qualifications):
            with self.subTest(text=text[:50]):
                self.assertIsNone(workauth.reason(text))

    def test_a_rejection_from_visa_the_company_is_not_about_a_visa(self):
        self.assertIsNone(workauth.reason("Thank you for your interest in Visa. Unfortunately, we will "
                                          "not be moving forward with your application at this time."))

    def test_a_recruiter_writing_in_the_first_person_is_still_giving_a_reason(self):
        # "I" is the applicant in a copy of his own form, and the recruiter in a rejection.
        found = workauth.reason("Unfortunately I am unable to move you forward because we cannot sponsor "
                                "work visas for interns.")
        self.assertEqual(kind(found), "sponsorship")

    def test_an_invitation_to_apply_again_is_not_a_reason(self):
        self.assertIsNone(workauth.reason("We encourage you to apply for other roles you are eligible "
                                          "for in the future."))


class Stances(unittest.TestCase):
    """stance(): the one color a posting gets (owner decision, 2026-10-19). Company names are invented."""

    def stance(self, text):
        return workauth.stance(text)["stance"]

    def test_the_owners_cases(self):
        for text, want in [
            # an insurer's posting, refusal plus the list naming F-1 students: red
            ("Northwind is not considering applicants for this role that require any type of immigration "
             "sponsorship either now or in the future. This includes, but is not limited to, F1-OPT, F1-CPT, "
             "H-1B, TN, L-1, J-1, etc.", "red"),
            # a research program that excludes CPT and OPT students by name: red
            ("Students currently on CPT, OPT, or STEM OPT \u2026 do not meet the requirements for this program.",
             "red"),
            # a newsroom's posting: authorized without sponsorship, CPT still possible: yellow
            ("Work authorization in the U.S. without sponsorship, now or in the future", "yellow"),
            # a software vendor's posting: no H-1B: yellow
            ("Contoso does not sponsor applicants for employment visa status (e.g. H-1B visa status).", "yellow"),
            ("Visa sponsorship is available for this role.", "green"),
            ("CPT/OPT candidates welcome.", "green"),
            ("U.S. citizenship required.", "red"),
            ("We build tools for farmers. Interns join a team of six in Des Moines.", "gray"),
        ]:
            with self.subTest(text=text[:60]):
                self.assertEqual(self.stance(text), want)

    def test_a_bare_authorization_line_is_gray_and_kept_as_evidence(self):
        got = workauth.stance("All applicants must be authorized to work in the United States.")
        self.assertEqual((got["stance"], got["kind"]), ("gray", "authorized"))
        self.assertEqual(got["evidence"][0]["text"], "All applicants must be authorized to work in the United States.")

    def test_hedged_wording_is_gray(self):
        for text in ("Visa sponsorship may not be available for this position.",
                     "Certain roles may require U.S. citizenship.",
                     "Visa sponsorship may be available for exceptional candidates."):
            with self.subTest(text=text):
                got = workauth.stance(text)
                self.assertEqual((got["stance"], got["kind"]), ("gray", "hedged"))

    def test_the_most_severe_finding_decides_and_the_rest_stay_as_evidence(self):
        text = ("CPT students are welcome to apply. We do not sponsor H-1B visas. "
                "This role requires U.S. citizenship.")
        got = workauth.stance(text)
        self.assertEqual((got["stance"], got["kind"]), ("red", "citizenship"))
        self.assertEqual([e["stance"] for e in got["evidence"]], ["red", "yellow", "green"])

    def test_no_h1b_but_cpt_welcome_is_yellow_and_closes_nothing(self):
        text = "H-1B sponsorship is not available; CPT and OPT are accepted."
        got = workauth.stance(text)
        self.assertEqual(got["stance"], "yellow")
        self.assertEqual({e["stance"] for e in got["evidence"]}, {"yellow", "green"})
        self.assertIsNone(workauth.restriction(text))

    def test_every_kind_has_a_stance_and_a_label(self):
        for k in workauth.KIND_STANCE:
            self.assertIn(workauth.stance_of(k), workauth.STANCES)
            self.assertTrue(workauth.KIND_LABEL[k])
        self.assertEqual(workauth.stance_of(""), "gray")
        self.assertEqual(workauth.worst(["green", "yellow"]), "yellow")
        self.assertEqual(workauth.worst([]), "gray")


if __name__ == "__main__":
    unittest.main()
