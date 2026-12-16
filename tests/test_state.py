"""Run: uv run --with pyyaml --with jsonschema python -m unittest discover tests"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import state  # noqa: E402

ANNA, BEAT = "Anna Muster", "Beat Beispiel"
CONFIG = "format_version: 1\nmethod: {approach: %s, scenario: %s}\n"


class StateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name) / "hermes"
        self.ok("init")

    def run_cli(self, *args):
        out = io.StringIO()
        argv = ["state.py", args[0], "--dir", str(self.dir), *args[1:]]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            code = state.main()
        return code, out.getvalue()

    def ok(self, *args):
        code, out = self.run_cli(*args)
        self.assertEqual(code, 0, out)
        return out

    def fails(self, code, text, *args):
        before = (self.dir / "state.yml").read_bytes()
        got, out = self.run_cli(*args)
        self.assertEqual(got, code, out)
        self.assertIn(text, out)
        self.assertEqual(before, (self.dir / "state.yml").read_bytes())

    def roles(self):
        self.ok("role", "project-sponsor", ANNA)
        self.ok("role", "project-management", BEAT)
        self.ok("role", "user-representative", BEAT)

    def doc(self, item, text="# Title\n\nText.\n", status="approved"):
        (self.dir / f"{item}.md").write_text(text, encoding="utf-8")
        return self.ok("document", item, "--status", status, *(["--by", ANNA] if status == "approved" else []))

    def decide(self, task, by, *extra):
        return ("decide", task, "--by", by, "--evidence", "minutes.md", *extra)

    def project(self):
        return state.Project(self.dir)

    def start(self):
        self.roles()
        for item in ("project-initiation-order", "project-initiation-release-checklist"):
            self.doc(item, status="in-review")
        self.ok(*self.decide(state.INITIATION, ANNA))

    def test_new_project_is_blocked(self):
        out = self.ok("status")
        self.assertIn("Phase: not started", out)
        for text in ("role not filled: Project sponsor", "missing: Project initiation order"):
            self.assertIn(text, out)

    def test_initiation_release(self):
        self.roles()
        self.fails(1, "missing: Project initiation order", *self.decide(state.INITIATION, ANNA))
        out = self.ok(*self.decide(state.INITIATION, ANNA, "--dry-run"))
        self.assertIn("would be blocked", out)
        self.assertEqual(self.project().phase(), None)
        self.start()
        self.assertEqual(self.project().phase(), "initiation")

    def test_decider_must_hold_role(self):
        self.roles()
        self.fails(2, "does not hold the responsible role", *self.decide(state.INITIATION, BEAT))
        self.fails(2, "does not hold the responsible role",
                   *self.decide(state.INITIATION, "Nobody", "--override-by", ANNA, "--override-reason", "x"))

    def test_sponsor_is_not_manager(self):
        self.roles()
        self.assertIn("cannot be both", self.ok("role", "project-management", ANNA))

    def test_override_is_recorded(self):
        self.roles()
        self.fails(2, "needs both", *self.decide(state.INITIATION, ANNA, "--override-by", ANNA))
        self.ok(*self.decide(state.INITIATION, ANNA, "--override-by", ANNA, "--override-reason", "urgent"))
        override = self.project().state["decisions"][0]["override"]
        self.assertEqual(override["reason"], "urgent")
        self.assertEqual(len(override["findings"]), 2)

    def test_execution_needs_a_decided_approach(self):
        self.start()
        self.fails(2, "next steps must be decided first",
                   *self.decide(state.EXECUTION, ANNA, "--override-by", ANNA, "--override-reason", "x"))

    def test_rejection_keeps_phase(self):
        self.roles()
        self.ok(*self.decide(state.INITIATION, ANNA, "--result", "rejected"))
        self.assertEqual(self.project().phase(), None)

    def test_dates(self):
        self.roles()
        self.fails(2, "in the future", *self.decide(state.INITIATION, ANNA, "--date", "2999-01-01"))
        self.fails(2, "not a date", *self.decide(state.INITIATION, ANNA, "--date", "2026-02-30"))
        self.start()
        self.fails(2, "before the latest", *self.decide(state.NEXT_STEPS, BEAT, "--date", "2020-01-01"))

    def test_document_content(self):
        self.roles()
        item = "project-initiation-order"
        self.assertIn("1 open point(s)", self.doc(item, "# A\n\n[OFFEN: Budget]\n", "in-review"))
        self.assertIn("empty section(s)", self.doc(item, "# A\n\n## B\n\n## C\n\nText\n", "in-review"))
        self.assertNotIn("empty", self.doc(item, "# A\n\n## B\n\nText\n\n```\n# code\n```\n", "in-review"))
        self.assertIn("warning 1 unconfirmed AI", self.doc(item, "# A\n\nx (von KI empfohlen)\n", "in-review"))

    def test_change_after_approval(self):
        self.roles()
        self.doc("study")
        path = self.dir / "study.md"
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        self.assertEqual(self.project().document_findings("study", True)[0], [])
        path.write_text("# Title\n\nOther.\n", encoding="utf-8")
        self.assertIn("changed after approval", self.project().document_findings("study", True)[0][0])

    def test_change_after_approval_is_configurable(self):
        self.roles()
        self.doc("study")
        (self.dir / "study.md").write_text("# Title\n\nOther.\n", encoding="utf-8")
        for rule, blocks in (("", True), ("all: warn", False), ("study: warn", False),
                             ("all: warn, study: block", True), ("stakeholder-list: warn", True)):
            with self.subTest(rule):
                (self.dir / "customization.yml").write_text(
                    f"format_version: 1\nchecks: {{changed_after_approval: {{{rule}}}}}\n", encoding="utf-8")
                block, warn = self.project().document_findings("study", True)
                self.assertIn("changed after approval", (block if blocks else warn)[0])
                self.assertEqual((len(block), len(warn)), (1, 0) if blocks else (0, 1))

    def test_only_people_approve(self):
        self.roles()
        (self.dir / "study.md").write_text("x", encoding="utf-8")
        self.fails(2, "only a person", "document", "study", "--status", "approved")
        self.fails(2, "holds no role", "document", "study", "--status", "approved", "--by", "AI")

    def test_invalid_input(self):
        self.fails(2, "unknown outcome", "document", "studie")
        self.fails(2, "not a document", "document", "next-steps-milestone")
        self.fails(2, "unknown role", "role", "boss", ANNA)
        self.roles()
        self.fails(2, "cannot be taken now", *self.decide(state.EXECUTION, ANNA))
        (self.dir / "state.yml").write_text("format_version: 1\nphase: closure\n", encoding="utf-8")
        self.fails(2, "'phase' was unexpected", "status")

    def test_custom_document_blocks(self):
        (self.dir / "customization.yml").write_text(
            "format_version: 1\noutcomes: {board: {names: {de: Board}, phase: initiation, "
            f"responsible: it-architect, blocks: [{state.INITIATION}]}}}}\n", encoding="utf-8")
        self.roles()
        self.assertIn("missing: Board (board)", self.ok("status"))

    def adopt(self, *extra):
        return ("adopt", "--released-by", "Former Sponsor", "--released-on", "2026-11-02",
                "--evidence", "execution-order.pdf", "--by", BEAT, *extra)

    def configure(self, approach, scenario):
        (self.dir / "customization.yml").write_text(CONFIG % (approach, scenario), encoding="utf-8")

    def test_adopt_needs_approach_and_person(self):
        self.roles()
        self.fails(2, "set method.approach", *self.adopt())
        self.configure("agile", "it-development")
        self.fails(2, "holds no role", *self.adopt()[:-1], "Nobody")
        self.fails(1, "needs --gaps-reason", *self.adopt())
        self.assertIn("would need", self.ok(*self.adopt("--dry-run")))
        self.assertEqual(self.project().phase(), None)

    def test_adopt_records_gaps_until_closed(self):
        self.roles()
        self.configure("agile", "it-development")
        self.ok(*self.adopt("--gaps-reason", "not written at the time"))
        self.assertEqual(self.project().phase(), "execution")
        out = self.ok("status")
        self.assertIn("gap     missing: Study (study)", out)
        self.doc("study")
        self.assertNotIn("(study)", "".join(self.project().open_gaps()))
        self.fails(2, "before any decision", *self.adopt())
        self.fails(2, "cannot be taken now", *self.decide(state.NEXT_STEPS, BEAT))
        self.fails(2, "before the latest", *self.decide("decide-on-isdp-concept", BEAT, "--date", "2026-10-01"))

    def test_adopt_with_external_documents(self):
        self.roles()
        self.configure("traditional", "it-adaptation")
        for item in self.project().initiation_gaps():
            (self.dir / f"{item}.docx").write_bytes(b"PK\x03\x04\xff\xfe")
            out = self.ok("document", item, "--file", f"{item}.docx", "--status", "approved", "--by", ANNA)
            self.assertIn("content not checked", out)
        self.ok(*self.adopt())
        self.assertNotIn("gaps", self.project().baseline)
        (self.dir / "study.docx").write_bytes(b"PK changed")
        self.assertIn("changed after approval", self.project().document_findings("study", True)[0][0])

    def test_adopted_projects_reach_closure(self):
        for approach, expected in (("agile", ["execution", "closure", "closed"]),
                                   ("traditional", ["concept", "implementation", "deployment", "closure", "closed"])):
            with self.subTest(approach):
                (self.dir / "state.yml").unlink()
                self.ok("init")
                self.roles()
                self.configure(approach, "it-development")
                self.ok(*self.adopt("--gaps-reason", "x"))
                self.assertEqual(self.finish_project(), expected)

    def walk(self, approach, scenario):
        self.start()
        self.configure(approach, scenario)
        return self.finish_project()

    def finish_project(self):
        """Run the project to its end, writing exactly the documents the findings ask for."""
        phases = []
        for _ in range(60):
            project = self.project()
            if not phases or phases[-1] != project.phase():
                phases.append(project.phase())
            if project.phase() == "closed":
                return phases
            task = project.open_decisions()[0]
            for item in project.needed(task)[0]:
                self.doc(item)
            by = ANNA if project.responsible(task) == state.SPONSOR else BEAT
            self.ok(*self.decide(task, by))
        self.fail("project never closed")

    def test_traditional_project(self):
        self.assertEqual(self.walk("traditional", "it-adaptation"),
                         ["initiation", "concept", "implementation", "deployment", "closure", "closed"])

    def test_agile_project(self):
        self.assertEqual(self.walk("agile", "it-development"),
                         ["initiation", "execution", "closure", "closed"])

    def test_approach_is_fixed_by_decision(self):
        self.start()
        self.fails(1, "approach not set", *self.decide(state.NEXT_STEPS, BEAT))
        config = self.dir / "customization.yml"
        config.write_text(CONFIG % ("agile", "it-development"), encoding="utf-8")
        for item in ("study", "next-steps-checklist"):
            self.doc(item)
        self.ok(*self.decide(state.NEXT_STEPS, BEAT))
        config.write_text(CONFIG % ("traditional", "it-development"), encoding="utf-8")
        self.assertIn("differs from what was decided", self.ok("status"))


if __name__ == "__main__":
    unittest.main()
