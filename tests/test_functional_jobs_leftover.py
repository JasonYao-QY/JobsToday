# -*- coding: utf-8 -*-
"""What Prepare does with the rows a batch left open: carry them over, return them to the pool, or discard
them (jobs/batch.py LEFTOVER), through batch.py's public functions against a throwaway data folder.

The stories: he reports part of a batch, better postings arrive, and he asks for the next batch three ways.
Carrying over is the old behavior and keeps its own tests in test_functional_jobs_batch. Every company name
here is made up; no network, no key.
"""
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import daily                                                # noqa: E402
import report                                               # noqa: E402
from jobs import batch, state                               # noqa: E402
from tests._jobs import NEW, NOW, JobsHomeTest, posting     # noqa: E402

BODY = ("About the role. You will work with engineers on real systems and ship code that matters to the "
        "business. ") * 5
CITIZENS = "This position requires U.S. citizenship."


def plain(uid, company):
    """A posting that ranks like the others of its kind."""
    return posting(uid, company, "Software Engineer Intern", "New York, NY", NEW)


def better(uid, company):
    """A posting that outranks plain() ones: model-building work in a preferred city."""
    return posting(uid, company, "Machine Learning Engineer Intern - Masters", "Seattle, WA", NEW)


class LeftoverHome(JobsHomeTest):
    """A throwaway home where reports reach a tracker and a daily counter of their own."""

    FEED = [plain("alder", "Alder Works"), plain("birch", "Birch Labs"), plain("cedar", "Cedar Systems")]

    def setUp(self):
        super().setUp()
        for target, name, value in [(report, "APP_DIR", self.home),
                                    (daily, "DAILY_FILE", os.path.join(self.home, "daily.json"))]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def more_postings(self, *rows):
        with open(os.path.join(batch.CACHE_DIR, "simplify.json"), "w", encoding="utf-8") as f:
            json.dump(self.FEED + list(rows), f)

    @staticmethod
    def statuses(conn, batch_id):
        return [r["status"] for r in state.batch_rows(conn, batch_id)]

    def started(self, conn, n=3):
        """The first batch, with row 1 reported. -> (that batch, the companies of rows 2 and 3)"""
        first = self.prepare(conn, n=n)
        batch.report_through(conn, 1)
        return first, [r["company"] for r in first["rows"][1:]]


