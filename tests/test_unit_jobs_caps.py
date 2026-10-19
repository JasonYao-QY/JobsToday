# -*- coding: utf-8 -*-
"""Application caps (jobs/caps.py, and how jobs/batch.py applies them): a pool of companies that accepts so
many applications in a period, a rolling window, and permanent company-wide rules.

Today is a parameter everywhere, so these tests ask what the tab says on any day. Companies are invented.
"""
import datetime
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import tracker                                          # noqa: E402
from jobs import batch, caps                            # noqa: E402
from tests._jobs import NEW, JobsHomeTest, epoch, posting   # noqa: E402

D = datetime.date.fromisoformat
SEED = {
    "caps": [
        {"companies": ["Hooli", "Hooli Video"], "limit": 2, "period_start": "2026-01-01",
         "period_end": "2026-12-31", "note": "stated by him"},
        {"companies": ["Initech Exchange"], "limit": 1, "period_start": "2026-08-01", "period_end": "2027-07-31",
         "note": "one per recruitment cycle"},
        {"companies": ["Globex"], "limit": 5, "period_start": "2026-08-01", "period_end": "2026-12-31",
         "known_used": 5, "known_as_of": "2026-10-03", "assumed": True},
        {"companies": ["Massive Dynamic"], "limit": 3, "rolling_days": 30},
        {"companies": [], "limit": 1, "period_start": "2026-01-01", "period_end": "2026-12-31"},   # dropped
    ],
    "permanent": [{"company": "Vandelay Defense", "why": "requires U.S. citizenship"}],
}
APPS = [("Hooli Video", "2026-09-09"), ("Hooli", "2026-09-09"), ("Initech Exchange", "2026-09-19"),
        ("Massive Dynamic", "2026-08-31"), ("Massive Dynamic", "2026-09-09"), ("Massive Dynamic", "2026-09-17")]


def state_on(day, name):
    periodic, _ = caps.parse(SEED)
    return next(s for s in caps.states(periodic, APPS, D(day), tracker.same_company) if s["name"].startswith(name))


class Periodic(unittest.TestCase):

    def test_a_shared_pool_at_its_limit_is_hidden_until_the_period_ends(self):
        got = state_on("2026-10-19", "Hooli")
        self.assertEqual((got["used"], got["limit"], got["hidden"], got["until"], got["reopens"]),
                         (2, 2, True, "2026-12-31", "2027-01-01"))
        self.assertEqual(got["text"], "cap 2/2 until 2026-12-31")
        self.assertFalse(state_on("2027-01-01", "Hooli")["hidden"])

    def test_one_per_cycle_stays_hidden_until_the_cycle_turns(self):
        self.assertTrue(state_on("2027-07-31", "Initech")["hidden"])
        self.assertEqual(state_on("2026-10-19", "Initech")["reopens"], "2027-08-01")
        self.assertFalse(state_on("2027-08-01", "Initech")["hidden"])

    def test_a_known_count_is_a_floor_and_an_assumed_window_says_so(self):
        got = state_on("2026-10-19", "Globex")          # no application on record, but the company said so
        self.assertEqual((got["used"], got["hidden"]), (5, True))
        self.assertTrue(got["text"].endswith("window assumed"))
        self.assertFalse(state_on("2026-10-01", "Globex")["hidden"])     # before the company said it

    def test_a_rolling_window_reopens_when_the_oldest_ages_out(self):
        got = state_on("2026-09-20", "Massive")
        self.assertEqual((got["used"], got["hidden"], got["reopens"]), (3, True, "2026-09-30"))
        self.assertFalse(state_on("2026-09-30", "Massive")["hidden"])     # Aug 31 is out of the window
        self.assertEqual(state_on("2026-10-19", "Massive")["used"], 0)

    def test_malformed_caps_are_dropped_and_permanent_ones_are_found_by_name(self):
        periodic, permanent = caps.parse(SEED)
        self.assertEqual(len(periodic), 4)
        self.assertEqual(caps.permanent_for("Vandelay Defense", permanent, tracker.same_company)["why"],
                         "requires U.S. citizenship")
        self.assertIsNone(caps.permanent_for("Vandelay Industries", permanent, tracker.same_company))
        self.assertEqual(caps.parse(None), ([], []))


class CapsInABatch(JobsHomeTest):
    """The seed's caps through prepare(): which postings are offered on a given day, and the reason the
    search box gives for the rest."""

    FEED = [posting("h1", "Hooli", "Software Engineer Intern", "SF", NEW),
            posting("i1", "Initech Exchange", "Software Engineer Intern", "NYC", NEW),
            posting("v1", "Vandelay Defense", "Software Engineer Intern", "Austin, TX", NEW),
            posting("u1", "Umbrella", "Software Engineer Intern", "Seattle, WA", NEW)]

    def setUp(self):
        super().setUp()
        with open(batch.SEED_PATH, "w", encoding="utf-8") as f:
            json.dump(dict(SEED, taken="2026-10-01", exclusions=[]), f)
        tr = tracker.load(self.home)
        roles = ["Visual Generation Engineer Intern", "Agent Evaluation Engineer Intern", "Market Data Analyst Intern",
                 "Platform Intern", "Compiler Intern", "Graphics Intern"]
        for (company, day), role in zip(APPS, roles):     # distinct roles: separate applications
            tracker.ingest(tr, {"key": "m-%s-%s" % (company, day), "kind": "applied", "date": day,
                                "company": company, "role": role, "subject": "x",
                                "link": "", "account": "", "platform": "", "source": "mail"})
        tracker.save(self.home, tr)

    def offered(self, day):
        conn = self.conn()
        out = batch.prepare(conn, n=20, fetch=False, now=epoch(day))
        return sorted(r["company"] for r in out["rows"] if r["status"] == "shown"), out

    def test_today_the_full_pools_and_the_permanent_rule_keep_their_postings_out(self):
        got, out = self.offered("2026-10-19")
        self.assertEqual(got, ["Umbrella"])
        why = {d["company"]: d["text"] for d in out["dropped"]}
        self.assertIn("cap 2/2 until 2026-12-31", why["Hooli"])
        self.assertIn("cap 1/1 until 2027-07-31", why["Initech Exchange"])
        self.assertIn("requires U.S. citizenship", why["Vandelay Defense"])

    def test_the_pool_comes_back_when_its_period_ends_and_the_cycle_cap_when_the_cycle_turns(self):
        self.assertEqual(self.offered("2027-01-01")[0], ["Hooli", "Umbrella"])
        self.assertNotIn("Initech Exchange", self.offered("2027-07-31")[0])
        self.assertIn("Initech Exchange", self.offered("2027-08-01")[0])

    def test_the_tab_lists_the_caps_and_the_permanent_rule_is_on_the_do_not_apply_list(self):
        self.offered("2026-10-19")
        with mock.patch.object(batch.time, "time", lambda: epoch("2026-10-19")):
            st = batch.status(now=epoch("2026-10-19"))
        hidden = {c["name"]: c["text"] for c in st["caps"] if c["hidden"]}
        self.assertEqual(hidden["Hooli + Hooli Video"], "cap 2/2 until 2026-12-31")
        self.assertIn(("Vandelay Defense", "permanent"), [(b["company"], b["source"]) for b in st["bans"]])


if __name__ == "__main__":
    unittest.main()
