# -*- coding: utf-8 -*-
"""jobs/pay.py: the pay a posting states, when that figure is believed, and what stands in when it is not.

The wording in these tests is real. The one-line cases are answers the verifier gave for postings in the
Jobs tab; the page cases are the pay sentences of postings read on 2026-10-03. Change an expectation only
together with the rule change that justifies it.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import pay, rank          # noqa: E402

# Enough ordinary posting text that a page reads like one.
BODY = ("About the role. You will work with engineers on real systems and ship code that matters to the "
        "business. ") * 3


def line(text, **kw):
    """The verifier's one-line pay answer, read the way batch.py reads it."""
    return pay.expected(text, read_from="verifier", strict=False, **kw)


def page(text, **kw):
    """A fetched posting page, read the way batch.py reads it."""
    return pay.expected(BODY + "\n" + text, read_from="page", **kw)


class FromTheVerifiersLine(unittest.TestCase):

    def test_hourly_figures_are_shown_as_posted(self):
        for text, shown in [
            ("$32 per hour", "$32/hr"),
            ("$58.37 hourly", "$58/hr"),
            ("$40 - $45 hourly", "$40–45/hr"),
            ("$20 to $33 hourly", "$20–33/hr"),
            ("$28.00 to $33.00 hourly", "$28–33/hr"),
            ("$30.50 - $33.55 / Hour", "$30–34/hr"),
            ("$30 - $50 USD hourly", "$30–50/hr"),
            ("$70 USD/hour for Master's students", "$70/hr"),
            ("$70/hour (Master's students)", "$70/hr"),
            ("$31–$62/hour (Mountain View)", "$31–62/hr"),
            ("$25–$52/hour, based on current level of degree", "$25–52/hr"),
            ("$21 – $37.8 hourly", "$21–38/hr"),
            ("$45/hr - $51/hr", "$45–51/hr"),
        ]:
            with self.subTest(text=text):
                got = line(text)
                self.assertEqual((got["text"], got["source"]), (shown, "posting"))

    def test_other_pay_periods_are_converted_to_dollars_an_hour(self):
        for text, shown in [
            ("$8,100–$9,600 per month", "$47–55/hr"),
            ("$8,100 – 11,800 per month", "$47–68/hr"),             # the second figure has no dollar sign
            ("$44,616–$75,816 annually", "$21–36/hr"),
            ("$43,368–$73,736 (salary range for internship)", "$21–35/hr"),   # no unit: the size says yearly
            ("$12,000 for 10 weeks", "$30/hr"),
            ("$3,600 bi-weekly", "$45/hr"),
            ("$120k to $150k", "$58–72/hr"),
        ]:
            with self.subTest(text=text):
                got = line(text)
                self.assertEqual((got["text"], got["source"]), (shown, "posting"))

    def test_a_converted_figure_says_what_it_was_converted_from(self):
        got = line("$8,100–$9,600 per month")
        self.assertEqual(got["posted"], "$8,100–$9,600 per month")
        self.assertIn("The posting says: $8,100–$9,600 per month.", got["note"])
        self.assertIn("At 40 hours a week that is $47–55 an hour.", got["note"])
        self.assertNotIn("40 hours a week", line("$32 per hour")["note"])     # nothing was converted

    def test_money_beside_the_pay_is_not_the_pay(self):
        got = line("$29–$40/hour (NYC: $40/hr) plus $4,000 lump sum stipend")
        self.assertEqual(got["text"], "$29–40/hr")

    def test_an_answer_with_no_figure_falls_back_to_the_estimate(self):
        for text in ["hourly", "hourly (rate not specified)", "competitive", ""]:
            with self.subTest(text=text):
                got = line(text, tier="large firm")
                self.assertEqual((got["source"], got["text"]), ("estimate", "~$38/hr"))


