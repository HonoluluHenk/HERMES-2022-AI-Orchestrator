"""Fill a HERMES Word template with the content of a Markdown document.

All official templates share one structure: cover page with 'label <tab> value' lines, table of
contents, an introduction (chapter 0), the chapters, and a document log. The Markdown chapters
replace the template's chapters; matching headings take over the page orientation. Own
templates work too, as far as they follow that structure.
"""
import copy
import io
import re
import zipfile

import docx
from docx.enum.text import WD_COLOR_INDEX
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Twips
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from markdown_it import MarkdownIt

import state

EXPORTER = "HERMES export"  # 'last modified by'; Word replaces it when someone saves the file
# Cover labels of the official German and English templates, normalized.
LABELS = {
    "date": ("bearbeitungsdatum", "edit date"),
    "version": ("version",),
    "status": ("dokument status", "document status"),
    "classification": ("klassifizierung", "classification"),
    "author": ("autor/-in", "author"),
    "manager": ("projektleiter/in", "project management"),
    "sponsor": ("auftraggeber/in", "project sponsor"),
    "administrative_unit": ("verwaltungseinheit", "administrative unit"),
    "business_area": ("geschäftsbereich", "business area"),
    "internal_order": ("innenauftragsnr.", "internal order no."),
    "number": ("projektnummer", "project number"),
    "pfct": ("pfct bund", "federal pfct"),
}
REQUIRED = ("date", "version", "classification", "author", "manager", "sponsor")
LOG = ("dokument-protokoll", "document log")
PROJECT = re.compile(r"(?:Projektname|Project name)(?:\s*/\s*(?:Projektnummer|Project number))?", re.I)
FOOTER_NUMBERS = re.compile(r"(?:\s*/\s*\[[^\]]*\])+\s*/\s*[\d.]+\s*/\s*")
EMPTY_CELL = re.compile(r"(?:…|\.\.\.|#|\[\d+\]|tt\.mm\.jjjj|dd\.mm\.yyyy|\s)*", re.I)
NUMBERED = re.compile(r"^(?:\d+\.|\d+(?:\.\d+)+\.?)\s+")


def text_of(element):
    return "".join("\t" if e.tag == qn("w:tab") else e.text or ""
                   for e in element.iter(qn("w:t"), qn("w:tab")) if e.getparent().tag != qn("w:tabs"))


def normal(text):
    """For comparing headings and labels: no number, no addition in brackets, lower case."""
    text = NUMBERED.sub("", " ".join(text.split()))
    return re.sub(r"\s*\([^)]*\)\s*$", "", text).strip(" :").lower()


def squeeze(name):
    """The templates write the same style name with different spaces: '6.5pt', '6.5 pt'."""
    return name.replace(" ", "").lower()


def make(tag, **attributes):
    element = OxmlElement(tag)
    for key, value in attributes.items():
        element.set(qn(f"w:{key}"), str(value))
    return element


def remove(element):
    element.getparent().remove(element)


def untouched(path):
    """Whether the file is exactly as an export wrote it."""
    try:
        return docx.Document(str(path)).core_properties.last_modified_by == EXPORTER
    except Exception:  # not a Word file, or damaged: somebody else's, so keep it
        return False


def open_template(data):
    """python-docx refuses templates (.dotx), so declare the content a document."""
    out = io.BytesIO()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
            for name in source.namelist():
                content = source.read(name)
                if name == "[Content_Types].xml":
                    content = content.replace(b"wordprocessingml.template.main+xml",
                                              b"wordprocessingml.document.main+xml")
                target.writestr(name, content)
        return docx.Document(out)
    except (zipfile.BadZipFile, KeyError, ValueError) as error:
        raise state.Invalid(f"the template is not a readable Word file: {error}")


