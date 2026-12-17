# -*- coding: utf-8 -*-
"""Unit: confirm.py, which files the mail already in the tracker under the applications you reported and
no email backs yet, and lists the rest for Check mail to look for in Gmail.

Each case is a pattern found in real records on 2026-11-17, with the names invented: an employer that
signs its mail with a parent's name, a role an email words its own way, several confirmations piled on
one record, an email that names its posting's number, a posting reported twice."""
import copy
import unittest

import tests._support  # noqa: F401
import confirm as C
import tracker as TR

DAY = "2026-11-08"
_n = [0]


def key():
    _n[0] += 1
    return "me@example.test:m%d@x" % _n[0]


def mail(kind, date, company, role="", subject=None, **kw):
    e = {"key": key(), "date": date, "kind": kind, "company": company, "role": role,
         "subject": subject if subject is not None else "Thank you for applying", "link": "https://mail.example/x",
         "account": "me@example.test", "platform": "", "source": "mail", "uncertain": False}
    e.update(kw)
    return e


def report(date, company, role, link=""):
    return {"key": "reported:%s:%s:%s" % (TR.company_key(company), TR.company_key(role), date), "date": date,
            "kind": "applied", "company": company, "role": role, "subject": "Reported: applied", "link": link,
            "account": "", "platform": "", "source": "reported", "uncertain": False}


def app(aid, company, role, *events, **kw):
    a = {"id": aid, "company": company, "role": role, "created": min(e["date"] for e in events),
         "events": sorted(events, key=TR._event_order), "manual": {}, "note": ""}
    a.update(kw)
    return a


def tracker(*apps):
    d = {"apps": list(apps), "seen": {}, "history": {}}
    for a in apps:
        for e in a["events"]:
            d["seen"][e["key"]] = a["id"]
    return d


def find(d, aid):
    return TR.find(d, aid)


def backed(a):
    return [e for e in a["events"] if e["source"] == "mail"]


class ReadingPostings(unittest.TestCase):
    def test_posting_numbers(self):
        self.assertEqual(C.posting_ids("https://acme.wd5.myworkdayjobs.com/Careers/job/NYC/Intern--Data_JR-202621508",
                                       link=True), {"202621508"})
        self.assertEqual(C.posting_ids("https://jobs.lever.co/glimmer/860a839a-5be3-44dc-916f-eb2e71d67d72/apply",
                                       link=True), {"860a839a-5be3-44dc-916f-eb2e71d67d72"})
        self.assertEqual(C.posting_ids("https://phf.tbe.taleo.net/ats/careers/v2/viewRequisition?org=X&cws=41&rid=10431",
                                       link=True), {"10431"})
        self.assertEqual(C.posting_ids("Acme - #10431 CDS Intern - InfoSec AI/ML - Applicant update"), {"10431"})
        self.assertEqual(C.posting_ids("Data Scientist, Platform AI (Job number: 200060965)"), {"200060965"})
        self.assertEqual(C.posting_ids("Summer Internship Program 2027 - Data Science Intern (2026-14207)"),
                         {"202614207", "14207"})
        self.assertEqual(C.posting_ids("Interview on 2026-11-20 for the Summer 2027 internship"), set())

    def test_the_employer_a_link_names(self):
        cases = {"https://jobs.lever.co/glimmergroup/860a839a-5be3/apply": "glimmergroup",
                 "https://halcyon.wd3.myworkdayjobs.com/HAL-A2O/job/x_R1": "halcyon",
                 "https://firstmeridian.jibeapply.com/jobs/35709?icims=1": "firstmeridian",
                 "https://careers-cormack.icims.com/jobs/4109/job": "cormack",
                 "https://boards.greenhouse.io/flagstoneinc/jobs/8782467002": "flagstoneinc",
                 "https://careers.westwardnuclear.com/job/Intern/1434869300/": "westwardnuclear",
                 "https://jobs.gusto.com/postings/vecta-applied-scientist-intern": "",
                 "https://recruiting.paylocity.com/Recruiting/Jobs/Details/4537849": "",
                 "https://recruiting2.ultipro.com/GLB1013GLBX/JobBoard/7f1c/OpportunityDetail?opportunityId=x": "",
                 "": ""}
        for link, want in cases.items():
            self.assertEqual(C.posting_tenant(link), want, link)

    def test_same_employer(self):
        self.assertEqual(C.company_links(["Sparkly"], {"glimmergroup"}, "Glimmer Group"), "posting")
        self.assertEqual(C.company_links(["First Meridian BancShares"], set(), "First Meridian Bank"), "words")
        self.assertEqual(C.company_links(["The Daily Ledger"], set(), "Dailyledger"), "name")      # one key
        self.assertEqual(C.company_links(["The North York Herald"], set(), "Nyherald",
                                         "North York Herald - Backend Engineering Intern"), "spelled")
        self.assertEqual(C.company_links(["Apriko Bio"], set(), "Flagstone Pioneering", "",
                                         "Flagstone Pioneering ML Internship"), "spelled")
        self.assertEqual(C.company_links(["General Widgets"], set(), "General Dynamo"), "")
        self.assertEqual(C.company_links(["American Pines Investments"], set(), "Harbor Investments"), "")


