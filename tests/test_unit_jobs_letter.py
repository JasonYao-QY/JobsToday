# -*- coding: utf-8 -*-
"""jobs/letter.py: the house-style checks, reading the model's answer, and what the prompt carries.

problems() is what decides whether a draft goes back for a rewrite, so each tell he strikes out of drafts
is pinned here, along with a letter that has none. The model is a fake transport: no key, no network.
Every person, company and number is invented.
"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import letter             # noqa: E402

CLEAN = """Dear Hiring Team,

Last summer a sorting line I was checking kept sending about one parcel in twelve to the wrong bin.
Everyone assumed the scanner was at fault. I traced it to a units mix-up in a shared label service that had
never been tested, shipped the fix, and compared it line by line with a hand count. Misroutes fell from 8.3
to 0.4 percent. Your posting describes catching bad data before it reaches a model, which is the part of
that summer I liked most.

Most of my time there went into measurement. A per-stage error study showed which step of the line caused
which share of the misroutes, and a seeded harness let anyone rerun a number and get the same answer.
Arguments about the line got short once that existed, and the team started asking for the harness on
projects that had nothing to do with parcels. That reuse is what I would want my work on your team to earn
as well.

Earlier, on a small lending team, I explained month-to-month score changes, so partner banks could see
why a score moved. A score nobody can read is one nobody uses, however good it looks on a chart.

Options data is new to me, and your desk's conventions would be too. Learning from documentation and from
the people nearby is something I do quickly.

My program finishes in May 2028, and the full summer 2027 term is open for this internship. Thank you for
reading; I would be glad to talk.

Best,
Qingyuan Yao"""

# The same kind of facts written as a report: accurate, and cold. Each mark of that is a problem.
REPORT = """Dear Hiring Team,

The posting describes a data team that checks sensor data before it reaches a model. At a parcel company
the work was building checks for a sorting line that sent one parcel in twelve to the wrong bin. A units
mix-up in a shared label service was traced and fixed, and misroutes fell from 8.3 to 0.4 percent.

On a small lending team the task was explaining month-to-month score changes for partner banks. The
scores were made readable by binning them.

The posting lists Spark, which is not on the resume. The candidate can work the full summer 2027 term.

I would be glad to talk.

