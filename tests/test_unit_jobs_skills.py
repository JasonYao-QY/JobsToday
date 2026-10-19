# -*- coding: utf-8 -*-
"""jobs/skills.py: which skills to type into a Workday or Oracle Cloud application's Skills box.

Three things are pinned here. Whose skill it is: only what a resume names, any of the variants, the one
being sent first. Whether the posting names it: under the spellings postings use, and never because an
ordinary word happens to look like a skill. And the list itself: the posting's skills first (required
before preferred, earlier first), then the company's line of work, never more than the limit.
"""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import skills             # noqa: E402

# The shape of jobs-data/resume.json, with somebody else's career in it.
PROFILE = {
    "name": "Ada Lovelace",
    "shared": ["Education: Analytical University, M.S. Computer Science, expected May 2028",
               "Role: Acme Robotics, Perception Intern, May to August 2026"],
    "variants": {
        "SWE": [
            "Skills: Python, SQL, TypeScript, JavaScript, C++, Kotlin; Flask, REST, MySQL, React, "
            "Bootstrap; Docker, AWS (Cognito, S3), Kafka",
            "Acme Robotics: wrote an LLM helper for the picking arm and Flask APIs over its logs",
            "Project: an ETL job over city bus timetables, with an Expo Go build for web and iOS",
        ],
        "SWE-fin": ["Skills: Python, SQL, Go, HiveSQL, Transformers, RAG",
                    "Acme Pay: kept a ledger service running, KYC checks included"],
        "Data": ["Skills: SQL, Pandas, Spark, HiveSQL, AWS S3"],
        "AIML": ["Skills lead with model evaluation and LLM work",
                 "Project: RAG search over course notes, on ChromaDB with LangChain"],
    },
}


def names(found, **where):
    return [s["name"] for s in found if all(s[k] == v for k, v in where.items())]


def named(listed, posting):
    """The skills of a one-line resume that `posting` names."""
    profile = {"variants": {"X": ["Skills: " + listed]}}
    return names(skills.recommend(posting, profile, "X", read_from="page")["skills"], posting=True)


class FormLinks(unittest.TestCase):

    def test_oracle_cloud_has_a_skills_box_too(self):
        url = "https://abcd.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/12345"
        self.assertEqual(skills.form_of(url), "Oracle")
        self.assertFalse(skills.is_workday(url))
        self.assertEqual(skills.form_of("https://acme.wd5.myworkdayjobs.com/x/job/y"), "Workday")
        self.assertIsNone(skills.form_of("https://jobs.lever.co/acme/1"))
        self.assertIsNone(skills.form_of("https://oraclecloud.com.example.test/x"))

    def test_workday_hosts_whatever_stands_in_front(self):
        for url in ("https://acme.wd5.myworkdayjobs.com/AcmeExternalCareerSite/job/US-CA/SWE-Intern_JR1",
                    "https://initech.wd1.myworkdayjobs.com/en-us/external/job/US-CA/Intern_JR2",
                    "https://wd3.myworkdaysite.com/recruiting/globex/Globex/job/Troy/Intern_R3",
                    "https://wd5.myworkday.com/acme/d/inst/job"):
            self.assertTrue(skills.is_workday(url), url)

    def test_everything_else_is_not_workday(self):
        for url in ("https://job-boards.greenhouse.io/acme/jobs/5", "https://jobs.lever.co/acme/1",
                    "https://notmyworkdayjobs.com/x", "https://myworkdayjobs.com.example.test/x",
                    "https://example.test/?next=myworkdayjobs.com", "", None, "not a url"):
            self.assertFalse(skills.is_workday(url), url)