class ReturnToPool(LeftoverHome):

    def test_open_rows_compete_again_and_only_the_ones_that_still_rank_come_back(self):
        conn = self.conn()
        first, left = self.started(conn)
        self.more_postings(better("fir", "Fir Analytics"), better("gum", "Gum Robotics"))
        out = batch.prepare(conn, n=3, fetch=False, now=NOW, leftover="release")
        self.assertEqual((out["leftover"], out["released"], out["back"], out["carried"], out["discarded"]),
                         ("release", 2, 1, 0, 0))
        self.assertEqual(self.statuses(conn, first["batch_id"]), ["applied", "released", "released"])
        rows = out["rows"]
        # The two better postings outrank both returned rows; one returned row fills the last place.
        self.assertEqual(sorted(r["company"] for r in rows[:2]), ["Fir Analytics", "Gum Robotics"])
        self.assertIn(rows[2]["company"], left)
        self.assertEqual(rows[2]["detail"]["returned_from"], first["batch_id"])
        self.assertTrue(all(r["detail"].get("carried_from") is None for r in rows))
        self.assertEqual([r["detail"]["score"] for r in rows],
                         sorted((r["detail"]["score"] for r in rows), reverse=True))
        # The one that did not fit waits in the pool and says so, and the next batch takes it.
        waiting = next(c for c in left if c != rows[2]["company"])
        why = batch.why_dropped(conn, waiting)[0]
        self.assertEqual(why["status"], "waiting")
        self.assertIn("went back to the pool from batch %d" % first["batch_id"], why["text"])
        self.assertIn("Eligible again", why["text"])
        batch.report_through(conn, 3)
        nxt = batch.prepare(conn, n=3, fetch=False, now=NOW)
        self.assertEqual([r["company"] for r in nxt["rows"]], [waiting])
        self.assertEqual(nxt["rows"][0]["detail"]["returned_from"], first["batch_id"])

    def test_returned_rows_are_filtered_again(self):
        conn = self.conn()
        first, left = self.started(conn)
        state.add_exclusion(conn, left[0], "banned")        # learned after the batch was made
        out = batch.prepare(conn, n=3, fetch=False, now=NOW, leftover="release")
        self.assertEqual(self.companies(out), [left[1]])
        self.assertEqual((out["released"], out["back"]), (2, 1))
        self.assertEqual(batch.why_dropped(conn, left[0])[0]["status"], "excluded")

    def test_a_row_that_was_carried_over_can_still_go_back(self):
        conn = self.conn()
        self.more_postings(plain("dogwood", "Dogwood Data"))
        first, left = self.started(conn)
        second = batch.prepare(conn, n=3, fetch=False, now=NOW)      # carry, as before
        self.assertEqual(second["carried"], 2)
        out = batch.prepare(conn, n=10, fetch=False, now=NOW, leftover="release")
        self.assertEqual(out["released"], 3)
        self.assertEqual(sorted(self.companies(out)), sorted(left + ["Dogwood Data"]))
        self.assertEqual({r["detail"]["returned_from"] for r in out["rows"]}, {second["batch_id"]})

    def test_with_nothing_eligible_left_the_old_batch_still_closes(self):
        conn = self.conn()
        first, left = self.started(conn)
        for company in left:
            state.add_exclusion(conn, company, "banned")
        out = batch.prepare(conn, n=3, fetch=False, now=NOW, leftover="release")
        self.assertEqual((out["created"], out["batch_id"], out["rows"], out["released"]), (False, None, [], 2))
        self.assertIsNone(batch.open_batch(conn))
        self.assertEqual(state.load_summary(conn)["released"], 2)


class Discard(LeftoverHome):

    def test_open_rows_are_retired_for_good(self):
        conn = self.conn()
        self.more_postings(plain("dogwood", "Dogwood Data"))
        first, left = self.started(conn)
        out = batch.prepare(conn, n=3, fetch=False, now=NOW, leftover="discard")
        self.assertEqual((out["discarded"], out["released"], out["carried"]), (2, 0, 0))
        self.assertEqual(self.statuses(conn, first["batch_id"]), ["applied", "skipped", "skipped"])
        self.assertEqual(self.companies(out), ["Dogwood Data"])
        self.assertIn("you skipped it", batch.why_dropped(conn, left[0])[0]["text"])
        batch.report_through(conn, 1)
        self.assertFalse(batch.prepare(conn, n=3, fetch=False, now=NOW)["created"])

    def test_nothing_new_still_empties_the_batch(self):
        conn = self.conn()
        self.started(conn)
        out = batch.prepare(conn, n=3, fetch=False, now=NOW, leftover="discard")
        self.assertEqual((out["created"], out["batch_id"], out["discarded"]), (False, None, 2))
        self.assertIsNone(batch.open_batch(conn))


class Choice(LeftoverHome):

    def test_carry_is_the_default_and_says_so(self):
        conn = self.conn()
        self.more_postings(plain("dogwood", "Dogwood Data"))
        first, left = self.started(conn)
        out = batch.prepare(conn, n=3, fetch=False, now=NOW)
        self.assertEqual(self.companies(out), left + ["Dogwood Data"])
        self.assertEqual((out["leftover"], out["carried"], out["released"], out["back"], out["discarded"]),
                         ("carry", 2, 0, 0, 0))

    def test_an_unknown_choice_is_refused_before_anything_happens(self):
        conn = self.conn()
        first, _ = self.started(conn)
        with self.assertRaises(ValueError):
            batch.prepare(conn, n=3, fetch=False, now=NOW, leftover="keep")
        self.assertEqual(self.statuses(conn, first["batch_id"]), ["applied", "shown", "shown"])

    def test_with_no_open_batch_every_choice_is_a_plain_prepare(self):
        conn = self.conn()
        for choice in batch.LEFTOVER:
            out = batch.prepare(conn, n=1, fetch=False, now=NOW, leftover=choice)
            self.assertEqual((out["released"], out["discarded"], out["carried"]), (0, 0, 0), choice)
            batch.report_through(conn, 1)