class FittingRoles(unittest.TestCase):
    def test_role_fit(self):
        self.assertEqual(C.role_fit("Simulation Intern - Software Engineer - Autonomous Vehicle: Simulation",
                                    "2027 Summer Intern - Software Engineer, Autonomous Vehicle: Simulation"), 1.0)
        self.assertLess(C.role_fit("Simulation Intern - Software Engineer - Autonomous Vehicle: Simulation",
                                   "2027 Summer Intern - AI/ML Engineer, Autonomous Vehicle: Simulation"), 0.7)
        self.assertEqual(C.role_fit("Data Scientist Intern", "excited to have your application for Data Scientist Intern"), 1.0)
        self.assertEqual(C.role_fit("Applied AI Intern", "2027 Summer Intern - Applied AI (Raleigh, NC)"), 1.0)
        # One shared word that is all of the shorter name is not a fit.
        self.assertLess(C.role_fit("2027 Summer Internship Program - AI Intern", "Full Stack AI Development Intern-1"), 0.3)
        self.assertEqual(C.role_fit("Backend Engineer Intern", "Daily Ledger - Backend Engineering Intern",
                                    drop={"daily", "ledger"}), 1.0)
        self.assertIsNone(C.role_fit("", "Software Engineer Intern"))


class Reconcile(unittest.TestCase):
    def run_it(self, d):
        before = copy.deepcopy(d)
        out = C.reconcile(d, today="2026-11-17")
        again = copy.deepcopy(d)
        self.assertEqual(C.reconcile(again, today="2026-11-17"), {"merged": [], "moved": [], "duplicates": []},
                         "a second run changes nothing")
        self.assertEqual(again, d)
        return before, out

    def test_a_record_signed_with_the_parents_name_joins_the_report(self):
        d = tracker(app("r1", "Sparkly", "Data Scientist Intern",
                        report(DAY, "Sparkly", "Data Scientist Intern",
                               "https://jobs.lever.co/glimmergroup/573621f6-9931-4e39-840a-1d04171be2ff/apply")),
                    app("m1", "Glimmer Group", "excited to have your application for Data Scientist Intern",
                        mail("applied", DAY, "Glimmer Group", "excited to have your application for Data Scientist Intern"),
                        mail("applied", DAY, "Glimmer Group", "Data Scientist Intern",
                             subject="Thank you for your application to Glimmer Group")))
        _, out = self.run_it(d)
        self.assertEqual([a["id"] for a in d["apps"]], ["r1"])
        r1 = find(d, "r1")
        self.assertEqual(len(backed(r1)), 2)
        self.assertTrue(all(e["matched"]["by"] == "reconcile" for e in backed(r1)))
        self.assertIn("Glimmer Group", out["merged"][0]["why"])
        self.assertEqual(TR.evidence(r1)["step"], "received")
        self.assertTrue(TR.evidence(r1)["auto"])
        self.assertEqual({d["seen"][e["key"]] for e in backed(r1)}, {"r1"})

    def test_a_record_that_spells_the_employer_out_joins_the_report(self):
        d = tracker(app("r1", "The North York Herald", "Backend Engineer Intern",
                        report(DAY, "The North York Herald", "Backend Engineer Intern")),
                    app("r2", "The North York Herald", "Full-Stack Engineer Intern",
                        report(DAY, "The North York Herald", "Full-Stack Engineer Intern")),
                    app("m1", "Nyherald", "North York Herald - Full-Stack Engineering Intern",
                        mail("applied", DAY, "Nyherald", "North York Herald - Full-Stack Engineering Intern")),
                    app("m2", "Nyherald", "North York Herald - Backend Engineering Intern",
                        mail("applied", DAY, "Nyherald", "North York Herald - Backend Engineering Intern")))
        self.run_it(d)
        self.assertEqual(sorted(a["id"] for a in d["apps"]), ["r1", "r2"])
        self.assertIn("Backend", backed(find(d, "r1"))[0]["role"])
        self.assertIn("Full-Stack", backed(find(d, "r2"))[0]["role"])

    def test_confirmations_piled_on_one_record_go_to_their_own_applications(self):
        pile = app("m1", "Acme Motors", "2027 Summer Intern - Digital Product: Software Engineering",
                   mail("applied", "2026-09-23", "Acme Motors", "2027 Summer Intern - Digital Product: Software Engineering"),
                   mail("rejection", "2026-09-25", "Acme Motors", "2027 Summer Intern - Digital Product: Software Engineering"),
                   mail("applied", "2026-10-02", "Acme Motors", "2027 Summer Intern - Software Engineer, Autonomous Vehicle: Simulation", uncertain=True),
                   mail("applied", "2026-10-02", "Acme Motors", "2027 Summer Intern - AI/ML Engineer, Autonomous Vehicle: Simulation", uncertain=True),
                   mail("applied", "2026-10-09", "Acme Motors", "2027 Summer Intern, AI/ML Engineer, Mapping", uncertain=True))
        d = tracker(pile,
                    app("r1", "Acme Motors", "Simulation Intern - Software Engineer - Autonomous Vehicle: Simulation",
                        report("2026-10-03", "Acme Motors", "Simulation Intern - Software Engineer - Autonomous Vehicle: Simulation")),
                    app("r2", "Acme Motors", "AI/ML Engineer Intern - Autonomous Vehicle: Simulation",
                        report("2026-10-03", "Acme Motors", "AI/ML Engineer Intern - Autonomous Vehicle: Simulation")),
                    app("r3", "Acme Motors", "AI/ML Engineer Intern - Mapping",
                        report("2026-10-09", "Acme Motors", "AI/ML Engineer Intern - Mapping")))
        _, out = self.run_it(d)
        self.assertEqual(len(out["moved"]), 3)
        self.assertIn("Software Engineer, Autonomous", backed(find(d, "r1"))[0]["role"])
        self.assertIn("AI/ML Engineer, Autonomous", backed(find(d, "r2"))[0]["role"])
        self.assertIn("Mapping", backed(find(d, "r3"))[0]["role"])
        rest = find(d, "m1")
        self.assertEqual([e["kind"] for e in rest["events"]], ["applied", "rejection"])     # its own stay
        self.assertTrue(all(not e["uncertain"] for e in backed(find(d, "r1"))))

    def test_a_second_confirmation_weeks_later_is_the_reported_one(self):
        d = tracker(app("m1", "Amazing", "Software Development Engineer Intern - Summer 2027 (USA)",
                        mail("applied", "2026-09-18", "Amazing", "Software Development Engineer Intern - Summer 2027 (USA)"),
                        mail("oa", "2026-10-09", "Amazing", "Software Development Engineer Intern - Summer 2027 (USA)"),
                        mail("applied", "2026-10-24", "Amazing", "Software Development Engineer Intern, Cloud Database - 2027 (US)")),
                    app("r1", "Amazing", "Software Development Engineer Intern, Cloud Database - 2027 (US)",
                        report("2026-10-24", "Amazing", "Software Development Engineer Intern, Cloud Database - 2027 (US)")))
        self.run_it(d)
        self.assertEqual([e["date"] for e in backed(find(d, "r1"))], ["2026-10-24"])
        self.assertEqual([e["kind"] for e in backed(find(d, "m1"))], ["applied", "oa"])

    def test_an_email_that_names_a_posting_number_goes_to_that_posting(self):
        taleo = "https://x.tbe.taleo.net/ats/careers/v2/viewRequisition?org=WH&cws=41&rid=%s"
        d = tracker(app("r1", "Warehouse Co", "Warehouse Digital Services Intern - InfoSec AI/ML",
                        mail("applied", "2026-11-03", "Warehouse Co", "WDS Intern - InfoSec AI/ML"),
                        mail("rejection", "2026-11-04", "Warehouse Co", "#10477 WDS Intern",
                             subject="Warehouse Co - #10477 WDS Intern - Software Engineer - IT Retail Media - Applicant update"),
                        report("2026-11-05", "Warehouse Co", "Warehouse Digital Services Intern - InfoSec AI/ML", taleo % "10431")),
                    app("r2", "Warehouse Co", "WDS Intern - Software Engineer - IT Retail Media",
                        mail("applied", "2026-11-03", "Warehouse Co", "WDS Intern - Software Engineer - IT Retail Media"),
                        mail("rejection", "2026-11-04", "Warehouse Co", "#10431 WDS Intern",
                             subject="Warehouse Co - #10431 WDS Intern - InfoSec AI/ML - Applicant update"),
                        report("2026-11-05", "Warehouse Co", "WDS Intern - Software Engineer - IT Retail Media", taleo % "10477")))
        _, out = self.run_it(d)
        self.assertEqual(len(out["moved"]), 2)
        self.assertIn("#10431", [e for e in backed(find(d, "r1")) if e["kind"] == "rejection"][0]["subject"])
        self.assertIn("#10477", [e for e in backed(find(d, "r2")) if e["kind"] == "rejection"][0]["subject"])
        self.assertIn("posting 10431", [e for e in backed(find(d, "r1")) if e["kind"] == "rejection"][0]["matched"]["why"])

    def test_the_same_posting_reported_twice_joins_the_record_with_its_mail(self):
        link = "https://jobs.lever.co/glimmergroup/860a839a-5be3-44dc-916f-eb2e71d67d72"
        d = tracker(app("r1", "Sparkly", "Machine Learning Engineer Intern",
                        report(DAY, "Sparkly", "Machine Learning Engineer Intern", link + "/apply")),
                    app("m1", "Glimmer Group", "Machine Learning Engineer Intern",
                        mail("applied", DAY, "Glimmer Group", "Machine Learning Engineer Intern"),
                        report("2026-11-13", "Glimmer Group", "Machine Learning Engineer Intern", link)),
                    app("r2", "Towerline", "Quant Developer Intern",
                        report(DAY, "Towerline", "Quant Developer Intern", "https://www.towerline.com/open-positions/?gh_jid=8044334")),
                    app("m2", "Towerline", "Quant Trader Intern",
                        report(DAY, "Towerline", "Quant Trader Intern", "https://www.towerline.com/open-positions/?gh_jid=8024128"),
                        mail("applied", DAY, "Towerline", "Quant Trader Intern")))
        _, out = self.run_it(d)
        self.assertEqual(len(out["duplicates"]), 1)
        self.assertIsNone(find(d, "r1"))
        self.assertIsNotNone(find(d, "r2"), "two gh_jid's on one careers page are two postings")

    def test_roles_that_disagree_are_offered_not_filed(self):
        d = tracker(app("r1", "Datacorp", "Data Science Intern - Summer 2027 - Program",
                        report("2026-10-08", "Datacorp", "Data Science Intern - Summer 2027 - Program")),
                    app("m1", "Datacorp", "Summer 2027 AI Engineer Intern",
                        mail("applied", "2026-10-07", "Datacorp", "Summer 2027 AI Engineer Intern")))
        _, out = self.run_it(d)
        self.assertEqual(out, {"merged": [], "moved": [], "duplicates": []})
        sug = C.suggestions(d)
        self.assertEqual([s["id"] for s in sug["r1"]], ["m1"])
        C.dismiss(d, "r1", sug["r1"][0]["ref"])
        self.assertEqual(C.suggestions(d), {})

    def test_two_records_that_fit_equally_are_a_tie(self):
        d = tracker(app("r1", "Fivefold", "Software Developer Intern", report("2026-10-09", "Fivefold", "Software Developer Intern")),
                    app("m1", "Fivefold", "Software Developer Intern (San Jose, CA)",
                        mail("applied", "2026-10-08", "Fivefold", "Software Developer Intern (San Jose, CA)")),
                    app("m2", "Fivefold", "Software Developer Intern (Seattle, WA)",
                        mail("applied", "2026-10-08", "Fivefold", "Software Developer Intern (Seattle, WA)")))
        _, out = self.run_it(d)
        self.assertEqual(out["merged"], [])
        self.assertEqual(sorted(s["id"] for s in C.suggestions(d)["r1"]), ["m1", "m2"])

    def test_what_was_done_by_hand_stays(self):
        moved = mail("applied", DAY, "Hooli", "Data Analyst Intern", moved=True)
        d = tracker(app("r1", "Hooli", "Data Analyst Intern", report(DAY, "Hooli", "Data Analyst Intern")),
                    app("m1", "Hooli", "Software Engineer Intern", mail("applied", DAY, "Hooli", "Software Engineer Intern"), moved),
                    app("m2", "Hooli", "Data Analyst Intern", mail("applied", DAY, "Hooli", "Data Analyst Intern"),
                        manual={"role": "Data Analyst Intern"}),
                    app("m3", "Hooli", "Data Analyst Intern", mail("applied", DAY, "Hooli", "Data Analyst Intern"), note="mine"))
        before, out = self.run_it(d)
        self.assertEqual(out, {"merged": [], "moved": [], "duplicates": []})
        self.assertEqual(before, d)

    def test_a_spare_confirmation_naming_no_role_is_a_guess(self):
        d = tracker(app("m1", "Talus", "", mail("applied", "2026-09-11", "Talus", ""), mail("applied", "2026-09-11", "Talus", "")),
                    app("r1", "Talus", "", report("2026-09-11", "Talus", "")))
        _, out = self.run_it(d)
        self.assertEqual(len(out["moved"]), 1)
        e = backed(find(d, "r1"))[0]
        self.assertTrue(e["uncertain"])
        self.assertTrue(TR.derive(find(d, "r1"))["uncertain"])       # the panel's "check" flag
        self.assertEqual(len(backed(find(d, "m1"))), 1)

    def test_later_mail_follows_the_confirmation(self):
        d = tracker(app("m1", "Carewell", "2027 Summer Internship Program - Full Stack AI Development Intern-1",
                        mail("applied", "2026-10-30", "Carewell", "2027 Summer Internship Program - Full Stack AI Development Intern-1"),
                        mail("applied", "2026-10-30", "Carewell", "2027 Summer Internship Program - AI Intern"),
                        mail("rejection", "2026-11-02", "Carewell", "2027 Summer Internship Program - AI Intern"),
                        mail("rejection", "2026-11-02", "Carewell", "2027 Summer Internship Program - Full Stack AI Development Intern-1")),
                    app("r1", "Carewell", "2027 Summer Internship Program - AI Intern",
                        report("2026-10-30", "Carewell", "2027 Summer Internship Program - AI Intern")))
        self.run_it(d)
        self.assertEqual([e["kind"] for e in backed(find(d, "r1"))], ["applied", "rejection"])
        self.assertEqual(TR.evidence(find(d, "r1"))["step"], "ended")
        self.assertEqual([e["kind"] for e in backed(find(d, "m1"))], ["applied", "rejection"])

    def test_mail_from_long_before_the_report_is_another_application(self):
        d = tracker(app("r1", "Banco", "Machine Learning Summer Associate - NLP",
                        report("2026-10-22", "Banco", "Machine Learning Summer Associate - NLP")),
                    app("m1", "Banco", "Machine Learning Summer Associate",
                        mail("applied", "2026-09-19", "Banco", "Machine Learning Summer Associate"),
                        mail("rejection", "2026-09-23", "Banco", "Machine Learning Summer Associate")))
        _, out = self.run_it(d)
        self.assertEqual(out["merged"], [])


