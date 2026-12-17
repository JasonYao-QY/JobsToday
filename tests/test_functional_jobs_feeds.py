# -*- coding: utf-8 -*-
"""Two feeds through a whole Prepare (jobs/batch.py), against a throwaway data folder: SimplifyJobs and, since
2026-11-06, Speedyapply's 2027 AI internships (his call).

What has to hold: a posting only Speedyapply lists, posted after his cutoff, is offered; one posted before it
stays in the backlog, also when Speedyapply arrives weeks after SimplifyJobs (its first sync is dated by post
date, not "now"); and a req both list is offered once, as SimplifyJobs's row. No network: both feeds are
files written into the cache.
"""
import datetime
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import batch                                       # noqa: E402
from tests._jobs import NEW, NOW, JobsHomeTest, posting      # noqa: E402

DAY = 86400
BIRCH = ("Birch AI", "Machine Learning Intern", "San Francisco, CA", "https://jobs.lever.co/birch/1", 1)
CEDAR = ("Cedar Labs", "Applied AI Intern", "Seattle, WA", "https://jobs.lever.co/cedar/2", 40)   # before the cutoff
# The same req as SimplifyJobs's Acme row: the same link with tracking on it, worded differently.
ACME_AGAIN = ("Acme Widgets Inc", "Software Engineer Intern - Summer 2027", "Denver, CO",
              "https://example.test/acme-swe?utm_source=speedyapply", 2)


def readme(*rows):
    """A Speedyapply README with one table, the Other one: rows are (company, title, city, link, age in days)."""
    out = ["# 2027 Artificial Intelligence Internship & New Grad Positions", "<!-- TABLE_START -->",
           "| Company | Position | Location | Posting | Age |", "|---|---|---|---|---|"]
    for company, title, city, link, age in rows:
        out.append('| <a href="https://co.example"><strong>%s</strong></a> | %s | %s | <a href="%s"><img src="x" '
                   'alt="Apply" width="70"/></a> | %dd |' % (company, title, city, link, age))
    return "\n".join(out + ["<!-- TABLE_END -->", ""])


class TwoFeeds(JobsHomeTest):

    FEED = [posting("acme-swe", "Acme Widgets", "Software Engineer Intern", "Denver, CO", NEW)]

    def speedyapply(self, *rows, fetched=NOW):
        path = os.path.join(batch.CACHE_DIR, "speedyapply.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(readme(*rows))
        with open(path + ".meta.json", "w", encoding="utf-8") as f:
            json.dump({"fetched_at": datetime.datetime.fromtimestamp(fetched, datetime.timezone.utc).isoformat()}, f)

    def test_both_feeds_from_the_start(self):
        self.speedyapply(BIRCH, CEDAR, ACME_AGAIN)
        conn = self.conn()
        out = self.prepare(conn)
        self.assertEqual(sorted(self.companies(out)), ["Acme Widgets", "Birch AI"])
        acme = next(r for r in out["rows"] if r["company"] == "Acme Widgets")
        self.assertEqual(acme["url"], "https://example.test/acme-swe")                    # SimplifyJobs's row
        birch = next(r for r in out["rows"] if r["company"] == "Birch AI")
        self.assertIn("term_assumed", [f["code"] for f in birch["detail"]["flags"]])
        self.assertEqual(batch.why_dropped(conn, "Cedar")[0]["status"], "backlog")

    def test_speedyapply_added_weeks_later_brings_its_new_postings_and_not_its_backlog(self):
        conn = self.conn()
        first = self.prepare(conn)                                 # SimplifyJobs alone, as it was
        self.assertEqual(self.companies(first), ["Acme Widgets"])
        batch.report_through(conn, 1)
        later = NOW + 10 * DAY
        self.speedyapply(BIRCH, CEDAR, ACME_AGAIN, fetched=later)
        out = batch.prepare(conn, n=20, fetch=False, now=later)
        self.assertEqual(self.companies(out), ["Birch AI"])        # not Cedar (backlog), not Acme again
        self.assertEqual(batch.why_dropped(conn, "Cedar")[0]["status"], "backlog")

    def test_an_application_written_down_abbreviated_still_hides_the_posting(self):
        """His record of one req said "ML Engineering Internship (11207)"; Speedyapply lists it spelled out."""
        import tracker
        tr = tracker.load(self.home)
        tracker.ingest(tr, {"key": "mail:applied:birch", "kind": "applied", "date": "2026-10-01",
                            "company": "Birch AI", "role": "ML Intern (11207)", "subject": "Thanks for applying",
                            "link": "", "account": "ada@example.test", "platform": "", "source": "mail",
                            "work_auth": "", "work_auth_kind": ""})
        tracker.save(self.home, tr)
        other = ("Birch AI", "Data Engineer Intern", "San Francisco, CA", "https://jobs.lever.co/birch/9", 1)
        self.speedyapply(BIRCH, other)
        conn = self.conn()
        out = self.prepare(conn)
        self.assertEqual(sorted((r["company"], r["title"]) for r in out["rows"] if r["status"] == "shown"),
                         [("Acme Widgets", "Software Engineer Intern"), ("Birch AI", "Data Engineer Intern")])
        why = [a for a in batch.why_dropped(conn, "Birch") if a["title"] == "Machine Learning Intern"]
        self.assertIn("Already applied", why[0]["text"])

    def test_a_feed_that_cannot_be_reached_says_which_one(self):
        conn = self.conn()

        def opener(req, timeout=None):
            raise OSError("offline: %s" % req.full_url)
        out = batch.prepare(conn, n=20, fetch=True, now=NOW, opener=opener)
        self.assertIn("simplify: OSError", out["feed"]["error"])
        self.assertIn("speedyapply: OSError", out["feed"]["error"])
        self.assertEqual(self.companies(out), ["Acme Widgets"])  # the cached SimplifyJobs copy still works


if __name__ == "__main__":
    unittest.main()
