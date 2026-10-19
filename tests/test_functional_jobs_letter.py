# -*- coding: utf-8 -*-
"""Saving a drafted letter (jobs/batch.py save_letter, letter_file): the one document he keeps, overwritten on
each save, and a copy of every letter in the app's own letters/ folder.

macOS can refuse the window's Python access to Documents (its privacy settings, not file permissions). That
is simulated here with a PermissionError, and the test is that he is told the exact fix and that the letter
is not lost. Everything happens in a throwaway folder; the letter is invented.
"""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobs import batch, docxout, state                       # noqa: E402
from tests._jobs import NEW, JobsHomeTest, posting            # noqa: E402

TEXT = "Dear Hiring Team,\n\nI built a thing that worked.\n\nBest,\nAda Lovelace"


class SavingALetter(JobsHomeTest):

    FEED = [posting("a1", "Hooli", "Software Engineer Intern", "Austin, TX", NEW)]

    def setUp(self):
        super().setUp()
        self.c = self.conn()
        self.prepare(self.c)
        b = state.open_batch(self.c)
        state.set_row_detail(self.c, b["id"], 1, "letter", {"text": TEXT, "variant": "SWE"})
        self.doc = batch.DEFAULT_LETTER_DOC

    def test_the_document_is_made_when_missing_and_a_copy_is_kept(self):
        os.makedirs(os.path.dirname(self.doc))
        out = batch.save_letter(self.c, 1)
        self.assertTrue(out["saved"])
        self.assertIsNone(out["problem"])
        self.assertEqual(docxout.read_paragraphs(self.doc), ["Dear Hiring Team,", "I built a thing that worked.",
                                                            "Best,", "Ada Lovelace"])
        self.assertTrue(out["copy"].startswith(batch.LETTERS_DIR + os.sep))
        self.assertIn("Hooli - Software Engineer Intern", os.path.basename(out["copy"]))
        self.assertEqual(docxout.read_paragraphs(out["copy"]), docxout.read_paragraphs(self.doc))
        self.assertEqual(batch.letter_file()["state"], "ready")

    def test_macos_refusing_documents_names_the_fix_and_keeps_the_copy(self):
        os.makedirs(os.path.dirname(self.doc))
        real = docxout.write

        def guarded(path, text):
            if path.startswith(os.path.dirname(self.doc)):
                raise PermissionError(1, "Operation not permitted", path)
            return real(path, text)
        with mock.patch.object(batch.docxout, "write", guarded):
            out = batch.save_letter(self.c, 1)
        self.assertFalse(out["saved"])
        self.assertTrue(os.path.exists(out["copy"]))
        for bit in ("Privacy & Security > Files and Folders", "Documents Folder", "Full Disk Access",
                    "Today.app", "quit and reopen Today", os.path.basename(out["copy"])):
            self.assertIn(bit, out["problem"])
        row = state.batch_rows(self.c, state.open_batch(self.c)["id"])[0]
        self.assertEqual(row["detail"]["letter"]["save_problem"], out["problem"])
        self.assertIsNone(row["detail"]["letter"]["saved_to"])

    def test_no_folder_is_said_plainly_and_the_copy_is_still_kept(self):
        out = batch.save_letter(self.c, 1)
        self.assertFalse(out["saved"])
        self.assertIn("no folder", out["problem"])
        self.assertTrue(os.path.exists(out["copy"]))

    def test_the_status_line_says_ready_missing_or_blocked(self):
        self.assertEqual(batch.letter_file()["state"], "missing")                  # no folder
        self.assertIn("there is no folder", batch.letter_file()["text"])
        os.makedirs(os.path.dirname(self.doc))
        got = batch.letter_file()
        self.assertEqual((got["state"], got["text"]), ("missing", "the first save makes it from a blank document"))
        batch.save_letter(self.c, 1)
        self.assertEqual(batch.letter_file()["state"], "ready")
        with mock.patch("builtins.open", side_effect=PermissionError(1, "Operation not permitted")):
            got = batch.letter_file()
        self.assertEqual(got["state"], "blocked")
        self.assertIn("Files and Folders", got["text"])

    def test_the_tab_payload_carries_the_status(self):
        self.assertEqual(batch.status()["letter_file"]["state"], "missing")

    def test_letters_dot_env_still_overrides_the_document(self):
        other = os.path.join(self.home, "elsewhere.docx")
        with mock.patch.object(batch.env, "get", lambda name, default="": other if name == "TODAY_LETTER_DOC"
                               else default):
            self.assertEqual(batch.letter_doc_path(), other)
            self.assertTrue(batch.save_letter(self.c, 1)["saved"])
        self.assertTrue(os.path.exists(other))


if __name__ == "__main__":
    unittest.main()