class LookupTargets(unittest.TestCase):
    def test_what_check_mail_looks_for(self):
        d = tracker(app("r1", "Paypath", "Software Engineer Intern",
                        report("2026-11-05", "Paypath", "Software Engineer Intern", "https://paypath.wd1.myworkdayjobs.com/jobs/job/x_R0145")),
                    app("r2", "Old Corp", "Analyst Intern", report("2026-03-01", "Old Corp", "Analyst Intern")),
                    app("r3", "Handy", "Intern", report("2026-11-05", "Handy", "Intern"), manual={"confirm": "yes"}),
                    app("m1", "Mailco", "Intern", mail("applied", "2026-11-05", "Mailco", "Intern")))
        t = C.lookup_targets(d, today="2026-11-17")
        self.assertEqual([x["id"] for x in t], ["r1"])
        self.assertEqual(t[0]["terms"], ["Paypath"])
        self.assertEqual((t[0]["since"], t[0]["until"]), ("2026-10-29", "2026-11-18"))
        C.note_lookups(d, {"r1": {"on": "2026-11-17", "since": "2026-10-29", "until": "2026-11-18", "searched": 4, "found": 0}})
        self.assertEqual(find(d, "r1")["lookup"]["version"], C.LOOKUP_VERSION)
        self.assertEqual(C.lookup_targets(d, today="2026-11-18"), [])
        # Looked for the day after the report: once more after a week, for a late confirmation.
        d2 = tracker(app("r1", "Paypath", "Software Engineer Intern", report("2026-11-10", "Paypath", "Software Engineer Intern")))
        C.note_lookups(d2, {"r1": {"on": "2026-11-11", "since": "", "until": "", "searched": 0, "found": 0}})
        self.assertEqual(C.lookup_targets(d2, today="2026-11-15"), [])
        self.assertEqual([x["id"] for x in C.lookup_targets(d2, today="2026-11-17")], ["r1"])

    def test_found_mail_must_be_about_the_employer(self):
        t = {"names": ["Sparkly"], "slugs": ["glimmergroup"], "roles": ["Data Scientist Intern"]}
        self.assertTrue(C.found_for(t, {"company": "Glimmer Group", "role": "Data Scientist Intern", "title": ""}))
        self.assertFalse(C.found_for(t, {"company": "Newsletter Weekly", "role": "", "title": "Sparkly deals"}))


if __name__ == "__main__":
    unittest.main()
