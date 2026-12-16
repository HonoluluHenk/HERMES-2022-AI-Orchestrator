"""Run: uv run --with pyyaml --with jsonschema python -m unittest discover tests"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import instructions  # noqa: E402
import state  # noqa: E402

CONFIG = """format_version: 1
project: {name: Demo, language: de}
context: Cantonal office.
rules: {study: [Compare three options.]}
prompts:
  draft: {all: Short sentences., study: {file: study.md}}
  check: {study: Check the costs.}
outcomes: {board: {names: {de: Board}, phase: initiation, responsible: it-architect}}
"""


class Instructions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def project(self):
        (self.dir / "customization.yml").write_text(CONFIG, encoding="utf-8")
        (self.dir / "study.md").write_text("Prompt from file.", encoding="utf-8")
        state.write(self.dir / "state.yml", {"format_version": 1, "roles": {}, "documents": {}, "decisions": []})

    def test_without_project(self):
        text = instructions.build("draft", "Projektinitialisierungsauftrag", self.dir)
        self.assertIn("<outline>", text)
        self.assertNotIn("<project>", text)

    def test_only_what_applies(self):
        self.project()
        draft = instructions.build("draft", "study", self.dir)
        for text in ("Cantonal office.", "Compare three options.", "Short sentences.", "Prompt from file.",
                     "document language: de", "# Studie"):
            self.assertIn(text, draft)
        self.assertNotIn("Check the costs.", draft)
        other = instructions.build("draft", "stakeholder-list", self.dir)
        self.assertNotIn("Compare three options.", other)
        self.assertNotIn("Prompt from file.", other)
        self.assertIn("Short sentences.", other)

    def test_items(self):
        self.project()
        self.assertIn("it-architect", instructions.build("draft", "board", self.dir))
        phase = instructions.build("run", "initiation", self.dir)
        self.assertIn("<phase_guide>", phase)
        self.assertNotIn("file: ", phase)
        self.assertIn("study.md", instructions.build("draft", "study", self.dir))
        for bad in ("nonsense", "project charter"):  # unknown, and two candidates
            with self.assertRaises(state.Invalid):
                instructions.build("draft", bad, self.dir)


if __name__ == "__main__":
    unittest.main()
