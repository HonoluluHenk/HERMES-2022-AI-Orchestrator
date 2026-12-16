"""Run: see README, Development. Uses a made-up template, because the official ones are not in this repository."""
import contextlib
import io
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import docx
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import export  # noqa: E402
import state  # noqa: E402
import templates  # noqa: E402

ORDER = "project-initiation-order"
TEXT = """---
version: "0.2"
date: 2026-01-15
author: Beat Beispiel
classification: intern
---
# Projektinitialisierungsauftrag: Test

Grundlage ist das Gespräch.

## Ausgangslage

Text mit **[OFFEN: wer zahlt]** und Vorschlag (von KI empfohlen). Siehe [HERMES](https://www.hermes.admin.ch) und [Studie](study.md).

1. eins
   - innen
2. zwei

Danach.

1. wieder eins

## Risiken

| Nr. | Risiko |
|---|--:|
| 1 | Zeit<br>Geld |

| Nr. | Zweite |
|---|---|
| 1 | x |
"""


def make_template():
    doc = docx.Document()
    hidden = doc.styles.add_style("Hilfstext", WD_STYLE_TYPE.PARAGRAPH)
    hidden.font.hidden = True
    doc.sections[0].header.paragraphs[0].text = "Projektname / Projektnummer"
    doc.add_paragraph("Projektname / Projektnummer")
    for label, value in (("Bearbeitungsdatum", "11.05.2026"), ("Version", "0.1"), ("Dokument Status", "x"),
                         ("Klassifizierung", "Nicht klassifiziert"), ("Autor/-in", "…"),
                         ("Projektleiter/in", "Projektleiter"), ("Auftraggeber/in", "Auftraggeber"),
                         ("Projektnummer", "Projektnummer"), ("PFCT Bund", "Link zu")):
        doc.add_paragraph(f"{label}\t{value}")

    def table(*rows):
        grid = doc.add_table(0, len(rows[0]))
        for row in rows:
            for cell, text in zip(grid.add_row().cells, row):
                cell.text = text

    doc.add_heading("Einleitung", 1)
    doc.add_heading("Ziel und Zweck", 2)
    doc.add_paragraph("Amtlicher Text.")
    doc.add_paragraph("Hilfe für Schreibende", "Hilfstext")
    doc.add_heading("Referenzierte Dokumente", 2)
    table(("Nr.", "Name"), ("[1]", "…"))
    doc.add_heading("Ausgangslage", 1)
    doc.add_paragraph("…")
    doc.add_heading("Termine", 1)
    wide = doc.add_section(WD_SECTION.NEW_PAGE)
    wide.orientation, wide.page_width, wide.page_height = WD_ORIENT.LANDSCAPE, wide.page_height, wide.page_width
    doc.add_heading("Risiken", 1)
    table(("Nr.", "Risiko"), ("1", "Beispielrisiko"))
    tall = doc.add_section(WD_SECTION.NEW_PAGE)
    tall.orientation, tall.page_width, tall.page_height = WD_ORIENT.PORTRAIT, tall.page_height, tall.page_width
    doc.add_heading("Dokument-Protokoll", 1)
    for _ in range(3):
        table(("Version", "Name", "Datum", "Bemerkungen"), ("0.1", "", "tt.mm.jjjj", ""))
        doc.add_paragraph()
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


class ExportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name) / "hermes"
        self.cli(state, "init")
        self.config("")
        self.cli(state, "role", "project-sponsor", "Anna Muster")
        (self.dir / f"{ORDER}.md").write_text(TEXT, encoding="utf-8")
        (self.dir / "templates").mkdir()
        with zipfile.ZipFile(self.dir / "templates" / "vorlagen.zip", "w") as archive:
            archive.writestr("ordner/projektinitialisierungsauftrag.dotx", make_template())
        self.target = self.dir / "word" / "projektinitialisierungsauftrag-v0.2.docx"

    def config(self, more):
        (self.dir / "customization.yml").write_text(
            f"format_version: 1\nproject: {{name: Testprojekt, language: de}}\n{more}", encoding="utf-8")

    def cli(self, module, *args, code=0):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["x", args[0], "--dir", str(self.dir), *args[1:]]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            got = module.main()
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def exported(self, *args):
        self.report = self.cli(export, ORDER, *args)
        doc = docx.Document(str(self.target))
        return doc, "\n".join(p.text for p in doc.paragraphs)

    def test_cover_and_header(self):
        doc, text = self.exported()
        for line in ("Testprojekt", "Bearbeitungsdatum\t15.01.2026", "Version\t0.2", "Dokument Status\tin Arbeit",
                     "Klassifizierung\tintern", "Auftraggeber/in\tAnna Muster",
                     "Projektleiter/in\t[OFFEN: Projektleiter/in]"):
            self.assertIn(line, text)
        self.assertEqual(doc.sections[0].header.paragraphs[0].text, "Testprojekt")
        self.assertNotIn("PFCT", text)
        self.assertIn("Projektnummer, PFCT Bund", self.report)

    def test_chapters(self):
        doc, text = self.exported()
        heads = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
        self.assertEqual(heads, ["Einleitung", "Ziel und Zweck", "Ausgangslage", "Risiken", "Dokument-Protokoll"])
        self.assertIn("Amtlicher Text.", text)
        self.assertIn("Grundlage ist das Gespräch.", text)
        self.assertNotIn("Hilfe für Schreibende", text)
        self.assertNotIn("Beispielrisiko", "".join(doc.element.body.itertext()))
        self.assertIn("fehlen: Termine", self.report)

    def test_landscape_follows_the_template(self):
        doc, _ = self.exported()
        self.assertEqual([s.page_width > s.page_height for s in doc.sections], [False, True, False])

    def test_marks_are_highlighted(self):
        doc, _ = self.exported()
        marked = [r.text for p in doc.paragraphs for r in p.runs if r.font.highlight_color and "\t" not in p.text]
        self.assertEqual(marked, ["[OFFEN: wer zahlt]", "(von KI empfohlen)"])
        self.assertIn("1 offene Punkte", self.report)

    def test_links_lists_tables(self):
        doc, text = self.exported()
        self.assertEqual([h.text for p in doc.paragraphs for h in p.hyperlinks], ["HERMES"])
        self.assertIn("Studie", text)
        numbers = {p.text: p._p.pPr.numPr.numId.val for p in doc.paragraphs
                   if p._p.pPr is not None and p._p.pPr.numPr is not None}
        self.assertEqual(numbers["eins"], numbers["zwei"])
        self.assertNotEqual(numbers["eins"], numbers["wieder eins"])
        risks = [t for t in doc.tables if t.cell(0, 1).text in ("Risiko", "Zweite")]
        self.assertEqual(risks[0].cell(1, 1).text, "Zeit\nGeld")
        self.assertEqual(risks[0]._tbl.getnext().tag, qn("w:p"))

    def test_log_shows_approval_only_while_unchanged(self):
        self.cli(state, "document", ORDER, "--status", "approved", "--by", "Anna Muster", "--date", "2026-01-20")
        doc, text = self.exported()
        self.assertEqual([c.text for c in doc.tables[-1].rows[1].cells], ["0.2", "Anna Muster", "20.01.2026", ""])
        self.assertEqual([c.text for c in doc.tables[-2].rows[1].cells], [""] * 4)
        self.assertIn("Dokument Status\tgenehmigt", text)
        (self.dir / f"{ORDER}.md").write_text(TEXT + "\nMehr.\n", encoding="utf-8")
        doc, text = self.exported()
        self.assertEqual([c.text for c in doc.tables[-1].rows[1].cells], [""] * 4)
        self.assertIn("Dokument Status\tin Arbeit", text)
        self.assertIn("nach der Genehmigung geändert", self.report)

    def test_edited_word_file_is_kept(self):
        self.exported()
        self.exported()  # an untouched export may be replaced
        doc = docx.Document(str(self.target))
        doc.core_properties.last_modified_by = "Cora Test"
        doc.save(str(self.target))
        before = self.target.read_bytes()
        self.assertIn("in Word bearbeitet", self.cli(export, ORDER, code=1))
        self.assertEqual(self.target.read_bytes(), before)
        self.exported("--force")

    def test_dry_run_writes_nothing(self):
        self.assertIn("nothing written", self.cli(export, ORDER, "--dry-run"))
        self.assertFalse(self.target.parent.exists())

    def test_missing_template_is_explained(self):
        (self.dir / "study.md").write_text("# Studie\n", encoding="utf-8")
        self.assertRegex(self.cli(export, "study", code=2), r"studie\.dotx not found .*https://www\.hermes\.admin\.ch")

    def test_own_template(self):
        (self.dir / "eigene.dotx").write_bytes(make_template())
        self.config("templates: {study: eigene.dotx}")
        (self.dir / "study.md").write_text("# Studie\n\n## Ausgangslage\n\nText.\n", encoding="utf-8")
        self.cli(export, "study")
        self.assertTrue((self.dir / "word" / "studie.docx").exists())

    def test_template_names_match_the_official_files(self):
        self.assertEqual(templates.slug("QS- und Risikobericht"), "qs-und-risikobericht")
        self.assertEqual(templates.slug("Prüfprotokoll"), "pruefprotokoll")
        self.assertTrue(re.fullmatch(r"etude", templates.slug("Étude")))


if __name__ == "__main__":
    unittest.main()
