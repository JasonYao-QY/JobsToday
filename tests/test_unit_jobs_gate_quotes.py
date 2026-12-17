# -*- coding: utf-8 -*-
"""A failed graduation or term gate stands only as far as its own quote bears it out (2026-11-07).

The verifier model failed these on a batch of real postings for a December 2027 graduate: "November 2027 or
later", "between December 2027 and June 2028", "Fall 2027 or Spring 2028", and postings that only leave the
season unsaid. 7 of 9 red rows were wrong. Pinned here: those quotes no longer make a row red, the two real
reds (an undergraduate-only posting, a May 2028 window) still do, and a quote that names another term, year
or window still stands. No network, no model.
"""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import batch, verify      # noqa: E402

HIM = "Master's student (M.S. Computer Science, Analytical University), graduating December 2027"
DEC_2027 = verify.his_graduation(HIM)

# Quotes the model failed in the 2026-11-07 batch, word for word from the stored verdicts.
INCLUDES_HIM = [
    "Expected graduation date of November 2027 or later",                                     # Qualcomm
    "Are pursuing a Bachelor's, Master's, or PhD in Computer Science, Computer Engineering, Physics, "
    "Mathematics, Machine Learning, or any related science discipline and have an expected graduation date "
    "between December 2027 and June 2028",                                                    # DRW
    "Must be graduating in December 2027 or Spring 2028.",                                    # Palantir
    "You will graduate in fall 2027 or spring 2028 with a Master's or PhD degree",            # Databricks
    "with a graduation date in Fall 2027 or Spring 2028",                                     # Scale AI
    "graduating in Fall 2027 or Spring 2028",                                                 # Vercel
    "graduating no later than June 2028",
    "graduation between Fall 2027 and Spring 2028",
    "expected graduation December 2027 – June 2028",
]
LEAVES_HIM_OUT = [
    "Anticipated graduation date of May 2028 or later",                                       # Baird (real)
    "graduating May 2027 or earlier",
    "expected graduation date between December 2026 and June 2027",
    "graduating in Spring 2028",
    "expected graduation before December 2027",
    "graduating after December 2027",
]
TERM_UNFOUNDED = [
    "Must be available for 11–14 weeks during Summer 2027 (May–September)",          # Qualcomm
    "The posting says the goal is \"deployment during your ten weeks\" and mentions \"Summer\" only in the "
    "context of the internship (\"Throughout the summer, we host a variety of...\"). It does not state a Summer "
    "2027 start date explicitly, and the application asks for expected graduation between December 2027 and "
    "June 2028.",                                                                              # DRW
    "Must be graduating in December 2027 or Spring 2028. Posting is an internship with no Summer 2027 start "
    "stated; the candidate wants a Summer 2027 internship.",                                   # Palantir
    "Title says \"Data Science Intern (2027 Start)\" but no Summer 2027 start is stated; the posting only says "
    "\"We will discuss more with you as you move through the process!\"",                      # Databricks
    "We are seeking a local student who can start in June 2027.",                              # Baird
]
TERM_STANDS = [
    "This is a Fall 2027 internship.",
    "6-month co-op from January to June 2027",
    "Summer 2026 internship program",
    "2027 Spring/Summer Intern",
    "Start date: immediately",
    "Part-time during the school year",
    "Internship runs June 2028 to August 2028",
]


def verdict(**checks):
    full = {c: {"ok": None, "evidence": ""} for c in verify.CHECKS}
    for name, (ok, evidence) in checks.items():
        full[name] = {"ok": ok, "evidence": evidence}
    return {"readable": True, "page_hash": "h", "verifier": "llm/test/p2", "summary": "s", "checks": full,
            "stance": {"stance": "gray", "evidence": "", "said": "unclear"}}


