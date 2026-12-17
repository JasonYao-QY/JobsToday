# -*- coding: utf-8 -*-
"""Functional: the Applications panel's confirmed and unconfirmed lists, through the Api the page calls.

Three reports, two emails already on file. One confirmation came signed with the employer's parent
company's name, which the posting's link names, so "Match emails now" files it under the report. The
other names a different role at the same employer, so the panel offers it instead of filing it, and "Not
it" stops the offer. The third report has no email at all, and "Confirm by hand" moves it to the
confirmed list. Everything is invented."""
from textwrap import dedent

from tests._support import SliceTest

SCRIPT = dedent("""
    import json, datetime as dt
    import report, tracker, today_gui as G
    from store import APP_DIR
    day = (dt.date.today() - dt.timedelta(days=3)).isoformat()
    lever = "https://jobs.lever.co/glimmergroup/573621f6-9931-4e39-840a-1d04171be2ff/apply"
    sparkly = report.report_applied("Sparkly", "Data Scientist Intern", date=day, link=lever)["app_id"]
    datacorp = report.report_applied("Datacorp", "Data Science Intern - Summer 2027 - Program", date=day)["app_id"]
    handy = report.report_applied("Handyco", "Analyst Intern", date=day)["app_id"]
    with tracker.LOCK:
        tr = tracker.load(APP_DIR)
        tracker.ingest_items(tr, [
            {"key": "me@example.test:m1@x", "date": day, "kind": "applied", "company": "Glimmer Group",
             "role": "Data Scientist Intern", "title": "Thank you for your application to Glimmer Group",
             "account": "me@example.test", "link": "https://mail.google.com/mail/u/0/#all/m1"},
            {"key": "me@example.test:m2@x", "date": day, "kind": "applied", "company": "Datacorp",
             "role": "Summer 2027 AI Engineer Intern", "title": "Thank you for applying",
             "account": "me@example.test", "link": "https://mail.google.com/mail/u/0/#all/m2"}])
        tracker.save(APP_DIR, tr)

    def look(api):
        a = api.apps()
        assert "error" not in a, a
        rows = {r["id"]: r for r in a["apps"]}
        return a, rows

    api = G.Api()
    out = {}
    a, rows = look(api)
    out["before"] = {"n": len(rows), "unconfirmed": a["totals"]["unconfirmed"],
                     "mine": [rows[i]["confirmed"] for i in (sparkly, datacorp, handy)],
                     "offers": [s["company"] for s in rows[datacorp]["suggest"]]}
    out["match"] = api.apps_match()
    out["match_again"] = api.apps_match()
    a, rows = look(api)
    ev = rows[sparkly]["evidence"]
    out["after"] = {"n": len(rows), "unconfirmed": a["totals"]["unconfirmed"], "sparkly": ev["confirmed"],
                    "by": ev["by"], "step": ev["step"], "auto": ev["auto"], "why": ev["event"]["matched"],
                    "date_fmt": ev["event"]["date_fmt"], "link": ev["event"]["link"],
                    "datacorp": rows[datacorp]["confirmed"], "offer": rows[datacorp]["suggest"][0]}
    out["not_same"] = api.app_not_same(datacorp, rows[datacorp]["suggest"][0]["ref"])
    a, rows = look(api)
    out["offers_left"] = rows[datacorp]["suggest"]
    out["confirm"] = api.app_confirm(handy, "yes")
    a, rows = look(api)
    out["hand"] = {"by": rows[handy]["evidence"]["by"], "confirmed": rows[handy]["confirmed"],
                   "unconfirmed": a["totals"]["unconfirmed"], "by_hand": a["totals"]["confirmed_by_hand"]}
    api.app_confirm(handy, "")
    a, rows = look(api)
    out["undo"] = rows[handy]["confirmed"]
    out["bad"] = api.app_confirm(handy, "maybe")
    print(json.dumps(out))
""")


class ConfirmedAndUnconfirmed(SliceTest):
    def test_the_panel_path(self):
        r = self.json_out(SCRIPT)
        b = r["before"]
        self.assertEqual(b["n"], 5)                    # three reports, and the two emails on records of their own
        self.assertEqual(b["mine"], [False, False, False])
        self.assertEqual(b["unconfirmed"], 3)
        self.assertEqual(b["offers"], ["Datacorp"])     # an offer, not a filing: the roles disagree
        self.assertEqual(r["match"], {"matched": 1, "apps": 1, "unconfirmed": 2})
        self.assertEqual(r["match_again"], {"matched": 0, "apps": 0, "unconfirmed": 2})
        a = r["after"]
        self.assertEqual(a["n"], 4)                     # the Glimmer Group record joined the Sparkly report
        self.assertEqual((a["sparkly"], a["by"], a["step"], a["auto"]), (True, "mail", "received", True))
        self.assertIn("the posting you applied through is Glimmer Group's", a["why"])
        self.assertTrue(a["date_fmt"])
        self.assertTrue(a["link"].startswith("https://mail.google.com/"))
        self.assertFalse(a["datacorp"])
        self.assertEqual(a["offer"]["role"], "Summer 2027 AI Engineer Intern")
        self.assertEqual(r["not_same"], {"ok": True})
        self.assertEqual(r["offers_left"], [])
        self.assertEqual(r["confirm"], {"ok": True})
        self.assertEqual(r["hand"], {"by": "hand", "confirmed": True, "unconfirmed": 1, "by_hand": 1})
        self.assertFalse(r["undo"])
        self.assertIn("error", r["bad"])
