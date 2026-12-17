"""jobs/filters.py: pure, no network. Each drop must come with its reason."""

import os
import unittest

from jobs import filters, listings
from tests._jobs_support import FEED_FIXTURE as FIXTURE, V, one



class Basics(unittest.TestCase):

    def test_plain_eligible(self):
        v = filters.check(one(V()))
        self.assertTrue(v["ok"], v["reasons"])
        self.assertEqual(v["reasons"], [])
        self.assertEqual([l["raw"] for l in v["locations"]], ["NYC"])

    def test_every_drop_has_code_and_text(self):
        with open(FIXTURE, "rb") as f:
            ls = listings.dedupe(listings.parse(f.read()), live_only=False)
        _, dropped = filters.check_all(ls)
        self.assertTrue(dropped)
        for d in dropped:
            self.assertFalse(d["ok"])
            self.assertTrue(d["reasons"])
            for r in d["reasons"]:
                self.assertTrue(r["code"] and r["text"].endswith("."), r)


class Terms(unittest.TestCase):

    def test_wrong_term(self):
        v = filters.check(one(V(terms=("Summer 2026",))))
        self.assertEqual(v["reasons"][0]["code"], "term")

    def test_other_seasons_are_flagged_not_dropped(self):
        v = filters.check(one(V(terms=("Spring 2027", "Summer 2027"))))
        self.assertTrue(v["ok"])
        self.assertIn("multi_term", [f["code"] for f in v["flags"]])

    def test_title_naming_spring_only_is_dropped(self):
        v = filters.check(one(V(title="Product Manager Co-op - Spring 2027")))
        self.assertEqual(v["reasons"][0]["code"], "term")

    def test_spring_or_summer_title_is_flagged(self):
        v = filters.check(one(V(title="Analytics Intern - Spring or Summer 2027")))
        self.assertTrue(v["ok"])
        self.assertIn("multi_term", [f["code"] for f in v["flags"]])

    def test_fall_without_a_year_is_not_a_term(self):
        self.assertTrue(filters.check(one(V(title="Fall Detection ML Intern")))["ok"])

    def test_coop_flag(self):
        v = filters.check(one(V(title="Software Engineering Intern/Co-op")))
        self.assertTrue(v["ok"])
        self.assertIn("coop", [f["code"] for f in v["flags"]])


def NA(title="Software Engineer Intern", posted="2026-10-20", terms=("N/A",), **kw):
    """A SimplifyJobs row that gives no season, posted on `posted`."""
    v = V(title=title, terms=terms, **kw)
    v["posted_date"] = posted
    return v


class NoSeason(unittest.TestCase):
    """SimplifyJobs leaves the season blank ("N/A") on many postings, most of them this round's. Those are taken
    as Summer 2027 and flagged, so the posting check reads the real season (his call, 2026-11-17), except
    research programs, co-ops and part-time work, which run year-round or in a school term, and postings
    from before the round opened."""

    def test_no_season_is_taken_as_summer_and_flagged(self):
        for terms in (("N/A",), ()):
            v = filters.check(one(NA(terms=terms)))
            self.assertTrue(v["ok"], (terms, v["reasons"]))
            self.assertIn("term_unstated", [f["code"] for f in v["flags"]])
            self.assertNotIn("multi_term", [f["code"] for f in v["flags"]])

    def test_research_programs_coops_and_part_time_work_stay_out(self):
        for title in ("Research Scientist Intern - Robotics", "Research Intern - Data Systems", "Student Researcher",
                      "AI Fellows Program - ML Systems", "Research Resident", "Software Engineer Co-op",
                      "Part-Time AI Intern", "Student Worker - Data Analyst", "Data Scientist New Grad"):
            v = filters.check(one(NA(title=title)))
            self.assertFalse(v["ok"], title)
            self.assertEqual(v["reasons"][0]["code"], "term", title)
            self.assertIn("No season given", v["reasons"][0]["text"], title)
        self.assertTrue(filters.check(one(NA(title="Research Engineer Intern")))["ok"])

    def test_a_posting_from_before_the_round_stays_out(self):
        v = filters.check(one(NA(posted="2026-04-10")))
        self.assertFalse(v["ok"])
        self.assertIn("before the Summer 2027 round opened", v["reasons"][0]["text"])

    def test_a_stated_season_still_decides(self):
        self.assertEqual(filters.check(one(NA(terms=("Winter 2026", "N/A"))))["reasons"][0]["text"],
                         "Not a Summer 2027 posting (Winter 2026).")
        v = filters.check(one(NA(terms=("Summer 2027", "N/A"))))
        self.assertTrue(v["ok"])
        self.assertEqual([f["code"] for f in v["flags"]], [])          # N/A is no second season

    def test_a_variant_that_states_the_season_beside_it_needs_no_flag(self):
        v = filters.check(one(NA(vid="simplify:a", locs=("NYC",)), V(vid="simplify:b", locs=("Seattle, WA",))))
        self.assertTrue(v["ok"])
        self.assertNotIn("term_unstated", [f["code"] for f in v["flags"]])

    def test_the_rule_can_be_turned_off(self):
        rules = dict(filters.DEFAULT_RULES, unstated_term_since=None)
        v = filters.check(one(NA()), rules=rules)
        self.assertEqual(v["reasons"][0]["text"], "Not a Summer 2027 posting (no term).")


