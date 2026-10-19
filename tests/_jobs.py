"""Shared by the functional tests of jobs/: a throwaway data folder with a small feed already cached.

batch.py's paths are module constants read at call time, so pointing them at a temporary folder is enough;
nothing here touches the real data folder, the network or the API key.
"""
import datetime
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import batch       # noqa: E402


def epoch(day):
    d = datetime.date.fromisoformat(day)
    return int(datetime.datetime(d.year, d.month, d.day, 12, tzinfo=datetime.timezone.utc).timestamp())


NOW = epoch("2026-10-03")           # the cutoff is batch.DEFAULT_CUTOFF, 2026-09-24
OLD, NEW = "2026-08-01", "2026-10-01"


def posting(uid, company, title, city, day, degrees=("Bachelor's", "Master's")):
    """One row of the feed, as SimplifyJobs writes it."""
    return {"id": uid, "company_name": company, "title": title, "category": "Software",
            "url": "https://example.test/" + uid, "locations": [city], "terms": ["Summer 2027"],
            "degrees": list(degrees), "active": True, "is_visible": True,
            "date_posted": epoch(day), "date_updated": epoch(day)}


class JobsHomeTest(unittest.TestCase):
    """Each test gets an empty data folder holding FEED as the cached feed, no .env and no key."""

    FEED = []
    KEY = ""                        # what env.get returns for the LLM key; "" means no key

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="today-jobs-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        data = os.path.join(self.home, "jobs-data")
        cache = os.path.join(data, "cache")
        os.makedirs(cache)
        with open(os.path.join(cache, "simplify.json"), "w", encoding="utf-8") as f:
            json.dump(self.FEED, f)
        for name, value in [("APP_DIR", self.home), ("DATA_DIR", data), ("CACHE_DIR", cache),
                            ("DB_PATH", os.path.join(data, "jobs.db")),
                            ("SEED_PATH", os.path.join(data, "exclusions.seed.json")),
                            ("PROFILE_PATH", os.path.join(data, "resume.json")),
                            ("LETTERS_DIR", os.path.join(self.home, "letters")),
                            ("DEFAULT_LETTER_DOC", os.path.join(self.home, "Documents", "applications",
                                                                "Cover Letter.docx"))]:
            p = mock.patch.object(batch, name, value)
            p.start()
            self.addCleanup(p.stop)
        key = self.KEY
        p = mock.patch.object(batch.env, "get",
                              lambda name, default="": key if name == batch.KEY_NAME else default)
        p.start()
        self.addCleanup(p.stop)
        # Whether a posting is still open is asked over the network (jobs/closed.py). Here nothing can
        # tell, unless a test says otherwise.
        p = mock.patch.object(batch, "_check_closed", lambda url, page: {
            "state": "unknown", "how": "not asked in tests", "checked": "2026-10-03"})
        p.start()
        self.addCleanup(p.stop)

    def conn(self):
        c = batch.connect()
        self.addCleanup(c.close)
        return c

    def prepare(self, conn, n=20):
        return batch.prepare(conn, n=n, fetch=False, now=NOW)

    @staticmethod
    def companies(out):
        return [r["company"] for r in out["rows"] if r["status"] == "shown"]