class Export:
    def __init__(self, template, facts, say, lang, folder):
        self.doc = open_template(template)
        self.body = self.doc.element.body
        self.facts, self.say, self.lang, self.folder = facts, say, lang, folder
        self.warnings = []
        self.styles = {s.element.styleId: s.element for s in self.doc.styles}
        self.by_name = {squeeze(e.find(qn("w:name")).get(qn("w:val"))): i
                        for i, e in self.styles.items() if e.find(qn("w:name")) is not None}
        self.numbers = {}

    # --- styles -----------------------------------------------------------------------

    def inherited(self, style_id, path):
        """Nearest element at path in a style or the styles it is based on."""
        for _ in range(10):
            style = self.styles.get(style_id)
            if style is None:
                return None
            found = style.find(path)
            if found is not None:
                return found
            base = style.find(qn("w:basedOn"))
            style_id = base.get(qn("w:val")) if base is not None else None
        return None

    @staticmethod
    def style_id(paragraph):
        found = paragraph.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
        return found.get(qn("w:val")) if found is not None else None

    def level(self, element):
        """Heading level of a body element, starting at 0, or None."""
        if element.tag != qn("w:p") or not text_of(element).strip():
            return None
        found = self.inherited(self.style_id(element), f"{qn('w:pPr')}/{qn('w:outlineLvl')}")
        level = int(found.get(qn("w:val"))) if found is not None else 9
        return level if level < 9 else None

    def hidden(self, element):
        """Help texts and examples: their style hides them, or their table row is hidden."""
        if element.tag == qn("w:tr"):
            return element.find(f"{qn('w:trPr')}/{qn('w:hidden')}") is not None
        found = self.inherited(self.style_id(element), f"{qn('w:rPr')}/{qn('w:vanish')}")
        return found is not None and found.get(qn("w:val")) not in ("0", "false")

    def pick(self, *names):
        return next((self.by_name[squeeze(n)] for n in names if squeeze(n) in self.by_name), None)

    # --- template ---------------------------------------------------------------------

    def read_template(self):
        """Split the body into cover and chapters, and note the page setup of each heading."""
        self.final = self.body.sectPr
        elements = [e for e in self.body if e is not self.final]
        setups = [s for e in elements for s in e.iter(qn("w:sectPr"))] + [self.final]
        self.chapters, self.lead, self.setup_of, self.heading_styles = [], [], {}, {}
        index = 0
        for element in elements:
            level = self.level(element)
            if level is not None:
                self.heading_styles.setdefault(level, self.style_id(element))
                self.setup_of.setdefault(normal(text_of(element)), setups[index])
            if level == 0:
                self.chapters.append([element])
            elif self.chapters:
                self.chapters[-1].append(element)
            else:
                self.lead.append(element)
            index += len(list(element.iter(qn("w:sectPr"))))
        # page setup where the first chapter starts
        self.setup = self.setup_of[normal(text_of(self.chapters[0][0]))] if self.chapters else self.final

    def clean(self, elements):
        """Remove help texts, example rows and rows nobody filled in. Returns what is left."""
        kept = []
        for element in elements:
            for paragraph in list(element.iter(qn("w:p"))):
                if self.hidden(paragraph) and paragraph is not element:
                    for child in [c for c in paragraph if c.tag != qn("w:pPr")]:
                        paragraph.remove(child)
            if element.tag == qn("w:p"):
                for setup in list(element.iter(qn("w:sectPr"))):
                    remove(setup)
                if self.hidden(element):
                    continue
                blank = not text_of(element).strip() and element.find(f".//{qn('w:br')}") is None
                if blank and kept and kept[-1].tag == qn("w:p") and not text_of(kept[-1]).strip():
                    continue
            elif element.tag == qn("w:tbl"):
                rows = list(element.iter(qn("w:tr")))
                for row in rows[1:]:
                    cells = [EMPTY_CELL.fullmatch(text_of(c)) is None for c in row.iter(qn("w:tc"))]
                    if self.hidden(row) or not any(cells) or (len(cells) > 1 and not any(cells[1:])):
                        row.getparent().remove(row)
                if len(list(element.iter(qn("w:tr")))) < 2:
                    continue
            kept.append(element)
        return kept

    def introduction(self, chapter, replaced):
        """The template's chapter 0, without empty parts and parts the Markdown file has."""
        parts = [[]]
        for element in chapter[1:]:
            if self.level(element) is not None:
                parts.append([])
            parts[-1].append(element)
        kept = []
        for part in parts:
            heading = bool(part) and self.level(part[0]) is not None
            if heading and normal(text_of(part[0])) in replaced:
                continue
            left = self.clean(part)
            if heading and not any(text_of(e).strip() for e in left[1:]):
                continue
            kept += left
        while kept and kept[-1].tag == qn("w:p") and not text_of(kept[-1]).strip():
            kept.pop()
        return kept

    # --- cover, headers, document log -------------------------------------------------

    def fill_cover(self):
        labels = {label: key for key, names in LABELS.items() for label in names}
        dropped = []
        for element in list(self.lead):
            if element.tag != qn("w:p"):
                continue
            if self.hidden(element):
                if element.find(f".//{qn('w:sectPr')}") is None:
                    remove(element)
                    self.lead.remove(element)
                continue
            label, tab, _ = text_of(element).partition("\t")
            key = labels.get(normal(label)) if tab else None
            if key is None:
                continue
            value = self.facts.get(key)
            if value is None and key in REQUIRED:
                value = self.say("export_open", label=label.strip())
            if value is None:
                dropped.append(label.strip())
                remove(element)
                self.lead.remove(element)
            else:
                self.set_value(element, value)
        if dropped:
            self.warnings.append(self.say("export_dropped", labels=", ".join(dropped)))

    def set_value(self, paragraph, value):
        """Replace what follows the first tab, keeping bookmarks, which footers refer to."""
        after, first = False, None
        for node in list(paragraph.iter()):
            if node.tag == qn("w:tab") and node.getparent().tag == qn("w:r") and not after:
                after = True
            elif after and node.tag == qn("w:t"):
                if first is None:
                    first = node
                else:
                    node.text = ""
        for control in list(paragraph.iter(qn("w:sdt"), qn("w:fldSimple"))):
            # a list of fixed values or today's date would not hold the value
            content = control.find(qn("w:sdtContent")) if control.tag == qn("w:sdt") else control
            for child in list(content):
                control.addprevious(child)
            remove(control)
        if first is None:
            run = make("w:r")
            first = OxmlElement("w:t")
            run.append(first)
            paragraph.append(run)
        first.text = value
        first.set(qn("xml:space"), "preserve")
        run = Run(first.getparent(), Paragraph(paragraph, self.doc._body))
        if state.OPEN.search(value):
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW

    def stories(self):
        """Roots of the cover, the headers and the footers."""
        yield from self.lead
        for part in self.doc.part.package.iter_parts():
            if re.match(r"/word/(header|footer)\d*\.xml", str(part.partname)):
                yield part.element

    def fill_stories(self, file_name):
        facts = self.facts
        title = " / ".join(v for v in (facts["name"], facts["number"]) if v) or self.say("export_open", label="Name")
        replace = {name: facts[key] or "" for key in ("administrative_unit", "business_area")
                   for name in LABELS[key]}
        classes = ("nicht klassifiziert", "not classified", "unclassified")
        for root in self.stories():
            for paragraph in root.iter(qn("w:p")):
                self.freeze_dates(paragraph)
                texts = [t for t in paragraph.iter(qn("w:t"))
                         if next(t.iterancestors(qn("w:p"))) is paragraph]
                joined = "".join(t.text or "" for t in texts)
                new = PROJECT.sub(lambda _: title, joined)
                new = FOOTER_NUMBERS.sub(f" / {facts['version'] or ''} / ", new)
                key = new.strip().lower()
                if root.tag != qn("w:p"):  # headers and footers only
                    new = replace.get(key, new)
                    if key in classes:
                        new = facts["classification"] or ""
                if new != joined:
                    for node in texts:
                        node.text = ""
                    texts[0].text = new
                    texts[0].set(qn("xml:space"), "preserve")
            for field in root.iter(qn("w:fldSimple")):
                if "FILENAME" in field.get(qn("w:instr"), ""):
                    texts = list(field.iter(qn("w:t")))
                    for node in texts:
                        node.text = ""
                    if texts:
                        texts[0].text = file_name

    def freeze_dates(self, paragraph):
        """Replace fields that show today's date by the date of the document."""
        date = self.facts["date"] or ""
        for field in list(paragraph.iter(qn("w:fldSimple"))):
            if re.match(r"\s*DATE\b", field.get(qn("w:instr"), "")):
                for child in list(field):
                    field.addprevious(child)
                texts = [t for t in paragraph.iter(qn("w:t"))]
                remove(field)
                if texts:
                    texts[-1].text = date
        runs, inside, shown = list(paragraph.iter(qn("w:r"))), False, None
        for run in runs:
            mark = run.find(qn("w:fldChar"))
            kind = mark.get(qn("w:fldCharType")) if mark is not None else None
            if kind == "begin":
                following = runs[runs.index(run) + 1:]
                code = next((r.find(qn("w:instrText")) for r in following
                             if r.find(qn("w:instrText")) is not None), None)
                inside = code is not None and bool(re.match(r"\s*DATE\b", code.text or ""))
                shown = None
            if not inside:
                continue
            if run.find(qn("w:t")) is not None:
                for node in run.findall(qn("w:t")):
                    node.text = date if shown is None else ""
                    shown = node
            else:
                remove(run)
            if kind == "end":
                inside = False

    def fill_log(self, chapter):
        """Change control gets this version, release gets the approval; reviews are not recorded."""
        facts = self.facts
        tables = [e for e in chapter if e.tag == qn("w:tbl")]
        rows = ((facts["version"], facts["author"], facts["date"], ""), None,
                (facts["version"], facts["approved_by"], facts["approved_on"], "")
                if facts["approved_by"] else None)
        if len(tables) != 3:
            self.warnings.append(self.say("export_log"))
            return
        for table, values in zip(tables, rows):
            row = list(table.iter(qn("w:tr")))[1]
            for i, cell in enumerate(row.iter(qn("w:tc"))):
                texts = list(cell.iter(qn("w:t")))
                for node in texts:
                    node.text = ""
                value = values[i] if values and i < len(values) else None
                if value:
                    Paragraph(cell.find(qn("w:p")), self.doc._body).add_run(value)

    # --- content ----------------------------------------------------------------------

    def fill(self, markdown):
        self.read_template()
        self.fill_cover()
        tokens = MarkdownIt("commonmark").enable(["table", "strikethrough"]).parse(markdown)
        tops = [t for t in tokens if t.type == "heading_open" and t.tag == "h1"]
        self.shift = 1 if len(tops) == 1 else 0  # a single '#' heading is the document's title
        headings = {normal(tokens[i + 1].content): int(t.tag[1]) - 1 - self.shift
                    for i, t in enumerate(tokens) if t.type == "heading_open"}
        chapters = list(self.chapters)
        for element in [e for c in chapters for e in c]:
            remove(element)
        intro = chapters.pop(0) if chapters else None
        log = next((c for c in chapters if normal(text_of(c[0])) in LOG), None)
        if log is not None:
            chapters.remove(log)

        preface, content = self.split_preface(tokens)
        own_intro = intro is not None and headings.get(normal(text_of(intro[0]))) == 0
        if intro is not None and not own_intro:
            self.add(intro[0])
            self.render(preface)
            for element in self.introduction(intro, headings):
                self.add(element)
        else:
            self.render(preface)
        self.render(content)
        missing = [text_of(c[0]).strip() for c in chapters if normal(text_of(c[0])) not in headings]
        if missing:
            self.warnings.append(self.say("export_chapters", chapters=", ".join(missing)))
        if log is not None and normal(text_of(log[0])) not in headings:
            self.fill_log(log)
            for element in log:
                for setup in list(element.iter(qn("w:sectPr"))):
                    remove(setup)
            self.turn(self.setup_of[normal(text_of(log[0]))])
            for element in log:
                self.add(element)
        # the last page setup belongs to the end of the body
        if self.setup is not self.final:
            self.body.replace(self.final, copy.deepcopy(self.setup))
        self.refresh_contents()

    def split_preface(self, tokens):
        """Text before the first chapter, without the title, and the rest."""
        preface, depth = [], self.shift
        for i, token in enumerate(tokens):
            if token.type == "heading_open" and int(token.tag[1]) - 1 - depth >= 0:
                return [t for t in preface if not t.meta.get("title")], tokens[i:]
            if token.type == "heading_open":
                for part in tokens[i:i + 3]:
                    part.meta["title"] = True
            preface.append(token)
        return [t for t in preface if not t.meta.get("title")], []

    def add(self, element):
        self.body.sectPr.addprevious(element)
        return element

    def last(self):
        return self.body.sectPr.getprevious()

    def paragraph(self, style=None, after=None):
        element = self.add(OxmlElement("w:p"))
        paragraph = Paragraph(element, self.doc._body)
        if style:
            element.get_or_add_pPr().insert(0, make("w:pStyle", val=style))
        if after is not None:
            paragraph.paragraph_format.space_after = Twips(after)
        previous = element.getprevious()
        if previous is not None and previous.tag == qn("w:tbl") and style not in self.heading_styles.values():
            paragraph.paragraph_format.space_before = Twips(160)
        return paragraph

    def turn(self, setup):
        """Start a new section if the page size differs, as between portrait and landscape."""
        def size(s):
            page = s.find(qn("w:pgSz"))
            return (page.get(qn("w:w")), page.get(qn("w:h"))) if page is not None else None
        if setup is self.setup or size(setup) == size(self.setup):
            return
        last = self.last()
        if last is None or last.tag != qn("w:p") or last.find(f".//{qn('w:sectPr')}") is not None:
            last = self.add(OxmlElement("w:p"))
        last.get_or_add_pPr().append(copy.deepcopy(self.setup))
        self.setup = setup

    def width(self):
        """Text width of the current page setup in twips."""
        page, margin = self.setup.find(qn("w:pgSz")), self.setup.find(qn("w:pgMar"))
        if page is None or margin is None:
            return 9000
        return int(page.get(qn("w:w"))) - int(margin.get(qn("w:left"))) - int(margin.get(qn("w:right")))

    def render(self, tokens):
        lists, i, quote = [], 0, 0
        while i < len(tokens):
            token = tokens[i]
            kind = token.type
            if kind == "heading_open":
                self.heading(int(token.tag[1]) - 1 - self.shift, tokens[i + 1])
                i += 2
            elif kind in ("bullet_list_open", "ordered_list_open"):
                lists.append([kind.startswith("ordered"), None, False])
                if lists[-1][0]:
                    lists[-1][1] = self.numbering("decimal", int(token.attrGet("start") or 1))
            elif kind in ("bullet_list_close", "ordered_list_close"):
                lists.pop()
                if not lists and self.last() is not None and self.last().tag == qn("w:p"):
                    Paragraph(self.last(), self.doc._body).paragraph_format.space_after = Twips(140)
            elif kind == "list_item_open":
                lists[-1][2] = True
            elif kind == "blockquote_open":
                quote += 1
            elif kind == "blockquote_close":
                quote -= 1
            elif kind == "inline":
                self.text(token, lists, quote)
            elif kind in ("fence", "code_block"):
                paragraph = self.paragraph(after=140)
                for n, line in enumerate(token.content.rstrip("\n").split("\n")):
                    run = paragraph.add_run()
                    if n:
                        run.add_break()
                    run.add_text(line)
                    run.font.name = "Courier New"
            elif kind == "html_block":
                if not re.fullmatch(r"\s*(<!--.*?-->\s*)+", token.content, re.S):
                    self.paragraph(after=140).add_run(token.content.strip())
            elif kind == "table_open":
                end = next(j for j in range(i, len(tokens)) if tokens[j].type == "table_close")
                self.table(tokens[i:end])
                i = end
            i += 1

    def heading(self, level, inline):
        known = self.setup_of.get(normal(inline.content))
        if known is not None:
            self.turn(known)
        style = self.pick(f"H_Überschrift {level + 1} 10.5pt") or self.heading_styles.get(level) \
            or self.pick(f"heading {level + 1}")
        paragraph = self.paragraph(style)
        paragraph.paragraph_format.keep_with_next = True
        inline.children[0].content = NUMBERED.sub("", inline.children[0].content) if inline.children else ""
        self.inline(paragraph, inline, bold=not style)

    def text(self, token, lists, quote):
        if not lists:
            paragraph = self.paragraph(after=140)
            if quote:
                paragraph.paragraph_format.left_indent = Twips(400 * quote)
            return self.inline(paragraph, token)
        ordered, number, first = lists[-1]
        depth = min(len(lists), 3) - 1
        bullet = self.pick("H_Aufzählung 10.5pt" if depth == 0 else f"H_Aufzählung {depth + 1} 10.5pt")
        paragraph = self.paragraph(bullet if first and not ordered else None, after=40)
        if first and (ordered or not bullet):
            number = number or self.numbering("bullet", 1)
            properties = make("w:numPr")
            properties.append(make("w:ilvl", val=depth))
            properties.append(make("w:numId", val=number))
            paragraph._p.get_or_add_pPr()._insert_numPr(properties)
        elif not first:  # second paragraph of the same item
            paragraph.paragraph_format.left_indent = Twips(360 * (depth + 1))
        lists[-1][2] = False
        self.inline(paragraph, token)

    def numbering(self, kind, start):
        """A new list in the template's numbering part; returns its id."""
        root = self.doc.part.numbering_part.element
        if kind not in self.numbers:
            ids = [int(a.get(qn("w:abstractNumId"))) for a in root.findall(qn("w:abstractNum"))]
            abstract = make("w:abstractNum", abstractNumId=max(ids, default=0) + 1)
            abstract.append(make("w:multiLevelType", val="hybridMultilevel"))
            for depth in range(3):
                level = make("w:lvl", ilvl=depth)
                level.append(make("w:start", val=1))
                level.append(make("w:numFmt", val=kind))
                level.append(make("w:lvlText", val="•" if kind == "bullet" else f"%{depth + 1}."))
                level.append(make("w:lvlJc", val="left"))
                properties = make("w:pPr")
                properties.append(make("w:ind", left=360 * (depth + 1), hanging=360))
                level.append(properties)
                abstract.append(level)
            first = root.find(qn("w:num"))
            if first is not None:
                first.addprevious(abstract)
            else:
                root.append(abstract)
            self.numbers[kind] = abstract.get(qn("w:abstractNumId"))
        number = max((int(n.get(qn("w:numId"))) for n in root.findall(qn("w:num"))), default=0) + 1
        entry = make("w:num", numId=number)
        entry.append(make("w:abstractNumId", val=self.numbers[kind]))
        for depth in range(3):
            override = make("w:lvlOverride", ilvl=depth)
            override.append(make("w:startOverride", val=start if depth == 0 else 1))
            entry.append(override)
        numbers = root.findall(qn("w:num"))
        if numbers:
            numbers[-1].addnext(entry)
        else:
            root.append(entry)
        return number

    def inline(self, paragraph, token, bold=False):
        """Write formatted text. Open points are highlighted yellow, AI markers turquoise."""
        pieces, strong, emphasis, strike, link = [], int(bold), 0, 0, None
        for child in token.children or []:
            kind = child.type
            if kind == "strong_open":
                strong += 1
            elif kind == "strong_close":
                strong -= 1
            elif kind == "em_open":
                emphasis += 1
            elif kind == "em_close":
                emphasis -= 1
            elif kind == "s_open":
                strike += 1
            elif kind == "s_close":
                strike -= 1
            elif kind == "link_open":
                link = child.attrGet("href")
            elif kind == "link_close":
                link = None
            elif kind == "image":
                pieces.append((None, child, None))
            elif kind == "html_inline" and child.content.startswith("<!--"):
                continue
            else:
                text = {"softbreak": " ", "hardbreak": "\n"}.get(kind, child.content)
                if kind == "html_inline" and re.fullmatch(r"<br\s*/?>", text, re.I):
                    text = "\n"
                pieces.append((text, (bool(strong), bool(emphasis), bool(strike), kind == "code_inline"), link))
        whole = "".join(text or "" for text, _, _ in pieces)
        marks = [(m.start(), m.end(), WD_COLOR_INDEX.YELLOW) for m in state.OPEN.finditer(whole)] + \
                [(m.start(), m.end(), WD_COLOR_INDEX.TURQUOISE) for m in state.AI_MARK.finditer(whole)]
        cuts = sorted({c for start, end, _ in marks for c in (start, end)})
        position = 0
        for text, form, link in pieces:
            if text is None:
                self.image(paragraph, form)
                continue
            stops = [position, *(c for c in cuts if position < c < position + len(text)), position + len(text)]
            for start, end in zip(stops, stops[1:]):
                run = self.run(paragraph, text[start - position:end - position], link)
                run.bold, run.italic, run.font.strike = (v or None for v in form[:3])
                if form[3]:
                    run.font.name = "Courier New"
                colour = next((c for a, b, c in marks if a <= start < b), None)
                if colour:
                    run.font.highlight_color = colour
            position += len(text)

    def run(self, paragraph, text, link):
        run = paragraph.add_run()
        for n, line in enumerate(text.split("\n")):
            if n:
                run.add_break()
            run.add_text(line)
        if link and re.match(r"(https?|mailto):", link):  # links to other Markdown files lead nowhere in Word
            holder = OxmlElement("w:hyperlink")
            holder.set(qn("r:id"), self.doc.part.relate_to(link, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
            run._r.addprevious(holder)
            holder.append(run._r)
            style = self.pick("Hyperlink")
            if style:
                run._r.get_or_add_rPr().insert(0, make("w:rStyle", val=style))
        return run

    def image(self, paragraph, token):
        source = token.attrGet("src") or ""
        file = self.folder / source
        try:
            shape = paragraph.add_run().add_picture(str(file))
        except Exception:  # missing, from the web, or a format Word cannot show
            self.warnings.append(self.say("export_image", file=source))
            paragraph.add_run(f"[{token.content or source}]")
            return
        limit = Emu(self.width() * 635)
        if shape.width > limit:
            shape.height, shape.width = int(shape.height * limit / shape.width), limit

    def table(self, tokens):
        rows, aligns = [], []
        for i, token in enumerate(tokens):
            if token.type == "tr_open":
                rows.append([])
            elif token.type in ("th_open", "td_open"):
                rows[-1].append(tokens[i + 1])
                if token.type == "th_open":
                    style = token.attrGet("style") or ""
                    aligns.append(style.split(":")[-1] if style else None)
        if self.last() is not None and self.last().tag == qn("w:tbl"):
            self.paragraph()  # Word would join two tables that touch
        widths = self.columns([[c.content for c in row] for row in rows])
        table = make("w:tbl")
        properties = make("w:tblPr")
        style = self.pick("BE: Tabelle 1", "Table Grid")
        if style:
            properties.append(make("w:tblStyle", val=style))
        properties.append(make("w:tblW", w=sum(widths), type="dxa"))
        properties.append(make("w:tblLayout", type="fixed"))
        margins = make("w:tblCellMar")
        margins.append(make("w:top", w=28, type="dxa"))
        margins.append(make("w:bottom", w=57, type="dxa"))
        margins.append(make("w:right", w=85, type="dxa"))
        properties.append(margins)
        properties.append(make("w:tblLook", val="04A0", firstRow=1, lastRow=0, firstColumn=1, lastColumn=0,
                               noHBand=0, noVBand=1))
        table.append(properties)
        grid = make("w:tblGrid")
        for width in widths:
            grid.append(make("w:gridCol", w=width))
        table.append(grid)
        self.add(table)
        for n, row in enumerate(rows):
            line = make("w:tr")
            setup = make("w:trPr")
            setup.append(make("w:cantSplit"))
            if n == 0:
                setup.append(make("w:tblHeader"))
            line.append(setup)
            table.append(line)
            cell_style = self.pick("H_Tab_Tit 6.5pt") if n == 0 else self.pick("H_Tab_Text 8.5 pt")
            for width, align, content in zip(widths, aligns, row):
                cell = make("w:tc")
                cell_setup = make("w:tcPr")
                cell_setup.append(make("w:tcW", w=width, type="dxa"))
                cell.append(cell_setup)
                element = OxmlElement("w:p")
                if cell_style:
                    element.get_or_add_pPr().append(make("w:pStyle", val=cell_style))
                if align in ("right", "center"):
                    element.get_or_add_pPr().append(make("w:jc", val=align))
                cell.append(element)
                line.append(cell)
                self.inline(Paragraph(element, self.doc._body), content)

    def columns(self, rows):
        """Column widths in twips: room for the longest word, the rest by amount of text."""
        total, count = self.width(), len(rows[0])
        least, weight = [], []
        for column in range(count):
            cells = [re.sub(r"\]\([^)]*\)|[*`]", "", row[column]) for row in rows]
            words = [len(w) for c in cells[1:] for w in re.split(r"[\s/-]+", c)] or [0]
            head = max(len(w) for w in re.split(r"[\s/-]+", cells[0]))
            least.append(220 + max(min(max(words), 22) * 105, head * 80))
            weight.append(sum(len(c) for c in cells[1:]) ** 0.7 + 1)
        if sum(least) >= total:
            widths = [int(total * w / sum(least)) for w in least]
        else:
            spare = total - sum(least)
            widths = [int(a + spare * w / sum(weight)) for a, w in zip(least, weight)]
        widths[-1] += total - sum(widths)
        return widths

    # --- finish -----------------------------------------------------------------------

    def refresh_contents(self):
        """List the new headings in the table of contents; Word adds the page numbers on opening."""
        contents = next((e for e in self.lead if e.tag == qn("w:sdt")), None)
        if contents is None:
            return
        starts = [p for p in contents.iter(qn("w:p"))
                  if any("TOC" in (i.text or "") for i in p.iter(qn("w:instrText")))]
        if not starts:
            return
        first = starts[0]
        entries = [first, *first.itersiblings(qn("w:p"))]
        holder = first.getparent()
        style = {n: self.pick(f"toc {n + 1}") for n in range(3)}
        instruction = next(i.text for i in first.iter(qn("w:instrText")) if "TOC" in (i.text or ""))
        place = holder.index(first)
        for paragraph in entries:
            remove(paragraph)
        headings = [(self.level(e), text_of(e)) for e in self.body if e.tag == qn("w:p") and e not in self.lead]
        lines = []
        for level, text in headings:
            if level is None or level > 2:
                continue
            line = OxmlElement("w:p")
            if style[level]:
                line.get_or_add_pPr().append(make("w:pStyle", val=style[level]))
            Paragraph(line, self.doc._body).add_run(text)
            lines.append(line)
        if not lines:
            return
        for kind in ("separate", "code", "begin"):
            run = make("w:r")
            if kind == "code":
                code = OxmlElement("w:instrText")
                code.text = instruction
                code.set(qn("xml:space"), "preserve")
                run.append(code)
            else:
                run.append(make("w:fldChar", fldCharType=kind))
            properties = lines[0].find(qn("w:pPr"))
            if properties is not None:
                properties.addnext(run)
            else:
                lines[0].insert(0, run)
        end = make("w:r")
        end.append(make("w:fldChar", fldCharType="end"))
        lines[-1].append(end)
        for offset, line in enumerate(lines):
            holder.insert(place + offset, line)
        settings = self.doc.settings.element
        if settings.find(qn("w:updateFields")) is None:
            # its place in the schema: before hdrShapeDefaults and footnotePr
            after = next((settings.find(qn(n)) for n in ("w:hdrShapeDefaults", "w:footnotePr", "w:endnotePr",
                                                         "w:compat") if settings.find(qn(n)) is not None), None)
            update = make("w:updateFields", val="true")
            if after is not None:
                after.addprevious(update)
            else:
                settings.append(update)

    def save(self, path, item, title):
        self.fill_stories(path.name)
        for key, relation in list(self.doc.part.rels.items()):
            if relation.reltype.endswith("/keyMapCustomizations"):  # shortcuts for template authors
                del self.doc.part.rels[key]
        about = self.doc.core_properties
        about.title, about.subject = f"{title}: {self.facts['name']}" if self.facts["name"] else title, item
        about.author = self.facts["author"] or ""
        about.version = self.facts["version"] or ""
        about.language = self.lang
        about.last_modified_by = EXPORTER
        self.doc.save(str(path))