class FromSpeedyapply(unittest.TestCase):
    """Speedyapply's rows have no term column (listings.py assumes Summer 2027 and says so) and name a PhD req
    in the title. The tab must say when the term was assumed, and only then."""

    def setUp(self):
        with open(os.path.join(os.path.dirname(__file__), "fixtures", "speedyapply_slice.md"), "rb") as f:
            self.vs = listings.parse(f.read(), "speedyapply-md", asof=1793990000)

    def listing(self, words):
        return one(next(v for v in self.vs if words in v["title"]))

    def test_an_assumed_term_is_flagged(self):
        v = filters.check(self.listing("Human Language Models"))
        self.assertTrue(v["ok"], v["reasons"])
        self.assertIn("term_assumed", [f["code"] for f in v["flags"]])

    def test_a_term_the_title_names_is_not(self):
        v = filters.check(self.listing("ERP Intern"))
        self.assertTrue(v["ok"], v["reasons"])
        self.assertNotIn("term_assumed", [f["code"] for f in v["flags"]])

    def test_a_simplify_row_beside_it_gives_the_term(self):
        sa = next(v for v in self.vs if "Human Language Models" in v["title"])
        simplify = V(company=sa["company"], title=sa["title"], vid="simplify:t1")
        v = filters.check(one(sa, simplify))
        self.assertTrue(v["ok"])
        self.assertNotIn("term_assumed", [f["code"] for f in v["flags"]])

    def test_phd_and_non_summer_rows_are_dropped(self):
        for words, code in (("Foundation Model Optimization", "degree"), ("Spring 2027", "term")):
            v = filters.check(self.listing(words))
            self.assertFalse(v["ok"], words)
            self.assertEqual(v["reasons"][0]["code"], code, words)