Best,
Qingyuan Yao"""


def swap(old, new, text=CLEAN):
    assert old in text, old
    return text.replace(old, new)


class HouseStyle(unittest.TestCase):

    def test_a_plain_letter_has_no_problems(self):
        self.assertEqual(letter.problems(CLEAN), [])

    def test_each_tell_is_named(self):
        cases = [
            (swap("which is the part of\nthat summer I liked most.",
                  "and I'm drawn to that kind of work."), "stock phrasing"),
            (swap("Most of my time", "Moreover, most of my time"), "Moreover, Furthermore or Additionally"),
            (swap("Arguments about the line got short", "Who wants long arguments? They got short"),
             "rhetorical question"),
            (swap("Misroutes fell from", "The result: misroutes fell from"), "colon"),
            (swap("A score nobody can read", "It was not just a model but a product, and a score nobody can read"),
             "not just"),
            (swap("Everyone assumed the scanner was at fault.", "I checked it. I doubted it. I opened it."),
             'three or more sentences in a row starting with "I"'),
            (swap("shipped the fix,", "shipped the fix — then"), "dash"),
            (swap("Best,\nQingyuan Yao", "Best,\nQY"), 'not signed "Qingyuan Yao"'),
            (swap("Dear Hiring Team,\n\n", ""), 'no "Dear ...," line'),
        ]
        for text, want in cases:
            with self.subTest(want=want):
                found = letter.problems(text)
                self.assertTrue(any(want in p for p in found), found)

    def test_the_new_stock_words_are_whole_words(self):
        for word in ("robust", "dynamic", "seamless", "keen", "honed", "showcase", "spearheaded", "thrive",
                     "invaluable", "testament", "resonates", "eager to", "at the intersection of"):
            with self.subTest(word=word):
                text = swap("A score nobody can read", "It felt %s. A score nobody can read" % word)
                self.assertTrue([p for p in letter.problems(text) if word in p], word)
        # A longer word that contains one is not that word.
        text = swap("A score nobody can read", "We tested robustness and dynamics. A score nobody can read")
        self.assertFalse([p for p in letter.problems(text) if "stock" in p])

    def test_a_closing_that_restates_the_opening(self):
        text = swap("My program finishes in May 2028, and the full summer 2027 term is open for this internship. "
                    "Thank you for\nreading; I would be glad to talk.",
                    "A sorting line sending parcels to the wrong bin, traced to a units mix-up in a shared label "
                    "service that had never been tested, is the kind of data problem I want.")
        self.assertIn("the closing restates the opening", letter.problems(text))

    def test_length_counts_the_body_only(self):
        short = "Dear Hiring Team,\n\nI build things.\n\nBest,\nQingyuan Yao"
        self.assertTrue(any(p.startswith("too short at 3 words") for p in letter.problems(short)))
        long_ = swap("I would be glad to talk.", "I would be glad to talk. " + "More words here. " * 40)
        self.assertTrue(any(p.startswith("too long") for p in letter.problems(long_)))

    def test_the_do_not_cite_list_is_checked(self):
        avoid = letter.do_not_cite({"do_not_cite": [{"id": "acc", "claim": "The 99.9% figure",
                                                     "patterns": [r"99\.9"]}]})
        text = swap("fell from 8.3\nto 0.4 percent", "fell by 99.9%")
        self.assertIn("cites something on the do-not-cite list: The 99.9% figure", letter.problems(text, avoid))

    def test_a_report_is_not_a_letter(self):
        found = letter.problems(REPORT)
        for want in ("says what he wants", '"the posting"', '"the work"'):
            with self.subTest(want=want):
                self.assertTrue(any(want in p for p in found), found)

    def test_a_letter_need_not_say_you(self):
        """Required until 2026-11-13. The letter he liked names the company and never says "you"."""
        self.assertEqual(letter.problems(PLAIN), [])
        self.assertNotRegex(PLAIN.replace("Thank you for your consideration.", ""), r"\b[Yy]ou")

    def test_a_letter_full_of_figures_reads_like_the_resume(self):
        text = swap("A score nobody can read", "Scores moved 4.2% a month, across 31 banks and 2M+ loans, "
                    "and 12 of them asked for a 3x faster refresh. A score nobody can read")
        found = letter.problems(text)
        self.assertTrue([p for p in found if p.startswith("too many figures (7)")], found)
        # Years and numbers inside names are not figures.
        named = swap("A score nobody can read", "AP28, bop24 and A6 ran from 2024 to 2026. A score nobody can read")
        self.assertFalse([p for p in letter.problems(named) if "figures" in p])

    def test_wanting_it_only_in_the_closing_paragraph_still_reads_as_a_report(self):
        text = swap("which is the part of\nthat summer I liked most.", "which took most of that summer.")
        text = swap("That reuse is what I would want my work on your team to earn\nas well.",
                    "That reuse is what my work on your team should earn as well.", text)
        self.assertIn("I would be glad to talk", text)
        found = letter.problems(text)
        self.assertTrue([p for p in found if "says what he wants" in p], found)


# A letter in the shape he chose on 2026-11-13 (version 4): Dear <Company> team, the plain opening line,
# three paragraphs, Sincerely. Invented company, invented work.
PLAIN = """Dear Globex team,

I'm excited to apply for the Data Engineering Intern role. At a parcel company last summer, I built
checks in Python and SQL for the data feeding a sorting line, so bad labels were caught before they
reached the routing model. I also traced a units mix-up in a shared label service and shipped the fix,
which gave me a feel for how small data errors turn into real problems for the people downstream.