class Graduation(unittest.TestCase):

    def test_his_graduation_is_read_from_the_candidate_line(self):
        self.assertEqual(verify._month_words(DEC_2027), "December 2027")
        self.assertIsNone(verify.his_graduation("Master's student (graduation date not given)"))

    def test_a_window_that_includes_him_does_not_stand(self):
        for q in INCLUDES_HIM:
            self.assertIn("December 2027", verify.gate_overruled("graduation", q, DEC_2027) or "", q)

    def test_a_window_that_leaves_him_out_stands(self):
        for q in LEAVES_HIM_OUT:
            self.assertIsNone(verify.gate_overruled("graduation", q, DEC_2027), q)

    def test_words_that_cannot_be_read_leave_the_model_answer(self):
        for q in ("", "must be graduating soon", "Class of 2028", "Rising seniors only"):
            self.assertIsNone(verify.gate_overruled("graduation", q, DEC_2027), q)

    def test_without_his_date_nothing_is_overruled(self):
        with mock.patch.dict(os.environ, {"TODAY_CANDIDATE": "Master's student"}):
            self.assertIsNone(verify.gate_overruled("graduation", INCLUDES_HIM[0]))
        with mock.patch.dict(os.environ, {"TODAY_CANDIDATE": HIM}):
            self.assertTrue(verify.gate_overruled("graduation", INCLUDES_HIM[0]))


class Term(unittest.TestCase):

    def test_summer_2027_or_an_unsaid_start_does_not_stand(self):
        for q in TERM_UNFOUNDED:
            self.assertTrue(verify.gate_overruled("term", q), q)
        self.assertIn("unsaid", verify.gate_overruled("term", TERM_UNFOUNDED[2]))
        self.assertIn("names a Summer 2027 start", verify.gate_overruled("term", TERM_UNFOUNDED[0]))

    def test_another_season_co_op_year_or_start_stands(self):
        for q in TERM_STANDS:
            self.assertIsNone(verify.gate_overruled("term", q), q)

    def test_other_gates_and_empty_quotes_are_never_overruled(self):
        for name in ("degree", "class_standing", "location", "citizenship", "clearance", "sponsorship"):
            self.assertIsNone(verify.gate_overruled(name, INCLUDES_HIM[0]), name)
        self.assertIsNone(verify.gate_overruled("term", ""))


class RowLabels(unittest.TestCase):
    """What the tab shows: the label is worked out on every read, so rows checked before the rule change too."""

    def setUp(self):
        p = mock.patch.dict(os.environ, {"TODAY_CANDIDATE": HIM})
        p.start()
        self.addCleanup(p.stop)

    def stance(self, v):
        return batch.row_stance({"company": "Acme", "detail": {"verdict": v}})

    def test_an_overruled_window_is_no_longer_red(self):
        v = verdict(graduation=(False, INCLUDES_HIM[0]), term=(False, TERM_UNFOUNDED[0]))
        self.assertEqual(self.stance(v)["stance"], "gray")

    def test_no_sponsorship_shows_once_the_window_is_overruled(self):
        no = "This internship aligns to a potential role that is not eligible for Qualcomm immigration sponsorship."
        v = verdict(graduation=(False, INCLUDES_HIM[0]), sponsorship=(False, no))
        v["stance"] = {"stance": "yellow", "evidence": no, "said": "yellow"}
        self.assertEqual(self.stance(v)["stance"], "yellow")

    def test_the_real_reds_stay_red(self):
        baird = verdict(degree=(False, "Pursuing a bachelor's degree in Computer Science"),
                        graduation=(False, LEAVES_HIM_OUT[0]), term=(False, TERM_UNFOUNDED[4]))
        alaska = verdict(class_standing=(False, "Must have achieved a junior or higher academic standing"))
        for v in (baird, alaska):
            self.assertEqual(self.stance(v)["stance"], "red")
        self.assertEqual(self.stance(verdict(graduation=(False, LEAVES_HIM_OUT[0])))["stance"], "red")
        self.assertEqual(self.stance(verdict(term=(False, TERM_STANDS[0])))["stance"], "red")

    def test_the_tab_marks_an_overruled_check_and_leaves_the_rest(self):
        v = verdict(graduation=(False, INCLUDES_HIM[0]), degree=(True, "Master's"))
        d = batch._with_overruled({"verdict": v})
        self.assertIn("December 2027", d["verdict"]["checks"]["graduation"]["overruled"])
        self.assertNotIn("overruled", d["verdict"]["checks"]["degree"])
        self.assertFalse(d["verdict"]["checks"]["graduation"]["ok"])          # the stored answer is untouched
        self.assertNotIn("overruled", v["checks"]["graduation"])               # nothing written back
        same = {"verdict": verdict(degree=(False, "Undergraduates only"))}
        self.assertIs(batch._with_overruled(same), same)


if __name__ == "__main__":
    unittest.main()