class Degrees(unittest.TestCase):

    def test_phd_only_tag_dropped(self):
        v = filters.check(one(V(degrees=("PhD",))))
        self.assertEqual(v["reasons"][0]["code"], "degree")

    def test_mba_only_tag_dropped(self):
        self.assertFalse(filters.check(one(V(degrees=("MBA",))))["ok"])

    def test_bachelors_only_tag_is_soft(self):
        v = filters.check(one(V(degrees=("Bachelor's",))))
        self.assertTrue(v["ok"])
        self.assertIn("bachelors_tag", [f["code"] for f in v["flags"]])

    def test_untagged_passes_silently(self):
        v = filters.check(one(V(degrees=())))
        self.assertTrue(v["ok"])
        self.assertEqual(v["flags"], [])

    def test_title_degree_words(self):
        drop = ["Research Scientist Intern - PhD", "Design Verification Intern - BS",
                "Strategy Intern (MBA)", "Bachelor's Software Intern"]
        keep = ["Silicon Engineering Intern - BS/MS - Multiple Teams",
                "Software Engineering Intern - Behavior Test - MS",
                "Quantitative Master’s Intern - Investments",
                "Material Master Data Intern"]
        for t in drop:
            self.assertEqual(filters.check(one(V(title=t)))["reasons"][0]["code"], "degree", t)
        for t in keep:
            self.assertTrue(filters.check(one(V(title=t)))["ok"], t)

    def test_masters_signal(self):
        self.assertTrue(filters.check(one(V(title="SWE Intern - MS")))["signals"]["masters_title"])
        self.assertTrue(filters.check(one(V(title="SWE Intern - BS/MS")))["signals"]["masters_title"])
        self.assertFalse(filters.check(one(V(title="Material Master Data Intern")))
                         ["signals"]["masters_title"])

    def test_variants_judged_separately(self):
        # SIG: same title, one Philadelphia/NYC row PhD-only, one Master's.
        phd = V(company="SIG", title="Quantitative Research Intern",
                locs=("Philadelphia, PA", "NYC"), degrees=("PhD",), vid="simplify:phd")
        ms = V(company="SIG", title="Quantitative Research Intern",
               locs=("Ardmore, PA",), degrees=("Master's",), vid="simplify:ms")
        v = filters.check(one(phd, ms))
        self.assertTrue(v["ok"])
        self.assertEqual([x["id"] for x in v["variants"]], ["simplify:ms"])
        self.assertEqual([l["raw"] for l in v["locations"]], ["Ardmore, PA"])


class ClassStanding(unittest.TestCase):

    def test_undergrad_titles(self):
        for t in ("Software Undergrad Engineer Intern",
                  "Machine Learning and Artificial Intelligence Undergraduate Intern",
                  "Business Intelligence Apprentice",
                  "Early Career Software Intern",
                  "Sophomore Technology Intern"):
            self.assertEqual(filters.check(one(V(title=t)))["reasons"][0]["code"],
                             "class_standing", t)

    def test_graduate_is_not_undergraduate(self):
        self.assertTrue(filters.check(one(V(title="Multifamily Graduate Intern")))["ok"])


class Location(unittest.TestCase):

    def test_non_us_only(self):
        v = filters.check(one(V(locs=("London, UK", "Toronto, ON, Canada"))))
        self.assertEqual(v["reasons"][0]["code"], "non_us")

    def test_mixed_keeps_us_cities_only(self):
        v = filters.check(one(V(locs=("London, UK", "NYC"))))
        self.assertTrue(v["ok"])
        self.assertEqual([l["raw"] for l in v["locations"]], ["NYC"])

    def test_london_variant_never_survives(self):
        a = V(locs=("Chicago, IL",), vid="simplify:chi")
        b = V(locs=("London, UK",), vid="simplify:lon")
        v = filters.check(one(a, b))
        self.assertEqual([x["id"] for x in v["variants"]], ["simplify:chi"])

    def test_unknown_location_is_flagged_not_dropped(self):
        v = filters.check(one(V(locs=("Springfield",))))
        self.assertTrue(v["ok"])
        self.assertIn("location_unknown", [f["code"] for f in v["flags"]])

    def test_texas(self):
        v = filters.check(one(V(locs=("Austin, TX", "Chicago, IL"))))
        self.assertTrue(v["ok"])
        self.assertIn("texas", [f["code"] for f in v["flags"]])
        self.assertTrue(v["signals"]["texas"])
        self.assertFalse(v["signals"]["texas_only"])
        self.assertTrue(filters.check(one(V(locs=("Texas",))))["signals"]["texas_only"])

    def test_remote_us(self):
        self.assertTrue(filters.check(one(V(locs=("Remote in USA",))))["ok"])


