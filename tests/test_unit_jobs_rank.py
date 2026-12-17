"""jobs/rank.py: pure. The order follows his stated preferences, and every
point is explained."""

import unittest

from jobs import filters, listings, rank
from tests._jobs_support import V, one

NOW = 1790900000


def E(**kw):
    """Score one listing built like test_jobs_filters.V."""
    v = filters.check(one(V(**kw)))
    assert v["ok"], v["reasons"]
    return rank.score(v, now=NOW)


class Explanation(unittest.TestCase):

    def test_score_is_the_sum_of_its_parts(self):
        e = E(company="DoorDash", title="Machine Learning Engineer Intern - Masters",
              locs=("Seattle, WA",))
        self.assertEqual(e["score"], sum(p["points"] for p in e["parts"]))
        texts = " ".join(p["text"] for p in e["parts"])
        self.assertIn("model-building", texts)
        self.assertIn("Strong firm", texts)                # DoorDash is in the +4 tier
        self.assertIn("Seattle", texts)
        self.assertIn("Master's", texts)
        for p in e["parts"]:
            self.assertTrue(p["text"].endswith("."), p)
            self.assertTrue(p["label"] and len(p["label"]) < 30, p)       # the one-line summary stays short
        self.assertEqual([p["label"] for p in e["parts"]][:3],
                         ["model-building work", "strong firm", "Seattle, WA"])


class WorkType(unittest.TestCase):

    def test_model_building_above_evaluation(self):
        build = E(title="Machine Learning Engineer Intern")
        evalu = E(title="ML Evaluation Intern")
        self.assertGreater(build["score"], evalu["score"])

    def test_model_risk_validation_ranks_low_even_at_a_good_firm(self):
        risk = E(company="Goldman Sachs", title="Model Risk Validation Intern")
        small_swe = E(company="Tiny Co", title="Software Engineer Intern",
                      locs=("Des Moines, IA",))
        self.assertLess(risk["score"], small_swe["score"])
        self.assertLessEqual(risk["score"], 1)      # -6 work, +4 strong firm, +3 NYC

    def test_labeling_is_evaluation_work(self):
        e = E(company="Waymo", title="Software Engineering Intern - Labeling")
        self.assertIn("evaluation", e["parts"][0]["text"])

    def test_master_data_is_not_model_building(self):
        e = E(title="Material Master Data Intern")
        self.assertNotIn("model-building", e["parts"][0]["text"])

    def test_ai_wording_on_a_business_role_is_not_model_building(self):
        # His call, 2026-11-17: these filled batches once the big-firm roles ran out.
        for title in ("AI Business Strategy & Operations Intern", "AI Education Intern", "Intern - Data and AI Enablement",
                      "Data Analyst Intern - AI & Machine Learning Focus", "AI Product Management Intern",
                      "Summer 2027 Innovation and AI Transformation Intern", "Intern - Sales Applications & AI Analyst"):
            e = E(title=title)
            self.assertEqual((e["parts"][0]["points"], e["parts"][0]["label"]),
                             (-1, "analytics or business role that mentions AI"), title)

    def test_an_engineering_or_science_role_keeps_its_ai_credit(self):
        for title in ("AI Engineer Intern - Mission Innovation Lab", "Applied AI Intern", "Data Science & AI Intern",
                      "AI Research Intern - Time Series Foundation Models", "AI & Operations Research Intern",
                      "Analytics and Quantitative Modeling Intern", "Machine Learning Engineering Intern"):
            self.assertEqual(E(title=title)["parts"][0]["points"], 6, title)

    def test_a_business_role_at_a_big_firm_does_not_jump_the_queue(self):
        e = E(company="Google", title="AI Strategy & Operations Intern", locs=("Mountain View, CA",))
        self.assertFalse(rank.big_firm_role(e))
        self.assertTrue(rank.big_firm_role(E(company="Google", title="AI Engineer Intern", locs=("Mountain View, CA",))))