class FiguresThatDoNotHoldUp(unittest.TestCase):

    def unsound(self, text, said):
        got = line(text, tier="strong firm", track="finance")
        self.assertEqual((got["source"], got["text"]), ("estimate", "~$70/hr"))
        self.assertIn(said, got["note"])
        self.assertIn(text, got["note"])                    # the posting's words are still shown
        self.assertEqual(got["posted"], text)

    def test_a_band_too_wide_to_mean_anything(self):
        self.unsound("$60,000 - $250,000", "too wide a range")

    def test_a_number_with_no_unit_that_could_be_weekly_or_monthly(self):
        self.unsound("$5,000", "does not say whether it is paid by the hour, the month or the year")

    def test_a_rate_no_internship_pays(self):
        self.unsound("$4 per hour", "works out to $4 an hour, which no internship pays")
        self.unsound("$900,000 per year", "which no internship pays")

    def test_a_range_written_backwards(self):
        self.unsound("$50 - $40 per hour", "low end above its high end")

    def test_a_wide_but_real_range_is_kept(self):
        # One band for every degree level is wide and still the posting's figure.
        self.assertEqual(line("$25–$52/hour, based on current level of degree")["source"], "posting")
        self.assertEqual(line("$20 - $60 per hour")["source"], "posting")     # exactly three times
        self.assertEqual(line("$20 - $61 per hour")["source"], "estimate")

    def test_check_passes_a_sound_figure_and_names_what_is_wrong_with_the_rest(self):
        self.assertIsNone(pay.check({"low": 45, "high": 51, "unit": "hour"}))
        self.assertIsNotNone(pay.check({"low": 45, "high": 51, "unit": None}))
        self.assertEqual(pay.hourly({"low": 8320, "high": 8320, "unit": "month"}), (48.0, 48.0))
        self.assertEqual(pay.hourly({"low": 12000, "high": 12000, "unit": "total", "weeks": 10}), (30.0, 30.0))


class FromAPostingPage(unittest.TestCase):

    def test_real_pay_sentences(self):
        for name, text, shown in [
            ("hourly range", "Hourly Pay Range: $45.00–$51.00 per hour. Actual compensation will be "
             "determined based on factors such as skills, qualifications, and experience.", "$45–51/hr"),
            ("monthly", "The expected monthly pay for this position is $20,000/month. Interns will also "
             "receive a competitive sign-on bonus and transportation to and from Boston.", "$115/hr"),
            ("monthly estimate", "The salary range for this position is estimated to be $10,000/month.",
             "$58/hr"),
            ("unit before the figure", "*In accordance with the Illinois Equal Pay Act, the minimum "
             "annualized base salary starts at $145,000.", "$70/hr"),
            ("unit in a heading", "The salary ranges for these positions are below.\n"
             "Salary Range (Semi-Monthly Rate) Investment: $6,500 – $8,500", "$75–98/hr"),
            ("no unit at all", "Base Salary: $250,000\nThe Base Salary range for the role is included "
             "below.", "$120/hr"),
        ]:
            with self.subTest(name=name):
                got = page(text)
                self.assertEqual((got["text"], got["source"]), (shown, "posting"))

    def test_pay_listed_by_degree_takes_the_masters_figure(self):
        got = page("The weekly base pay for this role will be between $4,900/Week (Bachelors), "
                   "$5,000/Week (Masters) and $5,500/Week (PhD) based on academic degree conferred.")
        self.assertEqual(got["text"], "$125/hr")
        self.assertEqual(page("Pay is $40/hr (undergraduate), $50/hr (graduate).")["text"], "$50/hr")

    def test_pay_listed_by_city_takes_the_rows_city(self):
        text = ("The minimum and maximum full-time annual salaries for this role are listed below, by "
                "location.\nMcLean, VA: $147,000 - $147,000 for AI Engineer Intern\n"
                "New York, NY: $161,000 - $161,000 for AI Engineer Intern")
        self.assertEqual(page(text)["text"], "$71/hr")                                   # the first listed
        self.assertEqual(page(text, prefer=["NYC", "New York"])["text"], "$77/hr")
        self.assertEqual(page(text, prefer=["Seattle"])["text"], "$71/hr")               # not listed
        # A short city name must match as a word, not inside another one.
        two = "Pay by office. Transfer desk: $30 per hour. SF: $50 per hour."
        self.assertEqual(page(two, prefer=["SF"])["text"], "$50/hr")

    def test_money_that_is_not_pay_is_passed_over(self):
        for text in [
            "Interns receive a $5,000 sign-on bonus.",
            "We provide a housing stipend of $2,500 per month.",
            "Our 401(k) match is up to $10,000 annually.",
            "We raised $200 million last year and manage $60 billion in assets.",
            "Plans start at $49 and teams ship weekly.",                # a price, and no word about pay
            "We offer competitive compensation and great benefits.",
        ]:
            with self.subTest(text=text):
                got = page(text)
                self.assertEqual(got["source"], "estimate")
                self.assertIn("The posting gives no pay figure.", got["note"])

    def test_pay_is_found_next_to_money_that_is_not(self):
        got = page("The pay for this internship is $45 per hour plus a housing stipend. A $3,000 "
                   "relocation bonus is also provided.")
        self.assertEqual(got["text"], "$45/hr")
        self.assertEqual(page("Interns are paid a stipend of $12,000 for 10 weeks.")["text"], "$30/hr")

    def test_a_unit_word_about_something_else_does_not_decide_the_unit(self):
        self.assertEqual(page("Interns are paid weekly. The salary is $95,000.")["text"], "$46/hr")

    def test_an_unsound_figure_on_a_page_falls_back_and_quotes_it(self):
        got = page("The base salary range for this position is $60,000 - $250,000 per year.",
                   tier="top-tier firm", track="swe")
        self.assertEqual((got["source"], got["text"]), ("estimate", "~$60/hr"))
        self.assertIn("$60,000 - $250,000 per year", got["note"])

    def test_salary_metadata_is_read_and_a_zero_block_is_ignored(self):
        block = ('Salary: {"@type": "MonetaryAmount", "currency": "USD", "value": {"@type": '
                 '"QuantitativeValue", "minValue": %s, "maxValue": %s, "unitText": "%s"}}')
        got = pay.expected(block % (45, 51, "HOUR") + "\n" + BODY, read_from="page")
        self.assertEqual((got["text"], got["source"]), ("$45–51/hr", "posting"))
        got = pay.expected(block % (0, 0, "YEAR") + "\n" + BODY + "\nPay: $30 per hour.", read_from="page")
        self.assertEqual(got["text"], "$30/hr")

    def test_a_long_sentence_is_quoted_in_part_with_the_figure_in_it(self):
        got = page("x" * 5 + " " + "word " * 40 + "and the pay for this role is $45 per hour " + "word " * 40)
        self.assertLess(len(got["posted"]), 140)
        self.assertIn("$45 per hour", got["posted"])