class RedAndClosedRows(LeftoverHome):
    """Rows the app knows he cannot apply to follow the same rules whatever he picks."""

    FEED = [posting("acme", "Acme Widgets", "Software Engineer Intern", "Denver, CO", NEW),
            plain("alder", "Alder Works"), plain("birch", "Birch Labs")]

    def fake_fetch(self, url):
        if url == "https://example.test/acme":
            return {"url": url, "text": BODY + "\n" + CITIZENS, "readable": True, "error": None}
        return {"url": url, "text": BODY, "readable": True, "error": None}

    def setUp(self):
        super().setUp()
        conn = self.conn()
        self.first = self.prepare(conn, n=10)
        batch.read_postings(conn, fetch=self.fake_fetch)
        self.pos = {r["company"]: r["position"] for r in self.first["rows"]}
        # Birch's posting has looked closed since yesterday: not long enough to retire it.
        state.set_row_detail(conn, self.first["batch_id"], self.pos["Birch Labs"], "closed",
                             {"state": "closed", "since": "2026-10-02", "checked": "2026-10-03", "how": "test"})
        self.more_postings(plain("cedar", "Cedar Systems"))

    def first_statuses(self, conn):
        return dict(zip([r["company"] for r in state.batch_rows(conn, self.first["batch_id"])],
                        self.statuses(conn, self.first["batch_id"])))

    def test_release_returns_the_red_row_to_the_pool_and_carries_the_closed_one(self):
        # A red row he has not dealt with goes back to the pool at Prepare, whatever he picks (his call,
        # 2026-11-23; from 2026-11-06 it rode along at the bottom until he skipped it). A closed one stays at
        # the bottom in case it reopens.
        conn = self.conn()
        out = batch.prepare(conn, n=10, fetch=False, now=NOW, leftover="release")
        self.assertEqual((out["released"], out["red_released"], out["red_back"]), (1, 1, 1))
        self.assertEqual(self.first_statuses(conn), {"Acme Widgets": "released", "Alder Works": "released",
                                                     "Birch Labs": "carried"})
        self.assertEqual(out["rows"][-1]["company"], "Birch Labs")          # after every new posting
        acme = next(r for r in out["rows"] if r["company"] == "Acme Widgets")
        self.assertEqual(acme["detail"]["returned_from"], self.first["batch_id"])   # it still ranks
        self.assertIsNone(acme["detail"].get("carried_from"))
        batch.read_postings(conn, fetch=self.fake_fetch)                     # its posting, read again
        b = batch.open_batch(conn)
        acme = next(r for r in b["rows"] if r["company"] == "Acme Widgets")
        self.assertEqual((acme["status"], acme["stance"]["stance"], acme["stance"]["blocked"]),
                         ("shown", "red", True))
        self.assertNotIn(acme["position"], b["unreported"])
        self.assertIn("until you skip it or the next Prepare returns it to the pool",
                      batch.why_dropped(conn, "Acme")[0]["text"])

    def test_carry_returns_the_red_row_to_the_pool_too(self):
        conn = self.conn()
        out = batch.prepare(conn, n=10, fetch=False, now=NOW)                # carry, the default
        self.assertEqual((out["carried"], out["released"], out["red_released"], out["red_back"]),
                         (2, 0, 1, 1))
        self.assertEqual(self.first_statuses(conn), {"Acme Widgets": "released", "Alder Works": "carried",
                                                     "Birch Labs": "carried"})
        rows = out["rows"]
        self.assertEqual((rows[0]["company"], rows[-1]["company"]), ("Alder Works", "Birch Labs"))
        acme = next(r for r in rows if r["company"] == "Acme Widgets")
        self.assertEqual(acme["detail"]["returned_from"], self.first["batch_id"])
        self.assertEqual(state.load_summary(conn)["red_released"], 1)

    def test_a_red_row_that_no_longer_ranks_waits_in_the_pool(self):
        conn = self.conn()
        self.more_postings(better("fir", "Fir Analytics"))                   # outranks Acme
        out = batch.prepare(conn, n=2, fetch=False, now=NOW)                 # Alder carried: one place left
        self.assertEqual(self.companies(out), ["Alder Works", "Fir Analytics", "Birch Labs"])
        self.assertEqual((out["red_released"], out["red_back"]), (1, 0))
        why = batch.why_dropped(conn, "Acme")[0]
        self.assertEqual(why["status"], "waiting")
        self.assertIn("went back to the pool from batch %d as not eligible" % self.first["batch_id"],
                      why["text"])
        self.assertIn("comes back and is read again", why["text"])

    def test_a_red_row_that_is_closed_goes_by_the_closed_rule(self):
        conn = self.conn()
        state.set_row_detail(conn, self.first["batch_id"], self.pos["Acme Widgets"], "closed",
                             {"state": "closed", "since": "2026-10-02", "checked": "2026-10-03", "how": "test"})
        out = batch.prepare(conn, n=10, fetch=False, now=NOW)
        self.assertEqual(out["red_released"], 0)
        self.assertEqual(sorted(r["company"] for r in out["rows"][-2:]), ["Acme Widgets", "Birch Labs"])
        acme = next(r for r in out["rows"] if r["company"] == "Acme Widgets")
        self.assertEqual(acme["detail"]["carried_from"], self.first["batch_id"])

    def test_one_he_kept_is_carried_like_any_open_row(self):
        conn = self.conn()
        batch.keep_row(conn, self.pos["Acme Widgets"])
        out = batch.prepare(conn, n=10, fetch=False, now=NOW)
        self.assertEqual(out["red_released"], 0)
        acme = next(r for r in out["rows"] if r["company"] == "Acme Widgets")
        self.assertEqual(acme["detail"]["carried_from"], self.first["batch_id"])
        self.assertIn(acme["position"], batch.open_batch(conn)["unreported"])

    def test_one_he_kept_stays_kept_through_a_release(self):
        conn = self.conn()
        batch.keep_row(conn, self.pos["Acme Widgets"])
        out = batch.prepare(conn, n=10, fetch=False, now=NOW, leftover="release")
        self.assertEqual((out["released"], out["red_released"]), (2, 0))    # Acme (kept) and Alder
        acme = next(r for r in out["rows"] if r["company"] == "Acme Widgets")
        self.assertTrue(acme["detail"]["kept"])
        batch.read_postings(conn, fetch=self.fake_fetch)
        acme = next(r for r in batch.open_batch(conn)["rows"] if r["company"] == "Acme Widgets")
        self.assertEqual((acme["stance"]["stance"], acme["stance"]["blocked"]), ("red", False))
        self.assertIn(acme["position"], batch.open_batch(conn)["unreported"])

    def test_discard_skips_the_open_rows_and_returns_the_red_one_to_the_pool(self):
        # The red row is not one of the rows "N open" counts, so a discard does not take it (2026-11-23).
        conn = self.conn()
        out = batch.prepare(conn, n=10, fetch=False, now=NOW, leftover="discard")
        self.assertEqual((out["discarded"], out["red_released"], out["red_back"]), (2, 1, 1))
        self.assertEqual(self.first_statuses(conn), {"Acme Widgets": "released", "Alder Works": "skipped",
                                                     "Birch Labs": "skipped"})
        self.assertEqual(sorted(self.companies(out)), ["Acme Widgets", "Cedar Systems"])
        self.assertIn("you skipped it", batch.why_dropped(conn, "Alder")[0]["text"])


if __name__ == "__main__":
    unittest.main()