class FirmAndCity(unittest.TestCase):

    def test_large_firm_above_small_robotics_startup(self):
        big = E(company="Salesforce", title="Software Engineer Intern", locs=("SF",))
        bot = E(company="Acme Robotics", title="Software Engineer Intern", locs=("SF",))
        self.assertGreater(big["score"], bot["score"])
        self.assertIn("robotics", " ".join(p["text"] for p in bot["parts"]))

    def test_swe_prefers_bay_area_and_seattle(self):
        a = E(title="Software Engineer Intern", locs=("Austin, TX", "Seattle, WA", "NYC"))
        self.assertEqual(a["city"], "Seattle, WA")
        self.assertEqual(a["track"], "swe")

    def test_finance_prefers_nyc_chicago_boston(self):
        a = E(company="Optiver", title="Software Engineer Intern",
              locs=("SF", "Chicago, IL"))
        self.assertEqual(a["city"], "Chicago, IL")
        self.assertEqual(a["track"], "finance")

    def test_chosen_city_brings_its_own_link(self):
        chi = V(company="Optiver", locs=("Chicago, IL",), vid="simplify:chi")
        aus = V(company="Optiver", locs=("Austin, TX",), vid="simplify:aus")
        e = rank.score(filters.check(one(aus, chi)), now=NOW)
        self.assertEqual(e["city"], "Chicago, IL")
        self.assertEqual(e["variant_id"], "simplify:chi")
        self.assertTrue(e["url"].endswith("simplify:chi"))

    def test_quant_category_is_finance(self):
        e = E(company="Unknown LLC", title="Quantitative Developer Intern", category="Quant")
        self.assertEqual(e["track"], "finance")


class Adjustments(unittest.TestCase):

    def test_flags_cost_a_point_and_say_why(self):
        tx = E(title="Software Engineer Intern", locs=("Austin, TX",))
        ny = E(title="Software Engineer Intern", locs=("Denver, CO",))
        self.assertEqual(tx["score"], ny["score"] - 1)
        self.assertIn("Texas", " ".join(p["text"] for p in tx["parts"]))

    def test_an_assumed_season_costs_a_point(self):
        stated = rank.score(filters.check(one(V())), now=NOW)
        v = V(terms=("N/A",))
        v["posted_date"] = "2026-10-20"
        assumed = rank.score(filters.check(one(v)), now=NOW)
        self.assertEqual(assumed["score"], stated["score"] - 1)
        self.assertIn("check the season", [p["label"] for p in assumed["parts"]])

    def test_bachelors_tag(self):
        b = E(degrees=("Bachelor's",))
        m = E(degrees=("Bachelor's", "Master's"))
        self.assertEqual(b["score"], m["score"] - 1)

    def test_fresh(self):
        old = rank.score(filters.check(one(V())), now=NOW)          # posted=1
        v = V()
        v["posted"] = NOW - 3600
        new = rank.score(filters.check(one(v)), now=NOW)
        self.assertEqual(new["score"] - old["score"], 0.5)


class Resume(unittest.TestCase):

    def check(self, company, title, want, category="Software"):
        v = filters.check(one(V(company=company, title=title, category=category)))
        self.assertEqual(rank.resume_for(v)[0], want, (company, title))

    def test_variants(self):
        self.check("DRW", "Software Developer Intern", "SWE-fin")
        self.check("Stripe", "Backend Engineer Intern", "SWE-fin")
        self.check("Optiver", "Software Engineer Intern", "SWE-fin")
        self.check("BlackRock", "Quantitative Master's Intern - Investments", "Data", "Quant")
        self.check("Two Sigma", "Quantitative Researcher Intern", "Data", "Quant")
        self.check("Figma", "Software Engineer Intern", "SWE")
        self.check("DoorDash", "Machine Learning Engineer Intern", "AIML")
        self.check("Capital One", "AI Engineer Intern", "AIML")
        self.check("Phonic", "LLM Research Intern", "MLLM")
        self.check("Bedrock", "Multimodal Evaluation Intern", "MLLM")
        self.check("Red Ventures", "Data Science Intern", "Data", "AI/ML/Data")


class Order(unittest.TestCase):

    def test_stable_and_best_first(self):
        vs = [V(company=c, title=t, locs=l, vid="simplify:%d" % i) for i, (c, t, l) in enumerate([
            ("Tiny Co", "Marketing Analytics Intern", ("Rosemont, IL",)),
            ("DoorDash", "Machine Learning Engineer Intern", ("Seattle, WA",)),
            ("Assurant", "Software Engineer Intern", ("Miami, FL",)),
        ])]
        verdicts = [filters.check(x) for x in listings.dedupe(vs)]
        a = [e["company"] for e in rank.rank(verdicts, now=NOW)]
        b = [e["company"] for e in rank.rank(list(reversed(verdicts)), now=NOW)]
        self.assertEqual(a, b)
        self.assertEqual(a[0], "DoorDash")
        self.assertEqual(a[-1], "Tiny Co")


