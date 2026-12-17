"""jobs/listings.py against saved slices of the real feeds.

simplify_slice.json is 18 real rows taken from SimplifyJobs on 2026-10-01,
chosen for the shapes that broke the first top-20 attempt (duplicate-title
rows, multi-city rows with non-US cities) plus two malformed rows.
speedyapply_slice.md is Speedyapply's 2027 AI internships README of
2026-11-06 cut to 13 real rows across its three tables, plus three made-up
rows for shapes that day's list did not have (a pipe inside a title, a req
listed twice, a row with a cell missing). No network.
"""

import datetime
import io
import json
import os
import shutil
import tempfile
import unittest
import urllib.error

from jobs import listings

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "simplify_slice.json")
SA_FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "speedyapply_slice.md")
ASOF = 1793990000                   # 2026-11-06 18:33 UTC: what the slice's ages count back from


def _raw():
    with open(FIXTURE, "rb") as f:
        return f.read()


def _sa_raw():
    with open(SA_FIXTURE, "rb") as f:
        return f.read()


class NormalizeLocation(unittest.TestCase):

    def check(self, raw, **want):
        got = listings.normalize_location(raw)
        for k, v in want.items():
            self.assertEqual(got[k], v, "%r: %s" % (raw, k))

    def test_simplify_shorthand(self):
        self.check("SF", city="San Francisco", state="CA", us=True, metro="bay_area")
        self.check("NYC", city="New York", state="NY", us=True, metro="nyc")
        self.check("South SF", city="South San Francisco", metro="bay_area")
        self.check("LA", city="Los Angeles", state="CA", us=True, metro=None)

    def test_city_state(self):
        self.check("Chicago, IL", us=True, metro="chicago")
        self.check("Austin, TX", state="TX", us=True, metro=None)
        self.check("Bellevue, WA", metro="seattle")

    def test_washington_the_state_is_not_dc(self):
        self.check("Washington", state="WA", city=None, us=True)
        self.check("Washington, DC", state="DC", us=True)

    def test_state_only(self):
        self.check("Texas", state="TX", us=True, city=None)

    def test_neighbourhood_resolves_through_borough(self):
        self.check("Long Island City, Queens, NY", city="Long Island City",
                   state="NY", metro="nyc")
        self.check("Long Island, New York", state="NY", us=True)

    def test_remote(self):
        self.check("Remote in USA", remote=True, us=True)
        self.check("Remote in UK", remote=True, us=False)

    def test_foreign(self):
        self.check("London, UK", us=False, country="UK")
        self.check("Toronto, ON, Canada", us=False, state="ON", country="Canada")
        self.check("Dubai - United Arab Emirates", us=False, city="Dubai")
        self.check("Canada", us=False)
        self.check("Melbourn, Royston, UK", us=False)

    def test_newark_is_two_places(self):
        self.check("Newark, NJ", metro="nyc")
        self.check("Newark, CA", metro="bay_area")

    def test_unplaceable_is_unknown_not_foreign(self):
        self.check("Springfield", us=None, city="Springfield")

    def test_garbage(self):
        for raw in (None, "", "   ", 7):
            self.assertIsNone(listings.normalize_location(raw)["us"])


class Parse(unittest.TestCase):

    def test_fixture(self):
        vs = listings.parse(_raw())
        self.assertEqual(len(vs), 18)        # two malformed rows skipped
        v = vs[0]
        self.assertEqual(v["source"], "simplify")
        self.assertTrue(v["id"].startswith("simplify:"))
        self.assertEqual(v["company"], "Optiver")
        self.assertEqual(v["posted_date"][:4], "2026")

    def test_category_spelling_is_unified(self):
        cats = {v["category"] for v in listings.parse(_raw())}
        self.assertNotIn("Software Engineering", cats)
        self.assertIn("Software", cats)

    def test_flags(self):
        vs = {v["company"]: v for v in listings.parse(_raw())}
        self.assertFalse(vs["Confluent"]["active"])
        self.assertFalse(vs["Geneva Trading"]["visible"])

    def test_malformed_input_is_empty_not_an_error(self):
        for raw in (b"", b"{", b"{}", b"\xff\xfe", "null", None, 3):
            self.assertEqual(listings.parse(raw), [])

    def test_unknown_format(self):
        self.assertEqual(listings.parse(_raw(), fmt="nope"), [])


