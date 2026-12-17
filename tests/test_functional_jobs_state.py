"""jobs/state.py: the seen watermark, batches, exclusions, verdict cache."""

import contextlib
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest

from jobs import state

DAY = 86400
T0 = 1790000000            # 2026-09-21, an arbitrary "upstream post" time


def L(key, *variants):
    """A listing with variants given as (id, posted)."""
    company, title = key.split("|")
    return {"key": key, "company": company, "title": title,
            "variants": [{"id": i, "company": company, "title": title, "posted": p}
                         for i, p in variants]}


class Base(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "jobs", "jobs.db")
        self.db = state.open_db(self.path)

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.dir, ignore_errors=True)


class Schema(Base):

    def test_wal_and_reopen(self):
        self.assertEqual(self.db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        self.db.close()
        self.db = state.open_db(self.path)
        self.assertEqual(state.watermark(self.db), 0)

    def test_newer_schema_refuses(self):
        self.db.execute("UPDATE meta SET v='99' WHERE k='schema'")
        self.db.close()
        with self.assertRaises(RuntimeError):
            state.open_db(self.path)
        self.db = sqlite3.connect(":memory:")


    def test_a_schema_1_database_is_upgraded_once_and_keeps_every_row(self):
        """Code from before 'released' wrote this database. Opening it with this code rebuilds `shown` so
        the new status is allowed, keeps every row exactly as it was, and leaves later opens nothing to do."""
        self.db.close()
        os.remove(self.path)
        v1 = state._SCHEMA.replace(", 'released'", "")
        self.assertNotEqual(v1, state._SCHEMA)
        old = sqlite3.connect(self.path, isolation_level=None)
        old.execute("PRAGMA journal_mode=WAL")
        old.executescript(v1)
        old.execute("INSERT INTO meta(k, v) VALUES ('schema', '1')")
        old.execute("INSERT INTO batches(created_at, requested, since) VALUES (?, 2, 0)", (T0,))
        for pos, status in ((1, "applied"), (2, "shown")):
            old.execute("INSERT INTO shown(batch_id, position, listing_key, variant_id, company, title, detail,"
                        " status) VALUES (1, ?, ?, ?, 'Alder Works', 'Software Engineer Intern', ?, ?)",
                        (pos, "k%d" % pos, "v%d" % pos, json.dumps({"score": 9}), status))
        with self.assertRaises(sqlite3.IntegrityError):
            old.execute("UPDATE shown SET status='released' WHERE position=2")
        before = old.execute("SELECT * FROM shown ORDER BY position").fetchall()
        old.close()

        self.db = state.open_db(self.path)
        self.assertEqual(self.db.execute("SELECT v FROM meta WHERE k='schema'").fetchone()[0],
                         str(state.SCHEMA_VERSION))
        self.assertEqual([tuple(r) for r in self.db.execute("SELECT * FROM shown ORDER BY position")], before)
        state.mark(self.db, 1, [2], "released")
        self.assertEqual([r["status"] for r in state.batch_rows(self.db, 1)], ["applied", "released"])
        self.assertIsNotNone(self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='index' AND name='shown_listing'").fetchone())
        self.assertEqual(self.db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        with self.assertRaises(sqlite3.IntegrityError):              # the foreign key survived the rebuild
            self.db.execute("INSERT INTO shown(batch_id, position, listing_key, variant_id, company, title)"
                            " VALUES (7, 1, 'k', 'v', 'c', 't')")
        self.db.close()
        stamp = os.stat(self.path).st_mtime_ns
        for _ in range(3):
            state.open_db(self.path).close()
        self.assertEqual(os.stat(self.path).st_mtime_ns, stamp)
        self.db = state.open_db(self.path)


class Watermark(Base):

    def test_first_sync_dates_from_upstream_not_now(self):
        old = L("acme|swe", ("a1", T0 - 60 * DAY))
        recent = L("beta|swe", ("b1", T0 - DAY))
        state.sync_seen(self.db, [old, recent], now=T0)
        state.set_watermark(self.db, T0 - 7 * DAY)   # "I screened up to a week ago"
        fresh = state.new_since(self.db, [old, recent])
        self.assertEqual([x["key"] for x in fresh], ["beta|swe"])

    def test_later_syncs_date_from_now(self):
        state.sync_seen(self.db, [L("acme|swe", ("a1", T0))], now=T0)
        state.set_watermark(self.db, T0 + DAY)
        # Posted long ago upstream, but we only just met it: it is new to him.
        late = L("gamma|swe", ("g1", T0 - 90 * DAY))
        n = state.sync_seen(self.db, [L("acme|swe", ("a1", T0)), late], now=T0 + 2 * DAY)
        self.assertEqual(n, 1)
        self.assertEqual([x["key"] for x in state.new_since(self.db, [late])], ["gamma|swe"])

    def test_first_seen_never_moves(self):
        state.sync_seen(self.db, [L("acme|swe", ("a1", T0))], now=T0)
        state.sync_seen(self.db, [L("acme|swe", ("a1", T0))], now=T0 + 5 * DAY)
        row = self.db.execute("SELECT first_seen, last_seen FROM variants").fetchone()
        self.assertEqual((row[0], row[1]), (T0, T0 + 5 * DAY))

    def test_new_city_row_makes_an_old_listing_new_again(self):
        state.sync_seen(self.db, [L("opt|swe", ("chi", T0))], now=T0)
        state.set_watermark(self.db, T0 + DAY)
        both = L("opt|swe", ("chi", T0), ("nyc", T0 + 2 * DAY))
        state.sync_seen(self.db, [both], now=T0 + 2 * DAY)
        self.assertEqual(len(state.new_since(self.db, [both])), 1)

    def test_shown_is_never_new_again(self):
        x = L("acme|swe", ("a1", T0))
        state.sync_seen(self.db, [x], now=T0)
        state.create_batch(self.db, [row(x)], requested=20, now=T0 + 1)
        state.sync_seen(self.db, [L("acme|swe", ("a1", T0), ("a2", T0))], now=T0 + DAY)
        self.assertEqual(state.new_since(self.db, [x], since=0), [])


class FeedsAddedLater(Base):
    """A feed added after the first sync (Speedyapply, 2026-11-06) must not arrive all at once as new: its
    first sync is dated by post date, like the very first one, and a posting another feed already lists is
    not made new by a second list naming it."""

    def first(self, key):
        return self.db.execute("SELECT MIN(first_seen) FROM variants WHERE listing_key=?", (key,)).fetchone()[0]

    def test_its_backlog_stays_behind_the_cutoff_and_its_recent_postings_are_new(self):
        state.sync_seen(self.db, [L("acme|swe", ("simplify:a1", T0))], now=T0)
        state.set_watermark(self.db, T0 + DAY)
        old = L("beta|ml", ("speedyapply:b1", T0 - 30 * DAY))
        recent = L("gamma|ml", ("speedyapply:g1", T0 + 5 * DAY))
        state.sync_seen(self.db, [old, recent], now=T0 + 10 * DAY)
        self.assertEqual([x["key"] for x in state.new_since(self.db, [old, recent])], ["gamma|ml"])

    def test_a_second_list_naming_a_known_posting_does_not_make_it_new(self):
        known = L("acme|swe", ("simplify:a1", T0))
        state.sync_seen(self.db, [known], now=T0)
        state.set_watermark(self.db, T0 + DAY)
        both = L("acme|swe", ("simplify:a1", T0), ("speedyapply:a2", T0 + 9 * DAY))
        state.sync_seen(self.db, [both], now=T0 + 10 * DAY)
        self.assertEqual(state.new_since(self.db, [both]), [])
        self.assertEqual(self.first("acme|swe"), T0)
        # A req it adds there later is another req, so it is new, the way a new city row of the first feed is.
        later = L("acme|swe", ("simplify:a1", T0), ("speedyapply:a2", T0), ("speedyapply:a3", T0 + 20 * DAY))
        state.sync_seen(self.db, [later], now=T0 + 20 * DAY)
        self.assertEqual([x["key"] for x in state.new_since(self.db, [later])], ["acme|swe"])

    def test_after_its_first_sync_it_dates_from_now_like_the_first_feed(self):
        state.sync_seen(self.db, [L("acme|swe", ("simplify:a1", T0))], now=T0)
        state.sync_seen(self.db, [L("beta|ml", ("speedyapply:b1", T0))], now=T0 + DAY)
        state.set_watermark(self.db, T0 + 2 * DAY)
        late = L("delta|ml", ("speedyapply:d1", T0 - 90 * DAY))    # posted long ago, only just met
        state.sync_seen(self.db, [late], now=T0 + 3 * DAY)
        self.assertEqual([x["key"] for x in state.new_since(self.db, [late])], ["delta|ml"])

    def test_a_database_from_before_had_met_simplify_already(self):
        state.sync_seen(self.db, [L("acme|swe", ("simplify:a1", T0))], now=T0)
        self.db.execute("DELETE FROM meta WHERE k='synced_feeds'")             # as written before this change
        state.set_watermark(self.db, T0 + DAY)
        late = L("omega|swe", ("simplify:o1", T0 - 90 * DAY))
        state.sync_seen(self.db, [late], now=T0 + 2 * DAY)
        self.assertEqual([x["key"] for x in state.new_since(self.db, [late])], ["omega|swe"])
        self.assertEqual(json.loads(self.db.execute("SELECT v FROM meta WHERE k='synced_feeds'").fetchone()[0]),
                         ["simplify"])


def row(x, city="NYC"):
    v = x["variants"][0]
    return {"listing_key": x["key"], "variant_id": v["id"], "company": x["company"],
            "title": x["title"], "city": city, "url": "https://x/" + v["id"],
            "resume": "SWE", "detail": {"score": 1.0}}


class Batches(Base):

    def test_create_numbers_from_one_and_leaves_the_cutoff_alone(self):
        state.set_watermark(self.db, T0 - DAY)
        xs = [L("a|swe", ("a1", T0)), L("b|swe", ("b1", T0)), L("c|swe", ("c1", T0))]
        bid = state.create_batch(self.db, [row(x) for x in xs], requested=20, now=T0 + 5)
        self.assertEqual(state.watermark(self.db), T0 - DAY)      # not advanced
        rows = state.batch_rows(self.db, bid)
        self.assertEqual([r["position"] for r in rows], [1, 2, 3])
        self.assertEqual(rows[0]["detail"], {"score": 1.0})
        self.assertEqual(state.last_batch(self.db)["since"], T0 - DAY)   # history kept

    def test_unselected_listing_is_offered_again(self):
        # The bug the review found: a batch of one out of three eligible
        # listings used to retire the other two for good.
        xs = [L("a|swe", ("a1", T0)), L("b|swe", ("b1", T0)), L("c|swe", ("c1", T0))]
        state.sync_seen(self.db, xs, now=T0)
        state.set_watermark(self.db, T0 - DAY)
        self.assertEqual([x["key"] for x in state.new_since(self.db, xs)],
                         ["a|swe", "b|swe", "c|swe"])
        state.create_batch(self.db, [row(xs[0])], requested=1, now=T0 + 10)
        self.assertEqual([x["key"] for x in state.new_since(self.db, xs)],
                         ["b|swe", "c|swe"])
        # New postings still arrive, and the backlog cutoff still holds.
        d = L("d|swe", ("d1", T0 + DAY))
        old = L("e|swe", ("e1", T0 - 30 * DAY))
        state.sync_seen(self.db, xs + [d], now=T0 + DAY)
        self.assertEqual([x["key"] for x in state.new_since(self.db, xs + [d])],
                         ["b|swe", "c|swe", "d|swe"])

    def test_backlog_cutoff_still_suppresses_old_rows(self):
        old = L("old|swe", ("o1", T0 - 60 * DAY))
        state.sync_seen(self.db, [old], now=T0)          # bootstrap: dated by post date
        state.set_watermark(self.db, T0 - 7 * DAY)
        state.create_batch(self.db, [], requested=20, now=T0 + 1)
        self.assertEqual(state.new_since(self.db, [old]), [])

    def test_mark_and_close(self):
        xs = [L("a|swe", ("a1", T0)), L("b|swe", ("b1", T0))]
        bid = state.create_batch(self.db, [row(x) for x in xs], requested=2, now=T0)
        state.mark(self.db, bid, [1], "applied", app_ids={1: "app-1"})
        self.assertIsNone(state.last_batch(self.db)["closed_at"])
        state.mark(self.db, bid, [2], "skipped")
        self.assertIsNotNone(state.last_batch(self.db)["closed_at"])
        r = state.batch_rows(self.db, bid)
        self.assertEqual([(x["status"], x["app_id"]) for x in r],
                         [("applied", "app-1"), ("skipped", None)])
        with self.assertRaises(ValueError):
            state.mark(self.db, bid, [1], "maybe")

    def test_open_batch_and_carried(self):
        xs = [L("a|swe", ("a1", T0)), L("b|swe", ("b1", T0))]
        self.assertIsNone(state.open_batch(self.db))
        bid = state.create_batch(self.db, [row(x) for x in xs], requested=2, now=T0)
        self.assertEqual(state.open_batch(self.db)["id"], bid)
        state.mark(self.db, bid, [1], "applied")
        self.assertEqual(state.open_batch(self.db)["id"], bid)       # row 2 still unreported
        state.mark(self.db, bid, [2], "carried")
        self.assertIsNone(state.open_batch(self.db))
        self.assertIsNotNone(state.last_batch(self.db)["closed_at"])

    def test_released_rows_go_back_to_the_pool(self):
        xs = [L("a|swe", ("a1", T0)), L("b|swe", ("b1", T0)), L("c|swe", ("c1", T0))]
        state.sync_seen(self.db, xs, now=T0)
        first = state.create_batch(self.db, [row(x) for x in xs], requested=3, now=T0)
        state.mark(self.db, first, [1], "applied")
        second = state.create_batch(self.db, [row(xs[1])], requested=1, now=T0)
        state.mark(self.db, first, [2], "carried")                   # moved on to a later batch...
        state.mark(self.db, second, [1], "released")                 # ...and sent back from there
        state.mark(self.db, first, [3], "released")
        self.assertIsNone(state.open_batch(self.db))
        self.assertEqual(state.shown_keys(self.db), {"a|swe"})
        self.assertEqual([x["key"] for x in state.new_since(self.db, xs)], ["b|swe", "c|swe"])
        self.assertEqual(state.exclusion_union(self.db), [])        # no longer pending either
        state.create_batch(self.db, [row(xs[2])], requested=1, now=T0)
        self.assertEqual(state.shown_keys(self.db), {"a|swe", "c|swe"})   # shown again, retired again

    def test_row_detail_merge(self):
        bid = state.create_batch(self.db, [row(L("a|swe", ("a1", T0)))], requested=1, now=T0)
        state.set_row_detail(self.db, bid, 1, "verdict", {"eligible": None})
        d = state.batch_rows(self.db, bid)[0]["detail"]
        self.assertEqual(d, {"score": 1.0, "verdict": {"eligible": None}})
        with self.assertRaises(KeyError):
            state.set_row_detail(self.db, bid, 9, "verdict", {})

    def test_history_and_first_seen(self):
        x = L("a|swe", ("a1", T0))
        state.sync_seen(self.db, [x], now=T0)
        bid = state.create_batch(self.db, [row(x)], requested=1, now=T0)
        h = state.shown_history(self.db, ["a|swe", "zzz"])
        self.assertEqual([(r["batch_id"], r["position"], r["status"]) for r in h], [(bid, 1, "shown")])
        self.assertEqual(state.first_seen(self.db, ["a1", "nope"]), {"a1": T0})
        self.assertEqual(state.shown_history(self.db, []), [])

    def test_failed_batch_writes_nothing(self):
        bad = [row(L("a|swe", ("a1", T0))), {"listing_key": "b"}]   # missing fields
        with self.assertRaises(KeyError):
            state.create_batch(self.db, bad, requested=2, now=T0)
        self.assertIsNone(state.last_batch(self.db))
        self.assertEqual(state.watermark(self.db), 0)


class Exclusions(Base):

    def test_union(self):
        state.add_exclusion(self.db, "Atlassian", "banned")
        state.add_exclusion(self.db, "Atlassian", "banned")          # idempotent
        x = L("zipline|perception", ("z1", T0))
        state.create_batch(self.db, [row(x)], requested=20, now=T0)
        apps = [{"company": "JPMorgan Chase", "role": "Data & AI Analyst", "status": "rejected"}]
        u = state.exclusion_union(self.db, apps)
        kinds = sorted((e["company"], e["kind"]) for e in u)
        self.assertEqual(kinds, [("Atlassian", "banned"), ("JPMorgan Chase", "applied"),
                                 ("zipline", "pending")])

    def test_reported_positions_leave_pending(self):
        x = L("zipline|perception", ("z1", T0))
        bid = state.create_batch(self.db, [row(x)], requested=20, now=T0)
        state.mark(self.db, bid, [1], "skipped")
        self.assertEqual(state.exclusion_union(self.db), [])

    def test_import_seed(self):
        p = os.path.join(self.dir, "seed.json")
        with open(p, "w") as f:
            json.dump({"taken": "2026-10-01", "exclusions": [
                {"company": "Google", "kind": "capped"},
                {"company": "Optiver", "title": "SWE Intern", "kind": "applied"},
                {"company": "X", "kind": "nonsense"},
                "junk",
            ]}, f)
        self.assertEqual(state.import_exclusions(self.db, p), 2)
        self.assertEqual(state.import_exclusions(self.db, p), 2)
        self.assertEqual(len(state.list_exclusions(self.db)), 2)
        self.assertEqual(state.import_exclusions(self.db, p + ".missing"), 0)
        self.assertEqual(state.seed_info(self.db)["taken"], "2026-10-01")
        self.assertIsNotNone(state.seed_info(self.db)["imported"])

    def seed(self, taken, entries):
        p = os.path.join(self.dir, "seed.json")
        with open(p, "w") as f:
            json.dump({"taken": taken, "exclusions": entries}, f)
        return p

    def test_the_seed_file_is_the_list(self):
        state.add_exclusion(self.db, "Handmade", "banned")                 # not from the seed
        p = self.seed("2026-09-01", [{"company": "Atlassian", "kind": "banned"},
                                     {"company": "Zipline", "title": "Perception Intern", "kind": "pending",
                                      "note": "batch B"}])
        state.import_exclusions(self.db, p)
        p = self.seed("2026-10-01", [{"company": "Atlassian", "kind": "banned"},
                                     {"company": "Vanguard", "kind": "banned"},
                                     {"company": "Zipline", "title": "Perception Intern", "kind": "pending",
                                      "note": "still open"}])
        self.assertEqual(state.import_exclusions(self.db, p), 3)
        got = {(e["company"], e["kind"], e["note"], e["origin"]) for e in state.list_exclusions(self.db)}
        self.assertEqual(got, {("Atlassian", "banned", None, "seed"), ("Vanguard", "banned", None, "seed"),
                               ("Zipline", "pending", "still open", "seed"),      # edited note picked up
                               ("Handmade", "banned", None, "manual")})
        self.assertEqual(state.seed_info(self.db)["taken"], "2026-10-01")
        # Dropping an entry from the file drops it here; the hand-made one stays.
        state.import_exclusions(self.db, self.seed("2026-10-02", [{"company": "Vanguard", "kind": "banned"}]))
        self.assertEqual(sorted(e["company"] for e in state.list_exclusions(self.db)), ["Handmade", "Vanguard"])

    def test_an_unreadable_seed_removes_nothing(self):
        p = self.seed("2026-09-01", [{"company": "Atlassian", "kind": "banned"}])
        state.import_exclusions(self.db, p)
        for bad in ("{not json", json.dumps({"taken": "2026-10-01"}), json.dumps({"exclusions": "nope"})):
            with open(p, "w") as f:
                f.write(bad)
            self.assertEqual(state.import_exclusions(self.db, p), 0)
            self.assertTrue(state.seed_info(self.db)["unreadable"], bad)      # a file was there and failed
        self.assertEqual(state.import_exclusions(self.db, p + ".gone"), 0)
        self.assertFalse(state.seed_info(self.db)["unreadable"])              # no file is not a failed read
        self.assertEqual([e["company"] for e in state.list_exclusions(self.db)], ["Atlassian"])
        self.assertEqual(state.seed_info(self.db)["taken"], "2026-09-01")
        # ...but a readable file with an empty list is a decision, and clears the seed entries.
        self.assertEqual(state.import_exclusions(self.db, self.seed("2026-10-03", [])), 0)
        self.assertEqual(state.list_exclusions(self.db), [])

    def test_remove(self):
        state.add_exclusion(self.db, "Vanguard", "banned")
        eid = state.list_exclusions(self.db)[0]["id"]
        state.remove_exclusion(self.db, eid)
        self.assertEqual(state.list_exclusions(self.db), [])


class Verdicts(Base):

    def test_roundtrip_keyed_by_page_and_verifier(self):
        self.assertIsNone(state.get_verdict(self.db, "h1", "null/1"))
        state.put_verdict(self.db, "h1", "null/1", {"eligible": True})
        state.put_verdict(self.db, "h1", "llm/1", {"eligible": False})
        self.assertEqual(state.get_verdict(self.db, "h1", "null/1"), {"eligible": True})
        self.assertEqual(state.get_verdict(self.db, "h1", "llm/1"), {"eligible": False})
        self.assertIsNone(state.get_verdict(self.db, "h2", "null/1"))


class Concurrency(Base):

    def test_several_threads_can_create_the_database_at_once(self):
        """The first Prepare creates the file in the jobs thread while the page's poll opens it from the UI
        thread. That used to fail one of them, with "database is locked" or a duplicate schema row."""
        for trial in range(40):
            path = os.path.join(self.dir, "fresh-%d" % trial, "jobs.db")
            errors, start = [], threading.Barrier(4)

            def go():
                try:
                    start.wait(5)
                    conn = state.open_db(path)
                    conn.execute("SELECT COUNT(*) FROM variants").fetchone()
                    state.add_exclusion(conn, "Vanguard", "banned")
                    conn.close()
                except Exception as e:
                    errors.append("%s: %s" % (type(e).__name__, e))
            threads = [threading.Thread(target=go) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [], "trial %d" % trial)
            with contextlib.closing(state.open_db(path)) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM meta WHERE k='schema'").fetchone()[0], 1)
                self.assertEqual(len(state.list_exclusions(conn)), 1)

    def test_opening_an_existing_database_writes_nothing(self):
        self.db.close()
        before = os.stat(self.path).st_mtime_ns
        for _ in range(5):
            state.open_db(self.path).close()
        self.assertEqual(os.stat(self.path).st_mtime_ns, before)
        self.db = state.open_db(self.path)

    def test_background_writer_and_foreground_reader(self):
        xs = [L("c%d|swe" % i, ("v%d" % i, T0)) for i in range(300)]
        errors = []

        def bg():
            try:
                conn = state.open_db(self.path)
                for i in range(0, 300, 30):
                    state.sync_seen(conn, xs[i:i + 30], now=T0 + i)
                conn.close()
            except Exception as e:      # pragma: no cover
                errors.append(e)
        t = threading.Thread(target=bg)
        t.start()
        for _ in range(50):
            state.add_exclusion(self.db, "Vanguard", "banned")
            self.db.execute("SELECT COUNT(*) FROM variants").fetchone()
        t.join()
        self.assertEqual(errors, [])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM variants").fetchone()[0], 300)


if __name__ == "__main__":
    unittest.main()