def by_score(*entries):
    return sorted(entries, key=lambda e: -e["score"])


class BigFirmsFirst(unittest.TestCase):
    """His call, 2026-11-11: batches fall largely on big firms."""

    def test_big_firm_role_comes_first_even_when_a_smaller_firm_scores_more(self):
        small = E(company="Tiny Co", title="Machine Learning Engineer Intern", locs=("SF",))
        big = E(company="General Motors", title="Software Engineer Intern", locs=("Detroit, MI",))
        self.assertGreater(small["score"], big["score"])          # 6+3 against 5+2
        out = rank.prioritize(by_score(small, big))
        self.assertEqual([e["company"] for e in out], ["General Motors", "Tiny Co"])
        moved = out[1]
        self.assertEqual(moved["score"], small["score"])           # the score is not touched
        self.assertEqual(moved["score"], sum(p["points"] for p in moved["parts"]))
        self.assertEqual((moved["parts"][-1]["points"], moved["parts"][-1]["label"]), (0, "after big firms"))
        self.assertIn("no tier list", moved["parts"][-1]["text"])
        self.assertNotIn("after big firms", [p["label"] for p in small["parts"]])   # copied, not changed

    def test_each_group_keeps_its_ranked_order(self):
        es = by_score(E(company="NVIDIA", title="Machine Learning Intern", locs=("SF",)),
                      E(company="Bosch", title="Software Engineer Intern", locs=("Detroit, MI",)),
                      E(company="Salesforce", title="Software Engineer Intern", locs=("SF",)),
                      E(company="Tiny Co", title="Machine Learning Engineer Intern", locs=("SF",)),
                      E(company="Small LLC", title="Software Engineer Intern", locs=("Denver, CO",)))
        self.assertEqual([e["company"] for e in rank.prioritize(es)],
                         ["NVIDIA", "Salesforce", "Bosch", "Tiny Co", "Small LLC"])

    def test_off_target_work_at_a_big_firm_waits_its_turn(self):
        ana = E(company="Goldman Sachs", title="Marketing Analytics Intern", locs=("NYC",))
        swe = E(company="Tiny Co", title="Software Engineer Intern", locs=("Denver, CO",))
        self.assertFalse(rank.big_firm_role(ana))
        out = rank.prioritize(by_score(ana, swe))
        self.assertEqual([e["company"] for e in out], ["Goldman Sachs", "Tiny Co"])     # score order
        self.assertEqual(out[0]["parts"], ana["parts"])                                 # nothing to explain

    def test_no_note_when_nothing_moved(self):
        big = E(company="Salesforce", title="Software Engineer Intern", locs=("SF",))
        small = E(company="Tiny Co", title="Software Engineer Intern", locs=("Denver, CO",))
        out = rank.prioritize(by_score(big, small))
        self.assertEqual(out[1]["parts"], small["parts"])

    def test_the_rule_is_data(self):
        small = E(company="Tiny Co", title="Machine Learning Engineer Intern", locs=("SF",))
        big = E(company="General Motors", title="Software Engineer Intern", locs=("Detroit, MI",))
        off = dict(rank.DEFAULT_PREFS, big_first=None)
        self.assertEqual([e["company"] for e in rank.prioritize(by_score(small, big), off)],
                         ["Tiny Co", "General Motors"])
        top_two_tiers = dict(rank.DEFAULT_PREFS,
                             big_first={"min_firm_points": 4, "min_work_points": 0, "min_score": 6})
        self.assertFalse(rank.big_firm_role(big, top_two_tiers))           # General Motors is tier 2

    def test_unrecognised_work_at_a_top_firm_counts_but_a_weak_fit_does_not(self):
        research = E(company="Microsoft", title="Research Intern - Algorithms Group: Theory",
                     locs=("Denver, CO",))
        self.assertEqual(research["work_points"], 0)
        self.assertTrue(rank.big_firm_role(research))                      # 0 + 6
        weak = E(company="Applied Materials", title="Industrial Engineering Intern", locs=("Denver, CO",))
        self.assertFalse(rank.big_firm_role(weak))                         # 0 + 2, under the floor of 6

    def test_feed_spellings_of_listed_firms(self):
        self.assertEqual(rank.firm_tier("Samsung Semiconductor"), (2, "large firm"))
        self.assertEqual(rank.firm_tier("Motorola Solutions"), (2, "large firm"))


if __name__ == "__main__":
    unittest.main()