class WhoseSkill(unittest.TestCase):

    def test_the_variants_skills_line_comes_first_in_its_own_order(self):
        own = names(skills.inventory(PROFILE, "SWE"), own=True)
        self.assertEqual(own[:14], ["Python", "SQL", "TypeScript", "JavaScript", "C++", "Kotlin", "Flask", "REST",
                                    "MySQL", "React", "Bootstrap", "Docker", "AWS", "Kafka"])

    def test_a_parenthesised_group_is_the_skill_and_then_its_parts_last(self):
        own = names(skills.inventory(PROFILE, "SWE"), own=True)
        self.assertIn("AWS", own)
        self.assertEqual(own[-2:], ["AWS Cognito", "AWS S3"])

    def test_a_skill_named_in_a_bullet_is_his_too(self):
        own = names(skills.inventory(PROFILE, "SWE"), own=True)
        for name in ("LLM", "ETL", "iOS"):
            self.assertIn(name, own)
        self.assertLess(own.index("Kafka"), own.index("LLM"))          # after the listed ones

    def test_a_word_that_only_looks_like_a_skill_is_not_one(self):
        # "Expo Go build" is not the Go language.
        self.assertNotIn("Go", names(skills.inventory(PROFILE, "SWE"), own=True))

    def test_a_skill_only_another_variant_carries_is_his_but_not_on_this_page(self):
        inv = skills.inventory(PROFILE, "SWE")
        other = names(inv, own=False)
        for name in ("Go", "HiveSQL", "Transformers", "RAG", "Pandas"):
            self.assertIn(name, other)
        self.assertNotIn("Python", other)                              # listed once, where it was met first
        self.assertEqual(len({s["key"] for s in inv}), len(inv))

    def test_the_same_skill_under_two_spellings_is_one_skill(self):
        # "AWS S3" on the Data variant and the S3 inside "AWS (Cognito, S3)" on the SWE one.
        keys = [s["key"] for s in skills.inventory(PROFILE, "Data")]
        self.assertEqual(keys.count("S3"), 1)

    def test_a_variant_with_no_skills_list_still_has_the_skills_its_lines_name(self):
        # "Skills lead with ..." is a sentence, not a list.
        self.assertEqual(names(skills.inventory(PROFILE, "AIML"), own=True), ["LLM", "RAG", "ChromaDB", "LangChain"])

    def test_an_unknown_variant_falls_back_to_what_every_variant_shares(self):
        inv = skills.inventory(PROFILE, "Nope")
        self.assertEqual(names(inv, own=True), [])
        self.assertIn("Python", names(inv, own=False))

    def test_no_profile_no_skills(self):
        for bad in (None, {}, {"variants": "oops"}, []):
            self.assertEqual(skills.inventory(bad, "SWE"), [])


class NamedInThePosting(unittest.TestCase):

    def test_the_spellings_postings_use(self):
        for listed, posting in [
            ("PostgreSQL", "Experience with Postgres or another relational database"),
            ("JavaScript", "Strong JS fundamentals"),
            ("AWS", "Exposure to Amazon Web Services"),
            ("AWS S3", "Pipelines that land data in S3"),
            ("HiveSQL", "Queries in Hive and Presto"),
            ("Spark", "Batch jobs in PySpark"),
            ("REST", "Design RESTful APIs"),
            ("React", "Front ends in React.js"),
            ("ChakraUI", "Components built with Chakra UI"),
            ("Transformers", "Fine-tune Hugging Face models"),
            ("Transformers", "Familiarity with transformer architectures"),
            ("RAG", "Build retrieval-augmented generation systems"),
            ("C++", "Proficiency in C/C++"),
            ("Go", "Python, Go and Java"), ("Go", "services written in Go"), ("Go", "Java/Go"),
            ("Go", "Golang experience a plus"),
            ("SQL", "T-SQL stored procedures"),
        ]:
            with self.subTest(listed=listed, posting=posting):
                self.assertEqual(named(listed, posting), [listed])

    def test_an_ordinary_word_is_not_a_skill(self):
        for listed, posting in [
            ("SQL", "MySQL, PostgreSQL and NoSQL stores"),
            ("Java", "JavaScript and TypeScript"),
            ("JavaScript", "Services in Node.js"),
            ("Go", "Go above and beyond for our customers"), ("Go", "Own the go-to-market plan"),
            ("Go", "We go the extra mile"),
            ("Swift", "A swift response to incidents"), ("Swift", "SWIFT payment messages"),
            ("REST", "Work with the rest of the team"),
            ("React", "React to changing priorities"), ("React", "Mobile apps in React Native"),
            ("Spark", "Ideas that spark innovation"),
            ("HiveSQL", "A hive of activity"),
            ("Transformers", "Maintenance of power transformers"),
            ("RAG", "A rag-tag group of builders"),
            ("Git", "Projects on GitHub"),
            ("C++", "Vitamin C and coffee provided"),
        ]:
            with self.subTest(listed=listed, posting=posting):
                self.assertEqual(named(listed, posting), [])

    def test_a_skill_this_module_has_never_heard_of_is_matched_as_written(self):
        self.assertEqual(named("Tailwind CSS", "Styling with TailwindCSS"), ["Tailwind CSS"])
        self.assertEqual(named("pyannote", "Speaker diarisation with Pyannote"), ["pyannote"])
        # A short acronym keeps its capitals, so it is not found inside ordinary lower-case text.
        self.assertEqual(named("KYC", "KYC and AML checks"), ["KYC"])
        self.assertEqual(named("KYC", "a sky cycle"), [])

    def test_a_skill_from_a_bullet_is_found_under_its_long_name(self):
        found = skills.recommend("We build on large language models", PROFILE, "SWE", read_from="page")
        self.assertEqual(names(found["skills"], posting=True), ["LLM"])


