# -*- coding: utf-8 -*-
"""Which resume variant a posting gets (jobs/rank.resume_for), by his rules of 2026-10-19:

  robotics / embodied AI / autonomy / AV / perception / planning / prediction  -> MLLM
  generative media / LLM post-training / alignment / foundation models / GenAI / RAG  -> AIML
  data science / analytics / quant research  -> Data
  quant developer / trading systems / fintech infrastructure  -> SWE-fin
  general SWE  -> SWE

The regression cases are the picks he corrected in the 2026-10-18 batch, with the exact titles and invented
company names. A self-driving company's ML role goes to MLLM whatever its title says, so that case names
an invented company in the self-driving list.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import tracker                      # noqa: E402
from jobs import rank               # noqa: E402

KEY = tracker.company_key
PREFS = dict(rank.DEFAULT_PREFS, av_names=rank.DEFAULT_PREFS["av_names"] + ["Northwind Mobility"])


def pick(company, title, category="AI/ML/Data"):
    v = {"company": company, "title": title, "variants": [{"category": category}]}
    return rank.resume_for(v, PREFS, KEY)[0]


class CorrectedPicks(unittest.TestCase):

    def test_planning_and_prediction_ml_is_mllm(self):
        self.assertEqual(pick("Lumen Motors", "Machine Learning Intern - Planning/Prediction"), "MLLM")
        self.assertEqual(pick("Lumen Motors", "Machine Learning Research Intern - Planning/Prediction"), "MLLM")

    def test_embodied_ai_is_mllm(self):
        for title in ("AI Research Intern - Embodied AI", "Summer Intern - Onboard Autonomy - Embodied AI",
                      "Data Scaling Intern - Data Scaling - Embodied AI"):
            self.assertEqual(pick("Acme Motors", title), "MLLM", title)

    def test_generative_media_research_is_aiml(self):
        self.assertEqual(pick("Pixel Camera Co", "Generative Media Research Intern"), "AIML")

    def test_an_ml_role_at_a_self_driving_company_is_mllm_whatever_its_title(self):
        self.assertEqual(pick("Northwind Mobility", "Semantics Intern"), "MLLM")
        self.assertIn("Waymo", rank.DEFAULT_PREFS["av_names"])
        # Its data scientists still get the Data resume, and a software role there stays SWE.
        self.assertEqual(pick("Northwind Mobility", "Data Scientist Intern"), "Data")
        self.assertEqual(pick("Northwind Mobility", "Software Engineer Intern - Build Tools", "Software"), "SWE")

    def test_robotics_research_is_mllm(self):
        self.assertEqual(pick("Kestrel Automotive", "AI Robotics Research Intern"), "MLLM")

    def test_foundation_models_are_aiml(self):
        self.assertEqual(pick("Volt Grid Co", "Grid Foundational Models Intern - AGI"), "AIML")


class TheRules(unittest.TestCase):

    def test_each_kind_of_role(self):
        cases = [
            ("Initech", "Perception Intern", "AI/ML/Data", "MLLM"),
            ("Initech", "LLM Post-Training Research Intern", "AI/ML/Data", "AIML"),
            ("Initech", "Applied Research Intern - RAG", "AI/ML/Data", "AIML"),
            ("Initech", "GenAI Engineer Intern", "AI/ML/Data", "AIML"),
            ("Initech", "AI Evaluation & Benchmarking Intern", "AI/ML/Data", "MLLM"),
            ("Initech", "Machine Learning Intern", "AI/ML/Data", "AIML"),
            ("Initech", "Data Science Intern", "AI/ML/Data", "Data"),
            ("Initech", "Product Planning Intern", "Product", "SWE"),
            ("Globex Trading", "Quantitative Research Intern", "Quant", "Data"),
            ("Globex Trading", "Quantitative Developer Intern", "Quant", "SWE-fin"),
            ("Initech", "Trading Systems Engineer Intern", "Software", "SWE-fin"),
            ("Globex Trading", "Software Engineer Intern", "Software", "SWE-fin"),
            ("Initech", "Software Engineer Intern", "Software", "SWE"),
        ]
        for company, title, category, want in cases:
            with self.subTest(title=title):
                self.assertEqual(pick(company, title, category), want)

    def test_planning_alone_is_not_robotics(self):
        self.assertNotEqual(pick("Initech", "Financial Planning Intern", "Finance"), "MLLM")
        self.assertNotEqual(pick("Initech", "Product Planning Intern", "Product"), "MLLM")


if __name__ == "__main__":
    unittest.main()