class TheEstimate(unittest.TestCase):

    def test_every_tier_the_ranker_knows_has_an_estimate_for_both_tracks(self):
        labels = [label for _, label, _ in rank.DEFAULT_PREFS["tiers"]] + [None]
        self.assertEqual(set(labels), set(pay.ESTIMATES))
        for label in labels:
            self.assertEqual(set(pay.ESTIMATES[label]), {"finance", "swe"})

    def test_a_better_tier_never_estimates_lower(self):
        labels = [label for _, label, _ in rank.DEFAULT_PREFS["tiers"]] + [None]     # best first
        for track in ("finance", "swe"):
            numbers = [pay.estimate(label, track) for label in labels]
            self.assertEqual(numbers, sorted(numbers, reverse=True))

    def test_an_unknown_tier_or_track_gets_the_untiered_or_software_number(self):
        self.assertEqual(pay.estimate("a tier nobody defined", "swe"), pay.estimate(None, "swe"))
        self.assertEqual(pay.estimate("large firm", "research"), pay.estimate("large firm", "swe"))

    def test_the_note_says_why_it_is_an_estimate(self):
        base = "Our estimate for a top-tier firm on the finance track."
        kw = dict(tier="top-tier firm", track="finance")
        self.assertEqual(pay.expected(None, **kw)["note"], base + " The posting has not been read yet.")
        self.assertEqual(pay.expected(None, read_from="unreadable", **kw)["note"],
                         base + " The posting could not be read.")
        self.assertEqual(pay.expected(BODY, read_from="page", **kw)["note"],
                         base + " The posting gives no pay figure.")
        self.assertEqual(pay.expected(None)["note"],
                         "Our estimate for a firm in no tier on the software track. The posting has not "
                         "been read yet.")

    def test_an_estimate_is_marked_as_one(self):
        got = pay.expected(None, tier="top-tier firm", track="finance")
        self.assertEqual((got["text"], got["source"], got["low"], got["high"], got["read"]),
                         ("~$115/hr", "estimate", 115.0, 115.0, None))


class TheShape(unittest.TestCase):

    def test_both_kinds_carry_the_same_keys(self):
        keys = {"low", "high", "source", "text", "note", "posted", "read"}
        self.assertEqual(set(pay.expected(None)), keys)
        self.assertEqual(set(line("$32 per hour")), keys)
        self.assertEqual(line("$32 per hour")["read"], "verifier")
        self.assertEqual((line("$40 - $45 hourly")["low"], line("$40 - $45 hourly")["high"]), (40.0, 45.0))


if __name__ == "__main__":
    unittest.main()
