"""Firm tiers in jobs/rank.py: who is in which tier, and what that does to an order.

The ranker used to give every "large" firm the same +3, so a carmaker and a trading firm were the same
firm to it. These tests pin the three things the tier table exists for: the tiers pay 6 / 4 / 2, a firm is
found under the name the feed uses for it, and a look-alike name is not.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import tracker                      # noqa: E402
from jobs import rank               # noqa: E402

KEY = tracker.company_key           # what batch.py passes; the default key is checked separately


def verdict(company, title, metro=None, raw="Somewhere, CO"):
    """The least of a filters.check verdict that rank.score reads."""
    return {"key": "%s|%s" % (company, title), "company": company, "title": title, "flags": [],
            "signals": {}, "variants": [{"id": "v1", "posted": 0, "url": "https://example.test/apply"}],
            "locations": [{"metro": metro, "raw": raw, "variant": "v1", "url": "https://example.test/apply"}]}


def firm_part(entry):
    """The one part a tier contributes, or None."""
    labels = {label for _, label, _ in rank.DEFAULT_PREFS["tiers"]}
    found = [p for p in entry["parts"] if p["label"] in labels]
    return found[0] if found else None


class TierMembership(unittest.TestCase):

    def test_the_three_tiers_pay_six_four_and_two(self):
        self.assertEqual(rank.firm_tier("Jane Street", company_key=KEY), (6, "top-tier firm"))
        self.assertEqual(rank.firm_tier("Microsoft", company_key=KEY), (6, "top-tier firm"))
        self.assertEqual(rank.firm_tier("DoorDash", company_key=KEY), (4, "strong firm"))
        self.assertEqual(rank.firm_tier("General Motors", company_key=KEY), (2, "large firm"))

    def test_a_firm_nobody_listed_has_no_tier(self):
        self.assertIsNone(rank.firm_tier("Prairie Mills", company_key=KEY))
        self.assertIsNone(rank.firm_tier("", company_key=KEY))

    def test_firms_are_found_under_the_names_the_feed_uses(self):
        for name, points in [("Five Rings Capital", 6), ("Susquehanna International Group (SIG)", 6),
                             ("Susquehanna International Group", 6), ("Akuna Capital University", 4),
                             ("The Voleon Group", 4), ("JP Morgan Chase", 4), ("Aurora Innovation", 4),
                             ("The Walt Disney Company", 2), ("Micron Technology", 2)]:
            with self.subTest(name=name):
                tier = rank.firm_tier(name, company_key=KEY)
                self.assertIsNotNone(tier, "%s is in no tier" % name)
                self.assertEqual(tier[0], points)

    def test_a_look_alike_name_is_not_tiered(self):
        # Loose company matching would file each of these under a tiered firm that shares a word with it.
        for name in ["Capital Group", "Snap-on", "Snap Finance", "Sierra Nevada Corporation", "Uber Freight",
                     "H&R Block", "Bloomberg Philanthropies", "Cohere Health", "Johnson Controls"]:
            with self.subTest(name=name):
                self.assertIsNone(rank.firm_tier(name, company_key=KEY))

    def test_the_default_key_agrees_with_the_trackers_on_plain_names(self):
        for name in ["Jane Street", "DoorDash", "General Motors"]:
            self.assertEqual(rank.firm_tier(name), rank.firm_tier(name, company_key=KEY))

    def test_no_firm_is_in_two_tiers(self):
        tier_of = {}
        for points, label, names in rank.DEFAULT_PREFS["tiers"]:
            for n in names:
                self.assertEqual(tier_of.setdefault(KEY(n), label), label, "%s is in two tiers" % n)

    def test_tiers_are_listed_best_first(self):
        points = [p for p, _, _ in rank.DEFAULT_PREFS["tiers"]]
        self.assertEqual(points, sorted(points, reverse=True))


class TierInTheScore(unittest.TestCase):

    def score(self, *a, **kw):
        return rank.score(verdict(*a, **kw), company_key=KEY)

    def test_a_trading_firm_software_role_outranks_a_carmaker_ml_role(self):
        # The case that prompted the change: under one flat +3 the carmaker won, 12 to 11.
        carmaker = self.score("General Motors", "Machine Learning Engineer Intern", "bay_area", "Sunnyvale, CA")
        trading = self.score("Jane Street", "Software Engineer Intern", "nyc", "New York, NY")
        self.assertEqual(carmaker["score"], 6 + 2 + 3)
        self.assertEqual(trading["score"], 5 + 6 + 3)
        order = rank.rank([verdict("General Motors", "Machine Learning Engineer Intern", "bay_area"),
                           verdict("Jane Street", "Software Engineer Intern", "nyc")], company_key=KEY)
        self.assertEqual([e["company"] for e in order], ["Jane Street", "General Motors"])

    def test_the_tier_is_one_named_part_of_the_score(self):
        e = self.score("DoorDash", "Software Engineer Intern", "bay_area", "San Francisco, CA")
        part = firm_part(e)
        self.assertEqual((part["points"], part["label"], part["text"]), (4, "strong firm", "Strong firm."))
        self.assertEqual(e["score"], sum(p["points"] for p in e["parts"]))

    def test_an_untiered_firm_gets_no_firm_part_and_no_penalty(self):
        e = self.score("Prairie Mills", "Software Developer Intern", None, "Sioux Falls, SD")
        self.assertIsNone(firm_part(e))
        self.assertEqual(e["score"], 5)

    def test_the_small_robotics_mark_down_applies_only_outside_the_tiers(self):
        small = self.score("Zipline", "Autonomy Intern", "bay_area", "South San Francisco, CA")
        tiered = self.score("Waymo", "Autonomy Intern", "bay_area", "Mountain View, CA")
        self.assertIn("small robotics company", [p["label"] for p in small["parts"]])
        self.assertNotIn("small robotics company", [p["label"] for p in tiered["parts"]])
        self.assertEqual(firm_part(tiered)["points"], 6)

    def test_moving_a_name_between_tiers_is_the_whole_edit(self):
        prefs = dict(rank.DEFAULT_PREFS)
        prefs["tiers"] = [(6, "top-tier firm", ["Prairie Mills"]), (4, "strong firm", []), (2, "large firm", [])]
        e = rank.score(verdict("Prairie Mills", "Software Developer Intern"), prefs=prefs, company_key=KEY)
        self.assertEqual(e["score"], 5 + 6)
        self.assertIsNone(firm_part(rank.score(verdict("Jane Street", "Software Engineer Intern"),
                                               prefs=prefs, company_key=KEY)))


if __name__ == "__main__":
    unittest.main()