class TheList(unittest.TestCase):

    POSTING = ("Requirements: SQL and Python; React on the front end; Docker and AWS in production. "
               "Nice to have: Go, Pandas.")

    def test_never_more_than_the_limit(self):
        found = skills.recommend(self.POSTING, PROFILE, "SWE", read_from="page")
        self.assertEqual(skills.LIMIT, 10)
        self.assertEqual(len(found["skills"]), 10)
        self.assertEqual(found["limit"], 10)
        self.assertEqual(len(skills.recommend(self.POSTING, PROFILE, "SWE", limit=3)["skills"]), 3)

    def test_the_postings_skills_come_first_required_before_preferred_then_the_resume(self):
        found = skills.recommend(self.POSTING, PROFILE, "SWE", read_from="page")
        self.assertEqual(names(found["skills"], posting=True),
                         ["SQL", "Python", "React", "Docker", "AWS", "Go", "Pandas"])
        self.assertEqual(names(found["skills"], posting=False), ["TypeScript", "JavaScript", "C++"])
        self.assertEqual(found["matched"], 7)
        self.assertIn("names the first 7, required before preferred", found["note"])
        self.assertIn("your SWE resume", found["note"])

    def test_a_preferred_heading_holds_until_the_next_heading_and_a_plus_counts_alone(self):
        posting = "\n".join([
            "About the team", "We build data tools in TypeScript.",
            "Preferred Qualifications:", "Experience with Docker", "Familiarity with AWS",
            "Minimum Qualifications:", "Python and SQL", "React experience is a plus.", "Strong C++ skills"])
        found = skills.recommend(posting, PROFILE, "SWE", read_from="page")
        self.assertEqual(names(found["skills"], posting=True),
                         ["TypeScript", "Python", "SQL", "C++", "Docker", "AWS", "React"])

    def test_a_skill_from_another_variant_is_offered_when_the_posting_asks_for_it_and_marked(self):
        found = skills.recommend(self.POSTING, PROFILE, "SWE", read_from="page")
        marks = {s["name"]: s["own"] for s in found["skills"]}
        self.assertIs(marks["Go"], False)
        self.assertIs(marks["Python"], True)

    def test_the_rest_is_filled_from_the_resume_being_sent_before_any_other(self):
        found = skills.recommend("We use Pandas.", PROFILE, "Data", read_from="page")
        self.assertEqual(names(found["skills"])[:5], ["Pandas", "SQL", "Spark", "HiveSQL", "AWS S3"])
        self.assertTrue(all(s["own"] for s in found["skills"][:5]))

    def test_a_posting_that_names_none_of_his_skills_gets_the_resumes_own_list(self):
        found = skills.recommend("Ladder logic and PLC programming.", PROFILE, "SWE", read_from="page")
        self.assertEqual(found["matched"], 0)
        self.assertEqual(names(found["skills"])[:3], ["Python", "SQL", "TypeScript"])
        self.assertIn("names none of the skills on your resume", found["note"])

    def test_a_posting_not_read_or_not_readable_still_gets_a_list_and_says_why(self):
        unread = skills.recommend(None, PROFILE, "SWE")
        refused = skills.recommend("", PROFILE, "SWE", read_from="unreadable")
        self.assertEqual((unread["read"], unread["matched"], len(unread["skills"])), (None, 0, 10))
        self.assertIn("has not been read yet", unread["note"])
        self.assertEqual(refused["read"], "unreadable")
        self.assertIn("could not be read", refused["note"])

    def test_a_skill_on_any_variant_is_offered_without_a_warning(self):
        # He enters every experience whatever resume is attached, so Go (on SWE-fin only) is his to enter.
        found = skills.recommend(self.POSTING, PROFILE, "SWE", read_from="page")
        self.assertEqual(names(found["skills"], own=False), ["Go", "Pandas"])
        self.assertEqual(found["note"], "The posting names the first 7, required before preferred. "
                                        "The rest are from your SWE resume, then your other resumes.")
        self.assertNotIn("Not on", found["note"])

    def test_a_skill_no_resume_names_is_never_offered(self):
        found = skills.recommend("Java, R, SAS, CUDA and ROS required.", PROFILE, "SWE", read_from="page")
        self.assertEqual(found["matched"], 0)
        for name in ("Java", "R", "SAS", "CUDA", "ROS"):
            self.assertNotIn(name, names(found["skills"]))

    def test_the_note_when_the_posting_was_not_read(self):
        for text, read_from, lead in (("", None, "The posting has not been read yet."),
                                      ("", "unreadable", "The posting could not be read.")):
            found = skills.recommend(text, PROFILE, "AIML", read_from=read_from)
            self.assertEqual(len(found["skills"]), 10)
            self.assertEqual(found["note"], lead + " The rest are from your AIML resume, then your other resumes.")

    def test_a_short_resume_gives_a_short_list(self):
        tiny = {"variants": {"X": ["Skills: Python, SQL"]}}
        found = skills.recommend("Python and SQL", tiny, "X", read_from="page")
        self.assertEqual(names(found["skills"]), ["Python", "SQL"])
        self.assertEqual(found["note"], "The posting names all 2.")

    def test_the_company_line_of_work_comes_after_the_posting_and_before_the_rest(self):
        gpu = {"variants": {"SWE": ["Skills: Python, SQL, TypeScript, Docker",
                                    "Project: wrote OpenCL and C/C++ kernels for an image filter on the GPU"],
                            "Data": ["Skills: Pandas, NumPy"]}}
        found = skills.recommend("You write Python every day.", gpu, "SWE", read_from="page", company="NVIDIA")
        self.assertEqual(names(found["skills"])[:5], ["Python", "C++", "OpenCL", "GPU", "SQL"])
        self.assertEqual(names(found["skills"], domain=True), ["C++", "OpenCL", "GPU"])
        self.assertEqual(found["domain"], "GPU / hardware firm")
        self.assertEqual(found["note"], "The posting names the first. Then C++, OpenCL and GPU for a GPU / "
                                        "hardware firm. The rest are from your SWE resume, then your other resumes.")
        # A posting that names ten of his skills by itself still leaves the line of work its places.
        long_posting = "Python, SQL, TypeScript, Docker, C++ and GPU work. " * 3
        many = {"variants": {"SWE": ["Skills: Python, SQL, TypeScript, Docker, Flask, React, Swift, Git, Linux, "
                                    "NumPy, Pandas", "Project: wrote OpenCL and C/C++ kernels for an image filter on the GPU"]}}
        listed = skills.recommend(long_posting + "Flask, React, Swift, Git, Linux, NumPy, Pandas.", many, "SWE",
                                  read_from="page", company="NVIDIA")
        self.assertIn("OpenCL", names(listed["skills"]))
        self.assertEqual(len(listed["skills"]), 10)
        self.assertEqual(listed["matched"], 9)
        # Only what a resume names: a firm whose line of work wants a skill he does not list gets nothing.
        plain = {"variants": {"SWE": ["Skills: Python, SQL"]}}
        self.assertEqual(names(skills.recommend("", plain, "SWE", company="NVIDIA")["skills"], domain=True), [])

    def test_the_domain_table_is_matched_by_name(self):
        table = [("ladder firm", ["Python"], ["Initech Ladders"])]
        with mock.patch.object(skills, "DOMAINS", table):
            prof = {"variants": {"X": ["Skills: SQL, Python"]}}
            self.assertEqual(names(skills.recommend("", prof, "X", company="Initech Ladders")["skills"]),
                             ["Python", "SQL"])
            self.assertEqual(names(skills.recommend("", prof, "X", company="Initech")["skills"]), ["SQL", "Python"])

    def test_hugging_face_transformers_is_one_skill_however_it_is_written(self):
        prof = {"variants": {"X": ["Skills: Hugging Face Transformers, PyTorch",
                                   "Lab: built a chat interface on Hugging Face Transformers"]}}
        inv = skills.inventory(prof, "X")
        self.assertEqual([s["name"] for s in inv], ["Hugging Face Transformers", "PyTorch"])
        self.assertEqual(inv[0]["key"], "Transformers")

    def test_no_resume_file_no_list(self):
        found = skills.recommend(self.POSTING, None, "SWE", read_from="page")
        self.assertEqual((found["skills"], found["matched"]), ([], 0))
        self.assertIn("names no skills", found["note"])

    def test_nothing_private_leaves_the_module(self):
        # The row is stored as JSON; a compiled pattern in it would not be.
        import json
        json.dumps(skills.recommend(self.POSTING, PROFILE, "SWE", read_from="page"))
        json.dumps(skills.inventory(PROFILE, "SWE"))


if __name__ == "__main__":
    unittest.main()