I enjoy moving from a vague problem to a working tool and then measuring whether it actually helped.
On a small lending team, I explained month-to-month score changes so partner banks could see why a
score moved. That taught me to write results for the people who use them. I'd bring the same care to
Globex's work keeping freight data clean and trustworthy.

I'm currently pursuing a master's in Computer Science at Analytical University and would
welcome the opportunity to contribute to Globex's data team. Thank you for your consideration.

Sincerely,
Qingyuan Yao"""


class TheShapeHeChose(unittest.TestCase):
    """Version 4: the letter he wrote and liked is the model, and the checks stop fighting it."""

    def test_a_letter_in_that_shape_is_clean(self):
        self.assertEqual(letter.problems(PLAIN), [])

    def test_the_plain_opening_and_close_are_not_stock(self):
        for ok in ("I'm excited to apply for the Data Engineering Intern role.",
                   "I am excited to apply for this role.", "would welcome the opportunity"):
            with self.subTest(ok=ok):
                self.assertFalse(any("stock" in p for p in letter.problems(body_with(ok))))

    def test_the_i_run_resets_at_a_paragraph(self):
        # PLAIN's second paragraph ends with "I'd", and the third starts with "I'm": two paragraphs, no run.
        self.assertFalse([p for p in letter.problems(PLAIN) if "in a row" in p])
        three = PLAIN.replace("On a small lending team, I explained", "I worked on a lending team. I explained")
        three = three.replace("That taught me", "I learned", 1)
        self.assertTrue([p for p in letter.problems(three) if "in a row" in p])

    def test_the_prompt_carries_his_letter_and_its_shape(self):
        self.assertEqual(letter.PROMPT_VERSION, 4)
        self.assertIn("Dear Northlake Health team,", letter.SYSTEM)
        self.assertIn("Sincerely,", letter.SYSTEM)
        self.assertIn("I'm excited to apply for the <role>", letter.SYSTEM)
        self.assertIn("170 to 230 words", letter.SYSTEM)
        # His letter breaks two of his own rules, and the checks still catch exactly those two.
        found = letter.problems(letter.EXAMPLE)
        self.assertEqual(len(found), 2, found)
        self.assertTrue(any("colon" in p for p in found) and any("parallel" in p for p in found))


class TheAnswer(unittest.TestCase):

    def test_json_with_picks(self):
        raw = json.dumps({"picks": [{"experience": "label fix", "why": "same kind of data problem."}],
                          "letter": "Dear Hiring Team,\n\nHello.\n\nQingyuan Yao"})
        text, picks = letter.parse_answer(raw)
        self.assertTrue(text.startswith("Dear Hiring Team,"))
        self.assertEqual(picks, [{"experience": "label fix", "why": "same kind of data problem."}])

    def test_a_fenced_answer_and_a_plain_one(self):
        fenced = "```json\n" + json.dumps({"picks": [], "letter": "Dear X,\n\nHi.\n\nQingyuan Yao"}) + "\n```"
        self.assertEqual(letter.parse_answer(fenced), ("Dear X,\n\nHi.\n\nQingyuan Yao", []))
        self.assertEqual(letter.parse_answer("Dear X,\n\nJust a letter."), ("Dear X,\n\nJust a letter.", []))


PROFILE = {
    "shared": ["Ada Lovelace | ada@example.test", "Availability: summer 2027"],
    "variants": {
        "Data": ["Engine Works: ran a per-stage error study on the sorting line",
                 "Credit Co: explained month-to-month score changes for partner banks"],
        "SWE": ["Engine Works: ran a per-stage error study on the sorting line",
                "Project Note G: computed Bernoulli numbers for the Analytical Engine"],
    },
    "do_not_cite": [{"id": "gpa", "claim": "Any GPA figure", "patterns": [r"\bGPA\b"]}],
}


class TheWriter(unittest.TestCase):

    def run_writer(self, answers):
        sent = []

        def transport(payload):
            sent.append(payload)
            return {"content": [{"type": "text", "text": answers[min(len(sent), len(answers)) - 1]}]}
        out = letter.Writer("test-key", transport=transport).write(
            {"company": "Globex", "title": "Data Scientist Intern", "city": "NYC", "url": "https://example.test/1"},
            "We want someone who checks data before it reaches a model.", PROFILE, "Data")
        return out, sent

    def test_the_prompt_carries_the_resume_first_then_the_backup_then_the_do_not_cite_list(self):
        out, sent = self.run_writer([json.dumps({"picks": [{"experience": "error study", "why": "same work."}],
                                                 "letter": CLEAN})])
        user = sent[0]["messages"][0]["content"]
        self.assertLess(user.index("explained month-to-month score changes"), user.index("Backup facts"))
        self.assertIn("Project Note G: computed Bernoulli numbers", user.split("Backup facts", 1)[1])
        self.assertEqual(user.count("ran a per-stage error study"), 1)        # not repeated as backup
        self.assertIn("Any GPA figure", user)
        self.assertEqual(sent[0]["model"], "claude-opus-5-5")
        self.assertGreaterEqual(sent[0]["max_tokens"], 8000)       # room to think and still finish
        self.assertEqual((out["problems"], out["retried"], out["prompt"]), ([], False, letter.PROMPT_VERSION))
        self.assertEqual(out["picks"], [{"experience": "error study", "why": "same work."}])
        self.assertEqual(out["text"], CLEAN)

    def test_a_draft_with_problems_goes_back_once_and_the_second_is_kept(self):
        bad = swap("Most of my time", "Moreover, most of my time")
        out, sent = self.run_writer([json.dumps({"picks": [], "letter": bad}),
                                     json.dumps({"picks": [{"experience": "x", "why": "y"}], "letter": CLEAN})])
        self.assertEqual(len(sent), 2)
        self.assertIn("Moreover, Furthermore or Additionally", sent[1]["messages"][-1]["content"])
        self.assertTrue(out["retried"])
        self.assertEqual((out["text"], out["problems"]), (CLEAN, []))


def body_with(extra):
    """CLEAN with `extra` added to its last paragraph, so the signature stays the last line."""
    return swap("I would be glad to talk.", "I would be glad to talk. " + extra)


class MoreTells(unittest.TestCase):
    """The first version of these checks, kept: every dash a clause hides behind, the stock openers, and the
    three-item rhythm, which is a tell when it repeats and ordinary writing when it does not."""

    def test_dashes_standing_in_for_a_clause(self):
        for bad in ["I built the pipeline — it worked well — and shipped it.",
                    "I built the pipeline -- it worked well.",
                    "the fix – a one line change – held up"]:
            with self.subTest(bad=bad):
                self.assertIn("dash", " ".join(letter.problems(body_with(bad))))

    def test_stock_openers_and_filler(self):
        for bad in ["I am thrilled to apply for this role.",
                    "I am writing to express my interest in the position.",
                    "I am deeply passionate about distributed systems.",
                    "My background aligns perfectly with your needs."]:
            with self.subTest(bad=bad):
                self.assertTrue(any("stock" in p for p in letter.problems(body_with(bad))))

    def test_three_item_parallel_rhythm(self):
        triads = ("We worked on data pipelines, model training, and evaluation harnesses. "
                  "The team cared about correctness, clarity, and speed. "
                  "The work spanned research, engineering, and operations.")
        self.assertTrue(any("parallel" in p for p in letter.problems(body_with(triads))))

    def test_one_list_is_allowed_and_a_second_is_not(self):
        # CLEAN has one already ("traced it ..., shipped the fix, and compared it ..."), which is fine.
        self.assertEqual(letter.problems(CLEAN), [])
        self.assertTrue(any("parallel" in p for p in letter.problems(body_with("Python, Go, and SQL were the "
                                                                              "tools there."))))


def json_of(x):
    return json.dumps(x)


class Prompting(unittest.TestCase):
    def setUp(self):
        self.profile = {"name": "Qingyuan Yao", "shared": ["Analytica MS, May 2028"],
                        "variants": {"SWE": ["Initech: F1 0.91"], "Data": ["Globex: AUC +9%"]}}
        self.entry = {"company": "Norvia", "title": "Software Engineer Intern", "city": "NYC",
                      "url": "https://example.com/j"}

    def test_the_chosen_variant_leads_and_the_others_are_only_backup(self):
        """A letter is built on the resume he is actually sending; the other variants are there to fill a gap."""
        seen = {}
        w = letter.Writer("k", transport=lambda p: seen.update(p) or {"content": [{"type": "text", "text": CLEAN}]})
        w.write(self.entry, "posting text", self.profile, "SWE")
        user = seen["messages"][0]["content"]
        self.assertLess(user.index("Initech: F1 0.91"), user.index("Backup facts"))
        self.assertGreater(user.index("AUC +9%"), user.index("Backup facts"))
        self.assertIn("Analytica MS, May 2028", user)
        self.assertIn("Norvia", user)

    def test_an_unclean_draft_is_sent_back_once(self):
        drafts = ["Dear Team, I am excited to apply — truly. " + ("word " * 200), CLEAN]
        calls = []

        def transport(payload):
            calls.append(payload)
            return {"content": [{"type": "text", "text": drafts[len(calls) - 1]}]}

        out = letter.Writer("k", transport=transport).write(self.entry, "posting", self.profile, "SWE")
        self.assertEqual(len(calls), 2)
        self.assertTrue(out["retried"])
        self.assertEqual(out["problems"], [])
        self.assertEqual(out["text"], CLEAN.strip())
        # the second attempt is told what was wrong with the first
        self.assertIn("dash", json_of(calls[1]))

    def test_a_draft_that_stays_unclean_is_returned_with_its_problems(self):
        bad = "Dear Team, I am excited to apply. " + ("word " * 200)
        out = letter.Writer("k", transport=lambda p: {"content": [{"type": "text", "text": bad}]}).write(
            self.entry, "posting", self.profile, "SWE")
        self.assertTrue(out["problems"])
        self.assertTrue(out["text"])            # still handed over; he can edit it

    def test_the_key_never_leaves(self):
        w = letter.Writer("sk-ant-secret", transport=lambda p: {"content": [{"type": "text", "text": CLEAN}]})
        out = w.write(self.entry, "posting", self.profile, "SWE")
        self.assertNotIn("sk-ant-secret", repr(w) + json_of(out))

    def test_a_transport_error_is_reported_not_raised(self):
        def boom(payload):
            raise OSError("no network")
        out = letter.Writer("k", transport=boom).write(self.entry, "posting", self.profile, "SWE")
        self.assertIn("no network", out["error"])
        self.assertEqual(out["text"], "")


class ApiErrors(unittest.TestCase):
    """An HTTP error from the API carries the reason in its body. Reporting only "HTTP Error 400: Bad
    Request" throws away the one thing that says what to do about it."""

    def _http_error(self, code, body):
        import io
        import urllib.error
        return urllib.error.HTTPError("https://api.anthropic.com/v1/messages", code, "Bad Request",
                                      {}, io.BytesIO(body.encode("utf-8")))

    def test_the_api_message_reaches_the_tab(self):
        err = self._http_error(400, '{"type":"error","error":{"type":"invalid_request_error",'
                                    '"message":"Your credit balance is too low to access the API."}}')

        def boom(payload):
            raise err

        out = letter.Writer("k", transport=boom).write(
            {"company": "A", "title": "B"}, "posting",
            {"shared": ["x"], "variants": {"SWE": ["y"]}}, "SWE")
        self.assertIn("credit balance is too low", out["error"])
        self.assertIn("400", out["error"])

    def test_a_body_that_is_not_json_is_still_shown(self):
        def boom(payload):
            raise self._http_error(529, "overloaded")

        out = letter.Writer("k", transport=boom).write(
            {"company": "A", "title": "B"}, "posting",
            {"shared": ["x"], "variants": {"SWE": ["y"]}}, "SWE")
        self.assertIn("529", out["error"])
        self.assertIn("overloaded", out["error"])


