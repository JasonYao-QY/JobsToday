# -*- coding: utf-8 -*-
"""tracker: applications.json survives two saves at once and a file that cannot be read.

On 2026-10-31 two reports saved at once through one temporary file. applications.json was left half-written,
the next load read it as an empty tracker, and the save after that kept only that morning's reports. What is
pinned: concurrent saves always leave a whole file; a file that cannot be read is never taken for an empty
tracker (the copy from before the last save is read instead, or loading refuses); a broken file never
replaces that copy. Invented data throughout.
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import tracker                      # noqa: E402


def records(n, tag):
    return {"apps": [{"id": "%s%03d" % (tag, i), "company": "Initech %d" % i, "role": "Data Intern",
                      "events": [], "manual": {}, "note": ""} for i in range(n)], "seen": {}, "history": {}}


class Storage(unittest.TestCase):

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="today-tracker-")
        self.addCleanup(shutil.rmtree, self.home, True)

    def test_no_file_yet_is_an_empty_tracker(self):
        d = tracker.load(self.home)
        self.assertEqual((d["apps"], d["seen"], d["history"]), ([], {}, {}))

    def test_saves_from_many_threads_at_once_always_leave_a_whole_file(self):
        errors = []

        def writer(tag):
            try:
                for k in range(15):
                    tracker.save(self.home, records(60 + k, tag))
            except Exception as e:          # pragma: no cover - the failure being guarded against
                errors.append(e)
        threads = [threading.Thread(target=writer, args=("t%d" % i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        with open(tracker.path(self.home), encoding="utf-8") as f:
            d = json.load(f)                 # a whole file, from one of the writers
        self.assertEqual(len({a["id"][:2] for a in d["apps"]}), 1)
        self.assertEqual([n for n in os.listdir(self.home) if n.endswith(".tmp")], [])

    def test_a_broken_file_reads_as_the_copy_before_the_last_save(self):
        tracker.save(self.home, records(3, "a"))
        tracker.save(self.home, records(5, "b"))          # the copy before it holds the three
        with open(tracker.path(self.home), "w", encoding="utf-8") as f:
            f.write('{"apps": [{"id": "b000"}], "seen": {}}{"apps": [')     # two saves written into one file
        d = tracker.load(self.home)
        self.assertEqual(len(d["apps"]), 3)
        kept = [n for n in os.listdir(tracker.backup_dir(self.home)) if n.startswith("applications.unreadable-")]
        self.assertEqual(len(kept), 1)

    def test_a_broken_file_with_no_good_copy_is_never_read_as_empty(self):
        with open(tracker.path(self.home), "w", encoding="utf-8") as f:
            f.write('{"apps": [')
        with self.assertRaises(tracker.Unreadable):
            tracker.load(self.home)
        with open(tracker.path(self.home), encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"apps": [')     # left as it was, for whoever can mend it

    def test_a_broken_file_never_replaces_the_last_good_copy(self):
        tracker.save(self.home, records(4, "a"))
        tracker.save(self.home, records(4, "b"))          # copy: a
        with open(tracker.path(self.home), "w", encoding="utf-8") as f:
            f.write("not json")
        tracker.save(self.home, records(2, "c"))          # the broken file is not kept as the copy
        with open(tracker.prev_path(self.home), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["apps"][0]["id"], "a000")
        self.assertEqual(len(tracker.load(self.home)["apps"]), 2)


if __name__ == "__main__":
    unittest.main()
