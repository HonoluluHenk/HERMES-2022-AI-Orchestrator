#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema>=4.10", "markdown-it-py>=3", "python-docx>=1.1", "pyyaml>=6"]
# ///
"""Export a Markdown project document to Word, using the official HERMES template.

    uv run scripts/export.py study
    uv run scripts/export.py project-initiation-order --dry-run
    uv run scripts/export.py study --out ~/Desktop/studie.docx

The Markdown file stays the master. Cover page and document log come from its front matter,
state.yml and customization.yml. Open points and AI markers stay visible, highlighted.

Templates are not part of this repository. Download them from the document's page on
hermes.admin.ch, or all of them as a ZIP file, in the language of the project documents, and
put them, zipped or not, into docs/hermes/templates/. Another place: --templates or the
environment variable HERMES_TEMPLATES. 'templates' in customization.yml names your own ones.

Writes docs/hermes/word/<name>-v<version>.docx. A file that was edited in Word since the last
export is kept; --force replaces it.
Exit codes: 0 done, 1 blocked, 2 invalid input or files.
"""
import argparse
import os
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import figures  # noqa: E402
import instructions  # noqa: E402
import lookup  # noqa: E402
import state  # noqa: E402
import templates  # noqa: E402
import word  # noqa: E402

COVER_SETTINGS = ("number", "administrative_unit", "business_area", "internal_order")


def front_matter(text):
    front, _ = figures.split(text)
    try:
        data = yaml.load(front or "", state.validate.Loader) or {}
    except yaml.YAMLError as error:
        raise state.Invalid(f"front matter is not valid YAML: {' '.join(str(error).split())}")
    if not isinstance(data, dict):
        raise state.Invalid("front matter must hold 'key: value' lines")
    return {k: str(v) for k, v in data.items() if v is not None and not isinstance(v, (dict, list))}


def day(value):
    """2027-04-30 -> 30.04.2027, the notation of the templates in all languages."""
    return ".".join(reversed(value.split("-"))) if figures.is_date(value) else value


def cover(project, entry, meta, source):
    """Facts for cover page, headers and document log. None: not known."""
    config = project.config.get("project") or {}
    roles = project.state["roles"]
    status, warnings = entry.get("status", "in-progress"), []
    if status == "approved" and entry["approved_hash"] != state.digest(source):
        status = "in-progress"
        warnings.append(project.say("export_changed"))
    return {
        "name": config.get("name"),
        **{key: config.get(key) for key in COVER_SETTINGS},
        "version": meta.get("version"),
        "date": day(meta.get("date", "")) or None,
        "author": meta.get("author"),
        "classification": meta.get("classification"),
        "status": project.say(status),
        "sponsor": ", ".join(roles.get(state.SPONSOR, [])) or None,
        "manager": ", ".join(roles.get(state.MANAGER, [])) or None,
        "approved_by": entry.get("approved_by") if status == "approved" else None,
        "approved_on": day(entry["approved_on"]) if status == "approved" else None,
    }, warnings


def export(args):
    project = state.Project(args.dir)
    item = instructions.resolve(lookup.Index(), project.custom, args.document, ("outcome",))
    entry = project.state["documents"].get(item, {})
    source = args.dir / entry.get("file", f"{item}.md")
    if not source.exists():
        raise state.Invalid(f"{source} not found; write the document first")
    if not state.is_markdown(source):
        raise state.Invalid(f"{source} is not a Markdown file, so there is nothing to export")
    text = source.read_text(encoding="utf-8")
    meta = front_matter(text)
    name = templates.slug(project.name("outcome", item))
    template = templates.find(project, item, args.templates)
    facts, warnings = cover(project, entry, meta, source)
    _, body = figures.split(text)
    document = word.Export(template, facts, project.say, project.lang, source.parent)
    document.fill(body)
    warnings += document.warnings

    version = f"-v{templates.slug(facts['version'])}" if facts["version"] else ""
    target = args.out or args.dir / "word" / f"{name}{version}.docx"
    for warning in warnings:
        print(f"{project.say('export_note')} {warning}")
    opened, marked = len(state.OPEN.findall(text)), len(state.AI_MARK.findall(text))
    print(project.say("export_marks", open=opened, ai=marked))
    edited = target.exists() and not word.untouched(target)
    if edited and not args.force:
        print(project.say("export_edited", file=target))
        if not args.dry_run:
            return 1
    if args.dry_run:
        print(f"dry run, nothing written: {target}")
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    document.save(target, item, project.name("outcome", item))
    print(target)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("document", help="id, official name or everyday term")
    ap.add_argument("--dir", type=Path, default=Path("docs/hermes"))
    ap.add_argument("--templates", type=Path, default=os.environ.get("HERMES_TEMPLATES"),
                    help="folder or ZIP file with the official templates")
    ap.add_argument("--out", type=Path, help="Word file to write")
    ap.add_argument("--force", action="store_true", help="replace a file that was edited in Word")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    try:
        return export(args)
    except (state.Invalid, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