class WithoutThePosting(unittest.TestCase):
    """A posting the fetch could not read (403 is common on job boards) leaves the letter with the resume
    and the row alone. It must not then invent what the company does: that is the same ungrounded claim
    the resume rule exists to prevent, one subject over."""

    def _prompt_for(self, posting):
        seen = {}
        w = letter.Writer("k", transport=lambda p: seen.update(p) or {
            "content": [{"type": "text", "text": CLEAN}]})
        w.write({"company": "Pinterest", "title": "Software Engineer Intern", "city": "SF"},
                posting, {"shared": ["Analytica MS"], "variants": {"SWE": ["Initech: F1 0.91"]}}, "SWE")
        return seen["messages"][0]["content"]

    def test_with_a_posting_nothing_is_said_about_its_absence(self):
        user = self._prompt_for("We are looking for an intern to work on ranking.")
        self.assertIn("ranking", user)
        self.assertNotIn("could not be read", user)

    def test_without_one_the_prompt_says_so_and_forbids_inventing_the_company(self):
        user = self._prompt_for("")
        self.assertIn("could not be read", user)
        self.assertIn("do not describe what the company does", user.lower())


class AReasonAndARewrite(unittest.TestCase):
    """Lines about him reach the prompt after the facts and before the posting, and a rewrite is asked to stay
    a letter. The transport is fake, as above."""

    def run_writer(self, answers, profile=PROFILE):
        sent = []

        def transport(payload):
            sent.append(payload)
            return {"content": [{"type": "text", "text": answers[min(len(sent), len(answers)) - 1]}]}
        out = letter.Writer("test-key", transport=transport).write(
            {"company": "Globex", "title": "Data Scientist Intern", "city": "NYC", "url": ""},
            "We want someone who checks data before it reaches a model.", profile, "Data")
        return out, sent

    def test_lines_about_him_go_after_the_facts_and_before_the_posting(self):
        profile = dict(PROFILE, about_him=["Moved from payments work toward robotics."])
        out, sent = self.run_writer([json.dumps({"picks": [], "letter": CLEAN})], profile)
        user = sent[0]["messages"][0]["content"]
        self.assertIn("- Moved from payments work toward robotics.", user)
        self.assertLess(user.index("Backup facts"), user.index("About him"))
        self.assertLess(user.index("About him"), user.index("Posting text:"))

    def test_without_lines_about_him_there_is_no_such_block(self):
        out, sent = self.run_writer([json.dumps({"picks": [], "letter": CLEAN})])
        self.assertNotIn("About him", sent[0]["messages"][0]["content"])

    def test_the_rewrite_request_asks_to_keep_it_a_letter(self):
        bad = swap("Most of my time", "Moreover, most of my time")
        out, sent = self.run_writer([json.dumps({"picks": [], "letter": bad}),
                                     json.dumps({"picks": [], "letter": CLEAN})])
        self.assertIn("without making it colder", sent[1]["messages"][-1]["content"])


class TheFileAboutHim(unittest.TestCase):

    def test_about_me_beside_the_resume_file_is_read_and_comments_skipped(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, letter.PROFILE_NAME)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"shared": [], "variants": {"SWE": []}}, f)
            self.assertEqual(letter.about_him(letter.load_profile(path)), [])
            with open(os.path.join(d, letter.ABOUT_NAME), "w", encoding="utf-8") as f:
                f.write("# why I do this work\n\n- Started in payments.\nWants to build models next.\n")
            self.assertEqual(letter.about_him(letter.load_profile(path)),
                             ["Started in payments.", "Wants to build models next."])


if __name__ == "__main__":
    unittest.main()
