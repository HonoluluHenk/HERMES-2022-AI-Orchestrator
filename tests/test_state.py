"""Run: uv run --with pyyaml --with jsonschema python -m unittest discover tests"""
import contextlib
import io
import re
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import state  # noqa: E402

TODAY = date.today().isoformat()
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
        return self.ok("document", item, "--status", status, *(["--by", ANNA, "--date", TODAY] if status == "approved" else []))

    def decide(self, task, by, *extra):
        return ("decide", task, "--by", by, "--evidence", "minutes.md", "--date", TODAY, *extra)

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

    def figures_doc(self, item, scope="initiation", body="", **values):
        rows = "".join(f"    {k}: {v}\n" for k, v in values.items())
        text = " ".join(str(v) for v in values.values())
        self.doc(item, f"---\nfigures:\n  {scope}:\n{rows}---\n\n# Title\n\n{body or text}\n", "in-review")

    def test_conflicting_figures(self):
        self.roles()
        order = "project-initiation-order"
        find = lambda: self.project().document_findings(order, False)
        self.figures_doc(order, cost_chf=28000, cost_ceiling_chf=25000, last_delivery="2027-05-14", end="2027-04-30")
        block, warn = find()
        self.assertEqual((len(block), len(warn)), (2, 0))
        self.assertIn("cost_chf (28000) is above or after", block[0])
        self.assertIn("last_delivery (2027-05-14) is above or after", block[1])
        self.figures_doc(order, cost_chf=25000, cost_ceiling_chf=25000, end="2027-04-30")
        self.assertEqual(find(), ([], []))
        self.figures_doc("execution-order", cost_chf=26000)
        self.assertIn("cost_chf is 26000 in execution-order, but 25000 in project-initiation-order", find()[0][0])
        self.figures_doc("execution-order", scope="project", cost_chf=900000)
        self.assertEqual(find(), ([], []))

    def test_figures_input(self):
        self.roles()
        order = "project-initiation-order"
        for values, expected in (({"cost_chf": "28'000"}, "a number without separators"),
                                 ({"end": "30.04.2027"}, "a date, such as"), ({"price": 5}, "must be one of")):
            with self.subTest(expected):
                self.figures_doc(order, **values)
                self.assertIn(expected, self.project().document_findings(order, False)[0][0])
        self.doc(order, "---\nfigures: [\n---\n\n# A\n\nText\n", "in-review")
        self.assertIn("not valid YAML", self.project().document_findings(order, False)[0][0])
        self.doc(order, status="in-review")
        self.assertIn("no key figures", self.project().document_findings(order, False)[1][0])
        for body in ("CHF 28'000, 30. April 2027", "28 000 bis 30.4.2027", "28’000.00, 2027-04-30", "28000 April 30, 2027"):
            with self.subTest(body):
                self.figures_doc(order, body=body, cost_chf=28000, end="2027-04-30")
                self.assertEqual(self.project().document_findings(order, False), ([], []))
        self.figures_doc(order, body="CHF 128'000", cost_chf=28000)
        self.assertIn("not found in the text", self.project().document_findings(order, False)[1][0])

    def test_strict_only_tightens(self):
        self.roles()
        self.doc("project-initiation-release-checklist", status="in-review")
        self.figures_doc("project-initiation-order", cost_chf=2, cost_ceiling_chf=1)
        decide = self.decide(state.INITIATION, ANNA)
        self.fails(1, "conflicting figures", *decide)
        (self.dir / "customization.yml").write_text(
            "format_version: 1\nchecks: {conflicting_figures: {project-initiation-order: warn}}\n", encoding="utf-8")
        self.assertIn("warning conflicting figures", self.ok("status"))
        self.assertIn("BLOCKS  conflicting figures", self.ok("status", "--strict"))
        self.fails(1, "conflicting figures", *decide, "--strict")
        self.ok(*decide)

    def test_only_people_approve(self):
        self.roles()
        (self.dir / "study.md").write_text("x", encoding="utf-8")
        self.fails(2, "needs --by and --date", "document", "study", "--status", "approved")
        self.fails(2, "needs --date", "document", "study", "--status", "approved", "--by", ANNA)
        self.fails(2, "holds no role", "document", "study", "--status", "approved", "--by", "AI", "--date", TODAY)

    def test_decision_order(self):
        project = self.project()
        known = {k.split("/")[1] for k, e in project.entries.items() if e.get("decision")}
        self.assertEqual(sorted(state.ORDER), sorted(known))
        self.roles()
        self.configure("agile", "it-development")
        self.ok(*self.adopt("--gaps-reason", "x"))
        self.assertEqual(self.project().open_decisions(), [
            "decide-on-solution-architecture", "decide-on-isdp-concept",
            "decide-on-preliminary-acceptance", "decide-on-acceptance-of-migration",
            "decide-on-launch-of-operation", "decide-on-acceptance", "decide-on-closure-phase-release"])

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
            out = self.ok("document", item, "--file", f"{item}.docx", "--status", "existing", "--by", BEAT)
            self.assertIn("content not checked", out)
        self.ok(*self.adopt())
        self.assertNotIn("gaps", self.project().baseline)
        study = self.project().state["documents"]["study"]
        self.assertEqual((study["confirmed_by"], study["confirmed_on"]), (BEAT, TODAY))
        self.assertNotIn("approved_by", study)
        (self.dir / "study.docx").write_bytes(b"PK changed")
        self.assertIn("changed after it was confirmed", self.project().document_findings("study", True)[0][0])

    def test_existing_is_no_approval(self):
        self.roles()
        (self.dir / "study.md").write_text("# A\n\nText\n", encoding="utf-8")
        self.fails(2, "needs --by", "document", "study", "--status", "existing")
        self.fails(2, "takes no --date", "document", "study", "--status", "existing", "--by", BEAT, "--date", TODAY)
        for item in ("project-initiation-order", "project-initiation-release-checklist"):
            (self.dir / f"{item}.md").write_text("# A\n\nText\n", encoding="utf-8")
            self.ok("document", item, "--status", "existing", "--by", BEAT)
        self.fails(1, "only confirmed as existing", *self.decide(state.INITIATION, ANNA))
        for item in ("project-initiation-order", "project-initiation-release-checklist"):
            self.doc(item)
        self.ok(*self.decide(state.INITIATION, ANNA))
        self.fails(2, "before the takeover", "document", "study", "--status", "existing", "--by", BEAT)

    def test_decision_preview_without_evidence(self):
        self.roles()
        bare = ("decide", state.INITIATION, "--by", ANNA)
        self.fails(2, "needs --date and --evidence", *bare)
        out = self.ok(*bare, "--dry-run")
        self.assertIn("still needed to record it: --date, --evidence", out)
        self.assertIn("would be blocked", out)

    def test_project_language(self):
        for lang, expected in (("de", "BLOCKIERT fehlt: Projektinitialisierungsauftrag"), ("fr", "BLOQUE  manque :"),
                               ("it", "BLOCCA  manca:"), ("en", "BLOCKS  missing:")):
            (self.dir / "customization.yml").write_text(
                f"format_version: 1\nproject: {{language: {lang}}}\n", encoding="utf-8")
            self.assertIn(expected, self.ok("status"))

    def test_messages_are_complete(self):
        names = lambda text: sorted(re.findall(r"{(\w+)}", text))
        for key, texts in state.messages.TEXTS.items():
            self.assertEqual(len(texts), 4, key)
            self.assertTrue(all(names(t) == names(texts[0]) for t in texts), key)

    def test_open_points_are_counted(self):
        self.roles()
        text = "# A\n\n" + "\n".join(f"[OFFEN: P{i}]" for i in (1, 2, 3, 4, 4))
        self.assertIn("4 open point(s)", self.doc("project-initiation-order", text, "in-review"))
        self.assertNotIn("P4", self.ok("status"))
        self.assertIn("P4", self.ok("status", "--details"))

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
