# -*- coding: utf-8 -*-
"""Roles: the same role written two ways matches, and every role an application's mail names is excluded from
the Jobs tab. From the 2026-10-31 re-check. Invented companies throughout."""
import json
import os
import sys
import unittest
from textwrap import dedent

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import tracker                      # noqa: E402
from tests._support import SliceTest    # noqa: E402


class SameRole(unittest.TestCase):

    def test_a_plural_or_a_roman_numeral_is_the_same_word(self):
        self.assertGreaterEqual(tracker.role_sim("Android Applications Developer Intern",
                                                 "Android Application Developer Intern - Summer 2027"), 0.75)
        self.assertGreaterEqual(tracker.role_sim("Summer 2027 Intern:: Software Engineer II",
                                                 "Software Engineer 2 Intern"), 0.75)

    def test_different_roles_stay_different(self):
        self.assertLess(tracker.role_sim("Backend Software Engineering Intern", "Mobile Software Engineer Intern"),
                        0.75)
        self.assertLess(tracker.role_sim("Business Analyst Intern", "Data Scientist Intern"), 0.75)


class AppliedRoles(SliceTest):

    def test_every_role_an_applications_mail_names_is_excluded(self):
        out = self.json_out(dedent("""
            import json, tracker
            from store import APP_DIR
            from jobs import batch
            ev = lambda k, role: {"key": k, "kind": "applied", "date": "2026-10-18", "role": role, "source": "mail",
                                  "account": "ada@example.test", "company": "Initech", "subject": "s"}
            d = {"apps": [{"id": "a1", "company": "Initech", "role": "Data Platform Intern",
                           "events": [ev("k1", "Data Platform Intern"), ev("k2", "Grid Foundation Models Intern"),
                                      ev("k3", "Intern"), ev("k4", "Data Platform Intern - Summer 2027")],
                           "manual": {}, "note": ""}], "seen": {}, "history": {}}
            tracker.save(APP_DIR, d)
            print(json.dumps(sorted(x["role"] for x in batch._applications())))
        """))
        self.assertEqual(out, ["Data Platform Intern", "Grid Foundation Models Intern"])


if __name__ == "__main__":
    unittest.main()
