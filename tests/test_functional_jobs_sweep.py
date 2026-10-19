"""The backlog sweep, through jobs/batch.py's public functions against a throwaway data folder.

The cutoff keeps everything posted before it out of every batch. A sweep is the one way back in: a score
floor, set by him, above which a posting from before the cutoff is offered beside the new ones. These
tests pin what it lets in, what it leaves shut, that it runs out by itself, and that the search box tells
the same story as the batch.

No network: the feed is a small file written into the cache, and prepare() is called with fetch=False.
"""
import contextlib
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import batch, state                                    # noqa: E402
from tests._jobs import NEW, NOW, OLD, JobsHomeTest, posting     # noqa: E402


class SweepTest(JobsHomeTest):

    FEED = [
        posting("old-top", "Jane Street", "Software Engineer Intern", "NYC", OLD),          # 5 + 6 + 3 = 14
        posting("old-mid", "Acme Widgets", "Software Engineer Intern", "Denver, CO", OLD),  # 5
        posting("old-phd", "Two Sigma", "Quantitative Researcher Intern", "NYC", OLD, degrees=("PhD",)),
        posting("new-one", "Globex", "Software Engineer Intern", "SF", NEW),                # 5 + 3 + 0.5 = 8.5
    ]

    # ---- what it lets in ----

    def test_without_a_sweep_the_backlog_stays_shut(self):
        out = self.prepare(self.conn())
        self.assertEqual(self.companies(out), ["Globex"])
        self.assertEqual((out["sweep_floor"], out["swept"], out["sweep_left"]), (None, 0, 0))

    def test_a_sweep_offers_backlog_postings_at_or_above_the_floor_ranked_with_the_new_ones(self):
        conn = self.conn()
        batch.set_sweep(conn, 8)
        out = self.prepare(conn)
        self.assertEqual(self.companies(out), ["Jane Street", "Globex"])     # by score: 14, then 8.5
        self.assertEqual((out["sweep_floor"], out["swept"], out["sweep_left"]), (8.0, 1, 0))
        self.assertEqual(out["found"], 2)

    def test_a_swept_row_is_marked_as_backlog_and_a_new_one_is_not(self):
        conn = self.conn()
        batch.set_sweep(conn, 8)
        rows = {r["company"]: r for r in self.prepare(conn)["rows"]}
        self.assertIs(rows["Jane Street"]["detail"].get("backlog"), True)
        self.assertNotIn("backlog", rows["Globex"]["detail"])

    def test_below_the_floor_the_backlog_stays_shut(self):
        conn = self.conn()
        batch.set_sweep(conn, 8)
        self.assertNotIn("Acme Widgets", self.companies(self.prepare(conn)))

    def test_the_floor_is_inclusive(self):
        conn = self.conn()
        batch.set_sweep(conn, 5)                                             # Acme scores exactly 5
        self.assertIn("Acme Widgets", self.companies(self.prepare(conn)))

    def test_a_posting_the_filters_drop_is_not_swept_in_whatever_it_would_score(self):
        conn = self.conn()
        batch.set_sweep(conn, -100)
        self.assertNotIn("Two Sigma", self.companies(self.prepare(conn)))    # tagged PhD only

    def test_a_backlog_posting_he_already_applied_to_is_not_swept_in(self):
        conn = self.conn()
        state.add_exclusion(conn, "Jane Street", "applied", title="Software Engineer Intern")
        batch.set_sweep(conn, 8)
        out = self.prepare(conn)
        self.assertEqual(self.companies(out), ["Globex"])
        self.assertEqual((out["swept"], out["sweep_left"]), (0, 0))

    def test_a_backlog_posting_at_a_closed_company_is_not_swept_in(self):
        conn = self.conn()
        state.add_exclusion(conn, "Jane Street", "capped")                   # no title: the whole company
        batch.set_sweep(conn, 8)
        self.assertEqual(self.companies(self.prepare(conn)), ["Globex"])

    # ---- it runs out by itself ----

    def test_a_swept_row_is_retired_by_being_shown(self):
        conn = self.conn()
        batch.set_sweep(conn, 8)
        self.prepare(conn)
        batch.close_batch(conn)
        again = self.prepare(conn)
        self.assertFalse(again["created"])
        self.assertEqual((again["found"], again["swept"], again["sweep_left"]), (0, 0, 0))

    def test_what_did_not_fit_is_counted_as_left_and_comes_in_the_next_batch(self):
        conn = self.conn()
        batch.set_sweep(conn, 5)
        first = self.prepare(conn, n=1)
        self.assertEqual(self.companies(first), ["Jane Street"])
        self.assertEqual((first["swept"], first["sweep_left"]), (1, 1))      # Acme is still waiting
        batch.close_batch(conn)
        second = self.prepare(conn, n=5)
        self.assertEqual(self.companies(second), ["Globex", "Acme Widgets"])
        self.assertEqual((second["swept"], second["sweep_left"]), (1, 0))

    def test_an_unreported_swept_row_carries_over_with_its_mark(self):
        conn = self.conn()
        batch.set_sweep(conn, 8)
        self.prepare(conn, n=1)                                              # Jane Street, left unreported
        nxt = self.prepare(conn, n=5)
        first = nxt["rows"][0]
        self.assertEqual(first["company"], "Jane Street")
        self.assertIs(first["detail"].get("backlog"), True)
        self.assertIsNotNone(first["detail"].get("carried_from"))

    # ---- the setting ----

    def test_the_floor_is_stored_and_reported_by_status(self):
        conn = self.conn()
        self.assertIsNone(batch.status(now=NOW)["sweep_floor"])
        self.assertEqual(batch.set_sweep(conn, "8.5"), {"sweep_floor": 8.5})
        self.assertEqual(batch.status(now=NOW)["sweep_floor"], 8.5)
        with contextlib.closing(batch.connect()) as other:                   # it is on disk, not on the connection
            self.assertEqual(state.sweep_floor(other), 8.5)

    def test_an_empty_floor_turns_the_sweep_off(self):
        conn = self.conn()
        batch.set_sweep(conn, 8)
        for off in ("", "   ", None):
            batch.set_sweep(conn, 8)
            self.assertEqual(batch.set_sweep(conn, off), {"sweep_floor": None})
        self.assertEqual(self.companies(self.prepare(conn)), ["Globex"])

    def test_a_floor_that_is_not_a_number_is_refused_and_changes_nothing(self):
        conn = self.conn()
        batch.set_sweep(conn, 8)
        for bad in ("high", "nan", "inf", [], {}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    batch.set_sweep(conn, bad)
                self.assertEqual(state.sweep_floor(conn), 8.0)

    def test_setting_a_floor_leaves_the_open_batch_alone(self):
        conn = self.conn()
        before = self.prepare(conn)
        batch.set_sweep(conn, 8)
        self.assertEqual([r["company"] for r in batch.open_batch(conn)["rows"]], self.companies(before))

    def test_the_cutoff_itself_does_not_move(self):
        conn = self.conn()
        self.prepare(conn)
        was = state.watermark(conn)
        batch.set_sweep(conn, 8)
        self.prepare(conn)
        self.assertEqual(state.watermark(conn), was)

    # ---- the search box tells the same story ----

    def why(self, conn, company):
        return {a["title"]: a for a in batch.why_dropped(conn, company)}["Software Engineer Intern"]

    def test_why_without_a_sweep_calls_an_old_posting_backlog(self):
        conn = self.conn()
        self.prepare(conn)
        a = self.why(conn, "Jane Street")
        self.assertEqual(a["status"], "backlog")
        self.assertNotIn("floor", a["text"])

    def test_why_with_a_sweep_says_which_side_of_the_floor_a_posting_is_on(self):
        conn = self.conn()
        self.prepare(conn, n=1)                                              # only Globex is shown
        batch.close_batch(conn)
        batch.set_sweep(conn, 8)
        above, below = self.why(conn, "Jane Street"), self.why(conn, "Acme Widgets")
        self.assertEqual(above["status"], "waiting")
        self.assertIn("backlog sweep", above["text"])
        self.assertIn("number 1 of 1", above["text"])
        self.assertEqual(below["status"], "backlog")
        self.assertIn("scores 5, below the backlog sweep's floor of 8", below["text"])

    # ---- the two halves of "not shown yet" ----

    def test_new_and_backlog_split_the_unshown_listings_with_no_overlap(self):
        conn = self.conn()
        self.prepare(conn, n=1)                                              # syncs the feed; shows Globex
        from jobs import listings
        every = listings.load(batch.CACHE_DIR, company_key=batch._company_key)
        new = {x["company"] for x in state.new_since(conn, every)}
        old = {x["company"] for x in state.backlog(conn, every)}
        self.assertEqual(new, set())                                         # Globex was the only new one
        self.assertEqual(old, {"Jane Street", "Acme Widgets", "Two Sigma"})
        self.assertEqual(new & old, set())


if __name__ == "__main__":
    unittest.main()