class Exclusions(unittest.TestCase):

    def test_company_wide(self):
        ex = [{"company": "Atlassian", "kind": "banned"}]
        v = filters.check(one(V(company="Atlassian", title="ML Intern")), ex)
        self.assertEqual(v["reasons"][0]["code"], "banned")
        self.assertEqual(v["reasons"][0]["text"], "Company is on the do-not-apply list.")

    def test_role_scoped_applied(self):
        ex = [{"company": "Optiver", "title": "Software Engineer Intern", "kind": "applied"}]
        self.assertFalse(filters.check(one(V(company="Optiver")), ex)["ok"])
        other = one(V(company="Optiver", title="Quantitative Research Intern"))
        self.assertTrue(filters.check(other, ex)["ok"])

    def test_pending_has_its_own_reason(self):
        ex = [{"company": "Zipline", "title": "Perception Intern", "kind": "pending",
               "note": "batch 2026-09-24"}]
        v = filters.check(one(V(company="Zipline", title="Perception Intern")), ex)
        self.assertEqual(v["reasons"][0]["code"], "pending")
        self.assertIn("batch 2026-09-24", v["reasons"][0]["text"])

    def test_pluggable_matchers(self):
        # tracker.company_key / tracker.role_sim plug in here in batch.py.
        ex = [{"company": "JPMorgan Chase", "kind": "capped"}]
        lst = one(V(company="JPMorganChase"))
        self.assertTrue(filters.check(lst, ex)["ok"])
        squash = lambda s: s.lower().replace(" ", "")
        self.assertFalse(filters.check(lst, ex, company_key=squash)["ok"])
        ex = [{"company": "Acme", "title": "SWE Intern", "kind": "applied"}]
        loose = lambda a, b: True
        self.assertFalse(filters.check(one(V()), ex, role_match=loose)["ok"])

    def test_company_match_overrides_key_equality(self):
        # tracker.same_company plugs in here: mail says "IMC", the feed says "IMC Trading".
        ex = [{"company": "IMC", "title": "Software Engineer Intern", "kind": "applied"}]
        lst = one(V(company="IMC Trading"))
        self.assertTrue(filters.check(lst, ex)["ok"])
        subset = lambda a, b: set(a.lower().split()) <= set(b.lower().split())
        self.assertFalse(filters.check(lst, ex, company_match=subset)["ok"])
        self.assertTrue(filters.check(one(V(company="Optiver")), ex, company_match=subset)["ok"])

    def test_defense(self):
        for c in ("Anduril", "L3Harris Technologies", "Northrop Grumman", "The Aerospace Corporation",
                  "AeroVironment"):
            self.assertEqual(filters.check(one(V(company=c)))["reasons"][0]["code"],
                             "defense", c)

    def test_clearance_title(self):
        v = filters.check(one(V(title="Software Intern - TS/SCI Clearance Required")))
        self.assertEqual(v["reasons"][0]["code"], "clearance")

    def test_category(self):
        v = filters.check(one(V(category="Hardware")))
        self.assertEqual(v["reasons"][0]["code"], "category")
        rules = dict(filters.DEFAULT_RULES, categories=None)
        self.assertTrue(filters.check(one(V(category="Hardware")), rules=rules)["ok"])


class Fixture(unittest.TestCase):

    def test_real_rows(self):
        with open(FIXTURE, "rb") as f:
            ls = listings.dedupe(listings.parse(f.read()))
        ok, dropped = filters.check_all(ls)
        by = {(d["company"][:9], d["title"][:20]): d for d in ok + dropped}
        opt = by[("Optiver", "Software Engineer In")]
        self.assertTrue(opt["ok"])
        self.assertEqual({l["raw"] for l in opt["locations"]}, {"Chicago, IL", "Austin, TX"})
        self.assertTrue(opt["signals"]["texas"])
        sig = by[("Susquehan", "Quantitative Researc")]
        self.assertTrue(sig["ok"])
        self.assertNotIn("London, UK", [l["raw"] for l in sig["locations"]])
        tiktok = [d for d in dropped if d["company"] == "TikTok"][0]
        self.assertEqual(tiktok["reasons"][0]["code"], "degree")
        dell = [d for d in dropped if d["company"] == "Dell Technologies"][0]
        self.assertEqual(dell["reasons"][0]["code"], "class_standing")


if __name__ == "__main__":
    unittest.main()