class Dedupe(unittest.TestCase):

    def setUp(self):
        self.vs = listings.parse(_raw())

    def by(self, ls, company, title):
        hits = [x for x in ls if x["company"].startswith(company) and x["title"] == title]
        self.assertEqual(len(hits), 1, (company, title))
        return hits[0]

    def test_city_rows_merge_and_keep_their_own_links(self):
        ls = listings.dedupe(self.vs)
        opt = self.by(ls, "Optiver", "Software Engineer Intern")
        self.assertEqual(len(opt["variants"]), 3)
        raws = [l["raw"] for l in opt["locations"]]
        self.assertEqual(raws, ["Chicago, IL", "Austin, TX", "London, UK"])
        # Each city keeps the apply link of the row it came from: picking
        # Chicago must not hand back the London req.
        urls = {l["raw"]: l["url"] for l in opt["locations"]}
        self.assertIn("8604760002", urls["Chicago, IL"])
        self.assertIn("8713435002", urls["London, UK"])

    def test_repeated_cities_collapse(self):
        ls = listings.dedupe(self.vs)
        sig = self.by(ls, "Susquehanna", "Quantitative Research Intern")
        self.assertEqual(len(sig["variants"]), 4)
        raws = [l["raw"] for l in sig["locations"]]
        self.assertEqual(len(raws), len(set(raws)))
        self.assertEqual(set(raws), {"Ardmore, PA", "Philadelphia, PA", "NYC", "London, UK"})

    def test_variants_keep_their_own_degree_tags(self):
        # SIG tags one Philadelphia/NYC row PhD-only and another Master's.
        # filters.py has to judge variants, not the merged union.
        ls = listings.dedupe(self.vs)
        sig = self.by(ls, "Susquehanna", "Quantitative Research Intern")
        tags = sorted(tuple(v["degrees"]) for v in sig["variants"])
        self.assertIn(("PhD",), tags)
        self.assertIn(("Master's",), tags)

    def test_exact_duplicates_merge(self):
        ls = listings.dedupe(self.vs)
        sf = self.by(ls, "Salesforce", "Software Engineer Intern")
        self.assertEqual(len(sf["variants"]), 2)
        self.assertEqual(sf["first_posted"], min(v["posted"] for v in sf["variants"]))

    def test_dead_rows_are_dropped_before_merging(self):
        ls = listings.dedupe(self.vs)
        names = {x["company"] for x in ls}
        self.assertNotIn("Confluent", names)        # inactive
        self.assertNotIn("Geneva Trading", names)   # invisible
        everything = listings.dedupe(self.vs, live_only=False)
        self.assertIn("Confluent", {x["company"] for x in everything})

    def test_company_key_is_pluggable(self):
        a = dict(self.vs[0], company="JPMorganChase", id="simplify:a")
        b = dict(self.vs[0], company="JPMorgan Chase", id="simplify:b")
        self.assertEqual(len(listings.dedupe([a, b])), 2)
        squash = lambda s: s.lower().replace(" ", "")
        self.assertEqual(len(listings.dedupe([a, b], company_key=squash)), 1)

    def test_title_punctuation_and_case(self):
        a = dict(self.vs[0], title="Software Engineer Intern – Summer", id="simplify:a")
        b = dict(self.vs[0], title="software engineer intern - summer", id="simplify:b")
        self.assertEqual(len(listings.dedupe([a, b])), 1)


