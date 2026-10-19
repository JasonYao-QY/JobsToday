# -*- coding: utf-8 -*-
"""Pay on the rows of a batch, through jobs/batch.py's public functions against a throwaway data folder.

Every row carries a pay figure from the moment the batch exists. It starts as the estimate; read_pay()
replaces it with the posting's own figure where the posting gives one that holds up; and a verdict's pay
line, when he has a row verified, outranks a figure found by pattern.

No network and no key: the feed is a cached file, pages come from a fake fetch, and the one test that
needs a verifier hands it a fake transport.
"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import batch                                      # noqa: E402
from tests._jobs import NEW, JobsHomeTest, posting          # noqa: E402

BODY = ("About the role. You will work with engineers on real systems and ship code that matters to the "
        "business. ") * 5

PAGES = {                               # url -> the text of that posting
    "https://example.test/js": BODY + "\nThe salary range for this position is estimated to be $20,000/month.",
    "https://example.test/gm": BODY + "\nPay is $8,100 - $9,600 per month.",
    "https://example.test/acme": BODY + "\nWe offer competitive compensation.",
    "https://example.test/wide": BODY + "\nThe base salary range is $60,000 - $250,000 per year.",
}


def fake_fetch(pages=None, calls=None):
    """A stand-in for verify.page_text. A url with no page is one the site refused."""
    pages = PAGES if pages is None else pages

    def fetch(url):
        if calls is not None:
            calls.append(url)
        if url not in pages:
            return {"url": url, "text": "", "readable": False, "error": "HTTPError: HTTP Error 403"}
        return {"url": url, "text": pages[url], "readable": True, "error": None}
    return fetch


class PayOnRows(JobsHomeTest):

    FEED = [
        posting("js", "Jane Street", "Software Engineer Intern", "NYC", NEW),           # top tier, finance
        posting("gm", "General Motors", "Software Engineer Intern", "Sunnyvale, CA", NEW),
        posting("acme", "Acme Widgets", "Software Engineer Intern", "Denver, CO", NEW),
        posting("wide", "Globex", "Software Engineer Intern", "SF", NEW),
        posting("gone", "Initech", "Software Engineer Intern", "Austin, TX", NEW),      # no page: refused
    ]

    def rows(self, conn):
        return {r["company"]: r["detail"]["pay"] for r in batch.open_batch(conn)["rows"]}

    # ---- every row has a figure from the start ----

    def test_a_new_batch_gives_every_row_an_estimate_before_anything_is_read(self):
        conn = self.conn()
        self.prepare(conn)
        pay = self.rows(conn)
        self.assertEqual(len(pay), 5)
        self.assertEqual({p["source"] for p in pay.values()}, {"estimate"})
        self.assertEqual({p["read"] for p in pay.values()}, {None})
        self.assertEqual(pay["Jane Street"]["text"], "~$115/hr")           # top tier, finance track
        self.assertEqual(pay["General Motors"]["text"], "~$38/hr")         # large firm
        self.assertEqual(pay["Acme Widgets"]["text"], "~$30/hr")           # no tier
        self.assertIn("has not been read yet", pay["Acme Widgets"]["note"])

    # ---- reading the postings ----

    def test_read_pay_puts_the_postings_own_figure_on_the_row(self):
        conn = self.conn()
        self.prepare(conn)
        out = batch.read_pay(conn, fetch=fake_fetch())
        pay = self.rows(conn)
        self.assertEqual((pay["Jane Street"]["text"], pay["Jane Street"]["source"]), ("$115/hr", "posting"))
        self.assertEqual(pay["General Motors"]["text"], "$47–55/hr")
        self.assertIn("$8,100 - $9,600 per month", pay["General Motors"]["note"])
        self.assertEqual(out, {"rows": 5, "posting": 2, "estimate": 3, "fetched": 5, "unreadable": 1,
                               "closed": 0})

    def test_a_posting_with_no_figure_or_an_unsound_one_keeps_the_estimate_and_says_why(self):
        conn = self.conn()
        self.prepare(conn)
        batch.read_pay(conn, fetch=fake_fetch())
        pay = self.rows(conn)
        self.assertEqual((pay["Acme Widgets"]["source"], pay["Acme Widgets"]["read"]), ("estimate", "page"))
        self.assertIn("gives no pay figure", pay["Acme Widgets"]["note"])
        self.assertEqual(pay["Globex"]["source"], "estimate")
        self.assertIn("$60,000 - $250,000", pay["Globex"]["note"])
        self.assertIn("too wide a range", pay["Globex"]["note"])
        self.assertEqual((pay["Initech"]["source"], pay["Initech"]["read"]), ("estimate", "unreadable"))
        self.assertIn("could not be read", pay["Initech"]["note"])

    def test_a_page_is_fetched_once_and_only_an_unreadable_one_is_tried_again(self):
        conn, calls = self.conn(), []
        self.prepare(conn)
        batch.read_pay(conn, fetch=fake_fetch(calls=calls))
        self.assertEqual(len(calls), 5)
        del calls[:]
        again = batch.read_pay(conn, fetch=fake_fetch(calls=calls))
        self.assertEqual(calls, ["https://example.test/gone"])
        self.assertEqual(again, {"rows": 5, "posting": 2, "estimate": 3, "fetched": 1, "unreadable": 1,
                                 "closed": 0})
        # ... and it is picked up once the site answers.
        ok = dict(PAGES, **{"https://example.test/gone": BODY + "\nPay: $41 per hour."})
        batch.read_pay(conn, fetch=fake_fetch(ok))
        self.assertEqual(self.rows(conn)["Initech"]["text"], "$41/hr")

    def test_a_fetch_that_blows_up_costs_only_its_own_row(self):
        conn = self.conn()
        self.prepare(conn)
        inner = fake_fetch()

        def fetch(url):
            if url.endswith("/gm"):
                raise RuntimeError("connection reset mid-read")
            return inner(url)
        out = batch.read_pay(conn, fetch=fetch)
        pay = self.rows(conn)
        self.assertEqual((pay["General Motors"]["source"], pay["General Motors"]["read"]),
                         ("estimate", "unreadable"))
        self.assertEqual(pay["Jane Street"]["source"], "posting")
        self.assertEqual(out["unreadable"], 2)

    def test_progress_is_reported_as_each_page_comes_back(self):
        conn, seen = self.conn(), []
        self.prepare(conn)
        batch.read_pay(conn, fetch=fake_fetch(), progress=lambda done, total: seen.append((done, total)))
        self.assertEqual(seen, [(1, 5), (2, 5), (3, 5), (4, 5), (5, 5)])

    def test_pay_by_city_follows_the_city_the_row_picked(self):
        conn = self.conn()
        self.prepare(conn)
        listed = BODY + ("\nAnnual salaries for this role are listed below, by location."
                         "\nMcLean, VA: $147,000 - $147,000\nNew York, NY: $161,000 - $161,000")
        batch.read_pay(conn, fetch=fake_fetch(dict(PAGES, **{"https://example.test/js": listed})))
        self.assertEqual(self.rows(conn)["Jane Street"]["text"], "$77/hr")       # the row's city is NYC

    def test_with_no_open_batch_there_is_nothing_to_read(self):
        calls = []
        out = batch.read_pay(self.conn(), fetch=fake_fetch(calls=calls))
        self.assertEqual((out["rows"], out["fetched"], calls), (0, 0, []))

    def test_only_rows_still_open_are_read(self):
        conn, calls = self.conn(), []
        self.prepare(conn)
        gm = next(r["position"] for r in batch.open_batch(conn)["rows"] if r["company"] == "General Motors")
        batch.skip(conn, [gm])
        batch.read_pay(conn, fetch=fake_fetch(calls=calls))
        self.assertNotIn("https://example.test/gm", calls)
        self.assertEqual(len(calls), 4)

    # ---- carried rows ----

    def test_a_carried_row_keeps_the_figure_it_already_has(self):
        conn, calls = self.conn(), []
        self.prepare(conn, n=5)
        batch.read_pay(conn, fetch=fake_fetch())
        batch.skip(conn, [r["position"] for r in batch.open_batch(conn)["rows"] if r["company"] != "Jane Street"])
        with open(os.path.join(batch.CACHE_DIR, "simplify.json"), "w", encoding="utf-8") as f:
            json.dump(self.FEED + [posting("late", "Hooli", "Software Engineer Intern", "SF", NEW)], f)
        nxt = self.prepare(conn, n=5)
        self.assertEqual(self.companies(nxt), ["Jane Street", "Hooli"])
        self.assertEqual(self.rows(conn)["Jane Street"]["text"], "$115/hr")
        batch.read_pay(conn, fetch=fake_fetch(calls=calls))
        self.assertEqual(calls, ["https://example.test/late"])               # only the new row is fetched

    # ---- rows from before rows carried pay ----

    def test_a_row_made_before_this_feature_gets_a_figure_too(self):
        conn = self.conn()
        self.prepare(conn)
        b = batch.open_batch(conn)
        for r in b["rows"]:                                   # what a row stored before today looks like
            detail = dict(r["detail"])
            detail.pop("pay")
            conn.execute("UPDATE shown SET detail=? WHERE batch_id=? AND position=?",
                         (json.dumps(detail), b["batch_id"], r["position"]))
        self.assertNotIn("pay", batch.open_batch(conn)["rows"][0]["detail"])
        batch.read_pay(conn, fetch=fake_fetch())
        pay = self.rows(conn)
        self.assertEqual(pay["Jane Street"]["text"], "$115/hr")
        self.assertEqual(pay["Initech"]["source"], "estimate")


class PayFromAVerdict(JobsHomeTest):
    """With a key, he can have a row verified; the verifier's answer carries the pay as written."""

    KEY = "test-key"
    FEED = [posting("gm", "General Motors", "Software Engineer Intern", "Sunnyvale, CA", NEW)]

    @staticmethod
    def transport(pay_line):
        answer = {"checks": {}, "pay": pay_line, "summary": "Read."}
        return lambda payload: {"content": [{"type": "text", "text": json.dumps(answer)}]}

    def pay(self, conn):
        return batch.open_batch(conn)["rows"][0]["detail"]["pay"]

    def test_the_verdicts_pay_line_replaces_a_figure_found_by_pattern(self):
        conn = self.conn()
        self.prepare(conn)
        batch.read_pay(conn, fetch=fake_fetch())
        self.assertEqual((self.pay(conn)["text"], self.pay(conn)["read"]), ("$47–55/hr", "page"))
        batch.verify_row(conn, 1, fetch=fake_fetch(), transport=self.transport("$8,100 – 11,800 per month"))
        self.assertEqual((self.pay(conn)["text"], self.pay(conn)["read"]), ("$47–68/hr", "verifier"))

    def test_a_verdict_with_no_usable_pay_leaves_the_row_as_it_was(self):
        conn = self.conn()
        self.prepare(conn)
        batch.read_pay(conn, fetch=fake_fetch())
        for i, line in enumerate((None, "hourly (rate not specified)", "$60,000 - $250,000")):
            # A different page each time: a verdict is cached against the page text, and a cached one
            # would answer for all three.
            page = {"https://example.test/gm": PAGES["https://example.test/gm"] + "\nRevision %d." % i}
            v = batch.verify_row(conn, 1, fetch=fake_fetch(page), transport=self.transport(line))
            self.assertEqual((v["pay"], v["cached"]), (line, False))
            self.assertEqual((self.pay(conn)["text"], self.pay(conn)["read"]), ("$47–55/hr", "page"))

    def test_read_pay_uses_a_verdict_already_on_the_row_instead_of_fetching(self):
        conn, calls = self.conn(), []
        self.prepare(conn)
        batch.verify_row(conn, 1, fetch=fake_fetch(), transport=self.transport("$52 per hour"))
        out = batch.read_pay(conn, fetch=fake_fetch(calls=calls))
        self.assertEqual(calls, [])
        self.assertEqual((self.pay(conn)["text"], out["posting"], out["fetched"]), ("$52/hr", 1, 0))


if __name__ == "__main__":
    unittest.main()
