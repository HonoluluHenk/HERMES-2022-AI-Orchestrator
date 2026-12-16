"""Run: uv run --with pyyaml --with jsonschema python -m unittest discover tests"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import validate  # noqa: E402

BOARD = "names: {de: X}, phase: initiation, responsible: it-architect"


class Customization(unittest.TestCase):
    def problems(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "customization.yml"
            path.write_text(text, encoding="utf-8")
            return "\n".join(validate.validate(path))

    def test_valid(self):
        self.assertEqual(validate.validate(ROOT / "examples" / "customization.yml"), [])
        self.assertEqual(self.problems("format_version: 1\n"), "")
        self.assertEqual(self.problems("format_version: 1\nrules:\nprompts:\n  draft:\n"), "")

    def test_invalid(self):
        cases = {
            "": "must contain settings",
            "project: {language: de}": "format_version: missing",
            "format_version: '1'": "not a whole number",
            "format_version: true": "not a whole number",
            "format_version: 2": "newer than supported",
            "format_version: 1\nrule: {}": "'rule' was unexpected",
            "format_version: 1\nproject: {language: es}": "project.language",
            "format_version: 1\nmethod: {approach: hybrid}": "method.approach",
            "format_version: 1\nmethod: {scenario: it-adoption}": "unknown scenario",
            "format_version: 1\nrules: {studie: [x]}": "unknown outcome 'studie'",
            "format_version: 1\nrules: {study: text}": "rules.study",
            "format_version: 1\nrules: {study: [a]}\nrules: {study: [b]}": "duplicate key 'rules'",
            "format_version: 1\nprompts: {draft: {study: {file: no.md}}}": "file not found",
            "format_version: 1\nchecks: {changed_after_approval: {study: ignore}}": "checks.changed_after_approval.study",
            "format_version: 1\nchecks: {changed_after_approval: {studie: warn}}": "unknown outcome 'studie'",
            "format_version: 1\nchecks: {conflicting_figures: {studie: warn}}": "checks.conflicting_figures: unknown",
            "format_version: 1\ntemplates: {study: a.pdf}": "templates.study",
            f"format_version: 1\noutcomes: {{study: {{{BOARD}}}}}": "already a HERMES outcome",
            f"format_version: 1\noutcomes: {{a: {{{BOARD}, blocks: [study]}}}}": "unknown decision task",
            f"format_version: 1\noutcomes: {{a: {{{BOARD}, requires: [b]}}, b: {{{BOARD}, requires: [a]}}}}": "cycle: a, b",
        }
        for text, expected in cases.items():
            with self.subTest(expected):
                self.assertIn(expected, self.problems(text))


if __name__ == "__main__":
    unittest.main()