class _Resp(object):
    def __init__(self, body, status=200, etag=None):
        self._b, self.status = body, status
        self.headers = {"ETag": etag} if etag else {}

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FetchAndCache(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.calls = []

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def opener(self, *responses):
        it = iter(responses)

        def _open(req, timeout=None):
            self.calls.append(dict(req.header_items()))
            r = next(it)
            if isinstance(r, Exception):
                raise r
            return r
        return _open

    def test_fetch_then_load(self):
        out = listings.fetch("simplify", self.dir,
                             opener=self.opener(_Resp(_raw(), etag='"v1"')))
        self.assertTrue(out["changed"])
        self.assertEqual(len(listings.load_cached("simplify", self.dir)), 18)
        # 12 live rows; Optiver x3, SIG x4 and Salesforce x2 each collapse.
        self.assertEqual(len(listings.load(self.dir)), 6)

    def test_etag_is_sent_and_304_keeps_the_cache(self):
        listings.fetch("simplify", self.dir,
                       opener=self.opener(_Resp(_raw(), etag='"v1"')))
        not_modified = urllib.error.HTTPError("u", 304, "Not Modified", {}, io.BytesIO())
        out = listings.fetch("simplify", self.dir, opener=self.opener(not_modified))
        self.assertFalse(out["changed"])
        self.assertEqual(self.calls[-1].get("If-none-match"), '"v1"')
        self.assertEqual(len(listings.load_cached("simplify", self.dir)), 18)

    def test_a_bad_download_never_replaces_a_good_cache(self):
        listings.fetch("simplify", self.dir, opener=self.opener(_Resp(_raw())))
        with self.assertRaises(ValueError):
            listings.fetch("simplify", self.dir,
                           opener=self.opener(_Resp(b"<html>rate limited</html>")))
        self.assertEqual(len(listings.load_cached("simplify", self.dir)), 18)

    def test_network_errors_propagate_and_leave_cache(self):
        listings.fetch("simplify", self.dir, opener=self.opener(_Resp(_raw())))
        with self.assertRaises(urllib.error.URLError):
            listings.fetch("simplify", self.dir,
                           opener=self.opener(urllib.error.URLError("offline")))
        self.assertEqual(len(listings.load_cached("simplify", self.dir)), 18)
        self.assertEqual([n for n in os.listdir(self.dir) if n.startswith(".tmp")], [])

    def test_no_cache_is_empty(self):
        self.assertEqual(listings.load_cached("simplify", self.dir), [])
        self.assertEqual(listings.load(self.dir), [])


class SpeedyapplyParse(unittest.TestCase):
    """The README's three US internship tables -> variants in the shape SimplifyJobs's rows take."""

    def setUp(self):
        self.vs = listings.parse(_sa_raw(), "speedyapply-md", asof=ASOF)
        self.by = {v["company"] + " | " + v["title"]: v for v in self.vs}

    def find(self, company, words):
        return next(v for v in self.vs if v["company"] == company and words in v["title"])

    def test_every_table_is_read_with_its_own_columns(self):
        self.assertEqual(len(self.vs), 14)
        self.assertEqual(sum(v["category"] == "Quant" for v in self.vs), 3)
        self.assertEqual({v["category"] for v in self.vs}, {"Quant", "AI/ML/Data"})
        toyota = self.find("Toyota Research Institute", "Human Language")   # the Other table: no Salary
        self.assertEqual(toyota["url"], "https://jobs.lever.co/tri/d4184c04-b963-489a-9a0b-91bc57d6267e")
        self.assertEqual(toyota["locations"][0]["raw"], "Los Altos, CA")
        self.assertTrue(all(v["source"] == "speedyapply" and v["active"] and v["visible"] for v in self.vs))

    def test_the_age_counts_back_from_the_download(self):
        toyota = self.find("Toyota Research Institute", "Human Language")
        self.assertEqual((toyota["posted"], toyota["posted_date"]), (ASOF, "2026-11-06"))
        pony = self.find("Pony.ai", "Deep Learning")
        self.assertEqual(ASOF - pony["posted"], 106 * 86400)

    def test_more_cities_than_it_names_keeps_the_one_it_names(self):
        meta = self.find("Meta", "Spatial Reasoning")
        self.assertEqual([l["raw"] for l in meta["locations"]], ["Redmond, WA"])
        self.assertIs(meta["locations"][0]["us"], True)
        amgen = self.find("Amgen", "Grad Intern")
        self.assertTrue(amgen["locations"][0]["remote"] and amgen["locations"][0]["us"])

    def test_the_term_comes_from_the_title_or_is_assumed_and_says_so(self):
        self.assertEqual((self.find("ABB", "ERP")["terms"], self.find("ABB", "ERP")["terms_assumed"]),
                         (["Summer 2027"], False))
        bose = self.find("Bose", "Spring 2027")
        self.assertEqual((bose["terms"], bose["terms_assumed"]), (["Spring 2027"], False))
        toyota = self.find("Toyota Research Institute", "Human Language")
        self.assertEqual((toyota["terms"], toyota["terms_assumed"]), (["Summer 2027"], True))
        cases = {"ML Intern - Spring/Summer 2027": (["Spring 2027", "Summer 2027"], False),
                 "Summer Intern - Applied AI": (["Summer 2027"], True),
                 "AI Intern 2026": (["Summer 2026"], True),
                 "Fall 2026 Co-op - Data": (["Fall 2026"], False),
                 "Autumn 2026 AI Intern": (["Fall 2026"], False)}
        for title, want in cases.items():
            self.assertEqual(listings._sa_terms(title), want, title)

    def test_a_phd_title_is_tagged_the_way_simplify_tags_it(self):
        self.assertEqual(self.find("Meta", "Foundation Model")["degrees"], ["PhD"])
        self.assertEqual(self.find("Microsoft", "PhD Internship")["degrees"], ["PhD"])
        self.assertEqual(self.find("NVIDIA", "Deep Learning")["degrees"], [])
        self.assertEqual(listings._sa_degrees("Strategy Intern - MBA"), ["MBA"])

    def test_one_req_listed_twice_is_one_row_and_a_broken_row_is_skipped(self):
        self.assertEqual(len({v["id"] for v in self.vs}), len(self.vs))
        self.assertFalse(any(v["company"] == "Broken Row Inc" for v in self.vs))

    def test_a_pipe_inside_a_cell_stays_in_the_cell(self):
        self.assertEqual(self.find("Pipeline Labs", "Ranking")["title"], "ML Intern | Ranking & Search")

    def test_the_id_is_the_req_not_its_tracking(self):
        row = ('<!-- TABLE_START -->\n| Company | Position | Location | Posting | Age |\n|---|---|---|---|---|\n'
               '| <a href="x"><strong>Acme</strong></a> | AI Intern | Austin, TX | <a href="%s">A</a> | 1d |\n'
               '<!-- TABLE_END -->')
        a = listings.parse(row % "https://jobs.acme.com/12?utm_source=speedyapply", "speedyapply-md", asof=ASOF)
        b = listings.parse(row % "https://jobs.acme.com/12/?utm_medium=x&ref=y", "speedyapply-md", asof=ASOF)
        self.assertEqual(a[0]["id"], b[0]["id"])

    def test_garbage_is_empty(self):
        for raw in (b"", b"# no tables here", _raw(), None, b"\xff\xfe"):
            self.assertEqual(listings.parse(raw, "speedyapply-md"), [], raw[:20] if raw else raw)


class LinkKey(unittest.TestCase):

    def test_two_feeds_links_for_one_req_compare_equal(self):
        k = listings.link_key
        self.assertEqual(k("https://www.optiver.com/join-us/jobs/86/?gh_jid=86&utm_source=Simplify&ref=Simplify"),
                         k("https://optiver.com/join-us/jobs/86?gh_jid=86"))
        self.assertEqual(k("https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite/job/X_JR1"),
                         k("https://nvidia.wd5.myworkdayjobs.com/nvidiaexternalcareersite/job/X_JR1#top"))

    def test_two_reqs_on_one_site_do_not(self):
        k = listings.link_key
        self.assertNotEqual(k("https://acme.com/careers?gh_jid=1"), k("https://acme.com/careers?gh_jid=2"))
        self.assertNotEqual(k("https://jobs.lever.co/tri/a"), k("https://jobs.lever.co/tri/b"))
        self.assertEqual(k(""), "")
        self.assertEqual(k(None), "")


def _simplify_row(uid, company, title, url, city="Santa Clara, CA"):
    return {"id": uid, "company_name": company, "title": title, "category": "AI/ML/Data", "url": url,
            "locations": [city], "terms": ["Summer 2027"], "degrees": ["Master's"], "active": True,
            "is_visible": True, "date_posted": ASOF - 3 * 86400, "date_updated": ASOF - 3 * 86400,
            "sponsorship": "Other"}


class TwoFeeds(FetchAndCache):

    def write(self, feed, data, fetched_at=None):
        path = os.path.join(self.dir, listings.FEEDS[feed].get("file") or feed + ".json")
        with open(path, "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))
        if fetched_at:
            with open(path + ".meta.json", "w", encoding="utf-8") as f:
                json.dump({"fetched_at": fetched_at}, f)

    def test_speedyapply_is_fetched_cached_and_refused_when_it_does_not_parse(self):
        out = listings.fetch("speedyapply", self.dir, opener=self.opener(_Resp(_sa_raw(), etag='"s1"')))
        self.assertTrue(out["changed"])
        self.assertTrue(out["path"].endswith("speedyapply.md"))
        self.assertTrue(listings.cache_info("speedyapply", self.dir)["cached"])
        self.assertEqual(len(listings.load_cached("speedyapply", self.dir)), 14)
        with self.assertRaises(ValueError):
            listings.fetch("speedyapply", self.dir, opener=self.opener(_Resp(b"<html>rate limited</html>")))
        self.assertEqual(len(listings.load_cached("speedyapply", self.dir)), 14)

    def test_the_ages_count_back_from_when_the_list_was_downloaded(self):
        stamp = datetime.datetime.fromtimestamp(ASOF, datetime.timezone.utc).isoformat()
        self.write("speedyapply", _sa_raw().decode("utf-8"), fetched_at=stamp)
        toyota = next(v for v in listings.load_cached("speedyapply", self.dir) if "Human Language" in v["title"])
        self.assertEqual(toyota["posted"], ASOF)

    def test_a_req_both_list_is_shown_once_with_simplifys_row(self):
        sa = listings.parse(_sa_raw(), "speedyapply-md", asof=ASOF)
        toyota = next(v for v in sa if "Human Language" in v["title"])
        nvidia = next(v for v in sa if v["company"] == "NVIDIA")
        self.write("speedyapply", _sa_raw().decode("utf-8"))
        self.write("simplify", [
            # Same req as Speedyapply's Toyota row: the same link with tracking on it, a shorter title.
            _simplify_row("t1", "Toyota Research Institute (TRI)", "Human-Centered AI Research Intern",
                          toyota["url"] + "?utm_source=Simplify&ref=Simplify", "Los Altos, CA"),
            # Same company and title as Speedyapply's NVIDIA row, another req (another link): a second variant.
            _simplify_row("n1", "NVIDIA", nvidia["title"], "https://nvidia.example/JR9")])
        ls = listings.load(self.dir)
        toy = [x for x in ls if "Toyota" in x["company"]]
        self.assertEqual([(x["company"], x["title"]) for x in toy],
                         [("Toyota Research Institute (TRI)", "Human-Centered AI Research Intern")])
        self.assertEqual([v["source"] for v in toy[0]["variants"]], ["simplify"])
        nv = [x for x in ls if x["company"] == "NVIDIA"]
        self.assertEqual(len(nv), 1)
        self.assertEqual(sorted(v["source"] for v in nv[0]["variants"]), ["simplify", "speedyapply"])
        self.assertTrue(any(x["company"] == "Pony.ai" for x in ls))                 # only on Speedyapply
        self.assertEqual(len(ls), 1 + 1 + 12)          # Toyota, NVIDIA, and the 12 other Speedyapply rows


if __name__ == "__main__":
    unittest.main()
