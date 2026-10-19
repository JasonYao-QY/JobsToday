# -*- coding: utf-8 -*-
"""jobs/resume.py builds the resume file from the resume specs; letter.py keeps the do-not-cite claims out.

What is pinned: bullets arrive verbatim, each tagged with whose bullet it is; the skills box gets tools only
(method rows go on their own line); a GPA never reaches the file; and a letter that makes a do-not-cite
claim is flagged. Every name, school and number here is invented.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import letter, resume, skills      # noqa: E402


def row(left, right=None, bold=True):
    return {"kind": "row", "lstyle": "bold" if bold else "italic", "left": left, "right": right,
            "rstyle": "roman" if bold else "italic"}


def spec(skills_rows, experience, projects=()):
    return {
        "name": "Ada Lovelace", "email": "ada@example.test", "contact_rest": " | github.com/ada-example",
        "sections": [
            {"title": "EDUCATION", "items": [
                row("Analytical University", "Boston, MA"),
                row("Master of Science in Computing.", "May 2028", bold=False),
                row("Difference College", "Ithaca, NY"),
                row("Bachelor of Arts in Physics. Honors List (Spring 2021). GPA: 3.71 (Major).", "May 2025",
                    bold=False)]},
            {"title": "SKILLS", "items": [{"kind": "skill", "label": l, "text": t} for l, t in skills_rows]},
            {"title": "EXPERIENCE", "items": experience},
            {"title": "PROJECTS", "items": list(projects)},
        ]}


ENGINE = [row("Analyst Intern", "Jun. 2025 – Aug. 2025"), row("Engine Works - Analytics", "London, UK", False),
          {"kind": "bullet",
           "text": "Tabulated 4,000 Bernoulli numbers with a seeded harness reproducible to +/-0.001"}]
LOOM = [row("Pattern Engineer", "May 2025 – Present"), row("Jacquard Loom Co.", "Lyon, France", False),
        {"kind": "bullet", "text": "Built punched-card pipelines in Python and PyTorch"}]
NOTES = [row("Note G – Translation", "Sep. 2025 – Present"), row("Independent Developer", None, False),
         {"kind": "bullet", "text": "Wrote the first published algorithm, in C++ and OpenCL"}]

SPECS = {
    "SWE": spec([("Languages:", "Python, C++"), ("Infrastructure:", "Docker, AWS (S3), Git, Linux")],
                ENGINE + LOOM, NOTES),
    "AIML": spec([("Generative Modeling:", "variational autoencoders, conditional GANs"),
                  ("ML & AI:", "PyTorch, TensorFlow, generative modeling (VAE, GAN), NumPy")],
                 ENGINE, NOTES),
}


class Build(unittest.TestCase):

    def setUp(self):
        self.p = resume.build(SPECS, taken="2026-10-18",
                              availability="Availability: summer 2027; graduates May 2028")

    def test_bullets_arrive_verbatim_and_say_whose_they_are(self):
        swe = self.p["variants"]["SWE"]
        self.assertIn("Engine Works: Tabulated 4,000 Bernoulli numbers with a seeded harness reproducible to "
                      "+/-0.001", swe)
        self.assertIn("Project Note G, Translation: Wrote the first published algorithm, in C++ and OpenCL", swe)

    def test_a_role_every_variant_has_is_shared_with_its_dates_and_the_rest_stay_put(self):
        shared = " | ".join(self.p["shared"])
        self.assertIn("Role: Analyst Intern, Engine Works, Analytics, London, UK, Jun. 2025 to Aug. 2025", shared)
        self.assertNotIn("Jacquard", shared)
        self.assertTrue(any(l.startswith("Role: Pattern Engineer") for l in self.p["variants"]["SWE"]))
        self.assertFalse(any("Jacquard" in l for l in self.p["variants"]["AIML"]))

    def test_the_shared_lines_carry_contact_education_and_availability(self):
        shared = self.p["shared"]
        self.assertEqual(shared[0], "Ada Lovelace | ada@example.test | github.com/ada-example")
        self.assertTrue(any(l.startswith("Education: Analytical University") and "May 2028" in l for l in shared))
        self.assertEqual(shared[-1], "Availability: summer 2027; graduates May 2028")
        # His availability is his to write: without it there is no such line.
        self.assertFalse([l for l in resume.build(SPECS)["shared"] if l.startswith("Availability")])

    def test_no_line_carries_a_gpa(self):
        lines = self.p["shared"] + [l for v in self.p["variants"].values() for l in v]
        self.assertFalse([l for l in lines if "GPA" in l or "3.71" in l])
        self.assertTrue(any("Honors List (Spring 2021)" in l for l in lines))

    def test_skills_get_tool_rows_and_methods_get_their_own_line(self):
        aiml = self.p["variants"]["AIML"]
        self.assertEqual(aiml[0], "Skills: PyTorch, TensorFlow, NumPy")
        self.assertEqual(aiml[1], "Methods: variational autoencoders, conditional GANs; generative modeling (VAE, GAN)")
        self.assertEqual(self.p["variants"]["SWE"][0], "Skills: Python, C++; Docker, AWS (S3), Git, Linux")

    def test_an_employer_is_named_the_short_way(self):
        self.assertEqual([resume._short_org(o) for o in ("Initech - Robotics Lab", "Acme.Com, Inc", "Globex Pte Ltd.",
                                                         "Umbrella Pre Ltd.")],
                         ["Initech", "Acme.com", "Globex", "Umbrella"])

    def test_no_heading_keeps_a_dash(self):
        lines = self.p["shared"] + [l for v in self.p["variants"].values() for l in v]
        self.assertFalse([l for l in lines if "–" in l or "—" in l])

    def test_the_skills_box_inventory_sees_the_tools(self):
        names = [s["name"] for s in skills.inventory(self.p, "AIML")]
        for want in ("PyTorch", "TensorFlow", "NumPy", "Git", "Linux"):
            self.assertIn(want, names)
        self.assertNotIn("variational autoencoders", names)

    def test_facts_for_returns_the_variants_lines_verbatim(self):
        facts = letter.facts_for(self.p, "SWE")
        self.assertEqual(facts[: len(self.p["shared"])], self.p["shared"])
        self.assertIn("Jacquard Loom Co.: Built punched-card pipelines in Python and PyTorch", facts)


AVOID_PROFILE = {"variants": {"X": []}, "do_not_cite": [
    {"id": "gpa", "claim": "Any GPA figure", "patterns": [r"\bG\.?P\.?A\b", r"\b3\.7\d?\b"]},
    {"id": "torch", "claim": "The model names", "patterns": [r"(?<![Pp]y)\bTorch\b"],
     "instead": "It was a linear model."},
    {"id": "broken", "claim": "A broken pattern", "patterns": ["(unclosed"]},
]}


class DoNotCite(unittest.TestCase):

    def test_the_list_is_read_and_a_bad_pattern_does_not_drop_the_entry(self):
        avoid = letter.do_not_cite(AVOID_PROFILE)
        self.assertEqual([e["id"] for e in avoid], ["gpa", "torch", "broken"])
        self.assertEqual(avoid[2]["patterns"], [])
        self.assertEqual(avoid[1]["instead"], "It was a linear model.")

    def test_a_draft_that_makes_one_of_those_claims_is_a_problem(self):
        avoid = letter.do_not_cite(AVOID_PROFILE)
        self.assertEqual([e["id"] for e in letter.cited("My GPA was a 3.71 in Torch.", avoid)], ["gpa", "torch"])
        self.assertEqual(letter.cited("I trained it in PyTorch.", avoid), [])
        bad = letter.problems("My GPA was high.", avoid)
        self.assertIn("cites something on the do-not-cite list: Any GPA figure", bad)

    def test_without_a_list_nothing_is_flagged_for_it(self):
        self.assertEqual(letter.do_not_cite({}), [])
        self.assertFalse([p for p in letter.problems("My GPA was high.") if "do-not-cite" in p])


if __name__ == "__main__":
    unittest.main()
