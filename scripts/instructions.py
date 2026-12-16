#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema>=4.10", "pyyaml>=6"]
# ///
"""Print everything an agent needs for one piece of work, assembled from the method,
the project's state and its customization.yml.

    uv run scripts/instructions.py draft project-initiation-order
    uv run scripts/instructions.py check study
    uv run scripts/instructions.py run initiation

Works on docs/hermes; use --dir for another folder. Without a project it prints the
method facts only. Exit codes: 0 done, 2 invalid input or files.
"""
import argparse
import contextlib
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lookup  # noqa: E402
import state  # noqa: E402

METHOD = state.validate.ROOT / "method"
USES = ("explain", "draft", "check", "run")


def section(title, body):
    return f"<{title}>\n{str(body).strip()}\n</{title}>" if body else ""


def facts(index, item, lang, modules):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        lookup.show(index, item, lang, modules)
    return out.getvalue()


def prompts(project, use, item):
    chosen = ((project.config.get("prompts") or {}).get(use)) or {}
    texts = []
    for key in ("all", item):
        prompt = chosen.get(key)
        if isinstance(prompt, dict):
            prompt = (project.folder / prompt["file"]).read_text(encoding="utf-8")
        if prompt:
            texts.append(prompt.strip())
    return "\n".join(texts)


def writable(index, stem, custom):
    """Tasks, phases, states and milestones have no document."""
    return stem in custom or index.entries.get(f"outcome/{stem}", {}).get("category") in ("document", "checklist")


def documents(project):
    """Existing documents, as sources and for consistency."""
    return "\n".join(f"- {k}: {project.folder / d['file']} ({d['status']})"
                     for k, d in project.state["documents"].items())


def resolve(index, custom, item, kinds=("outcome", "task", "phase")):
    """Return the id that an id, an official name or an everyday term stands for."""
    if item in custom:
        return item
    keys = [k for k in index.find(item) if k.split("/")[0] in kinds]
    if len(keys) != 1:
        hint = f"; candidates: {', '.join(keys)}" if keys else ""
        names = f"{', '.join(kinds[:-1])} or {kinds[-1]}" if len(kinds) > 1 else kinds[0]
        raise state.Invalid(f"'{item}' does not name one {names}{hint}")
    return keys[0] if len(kinds) > 1 else keys[0].split("/")[1]


def build(use, item, folder):
    index = lookup.Index()
    project = state.Project(folder) if (folder / "state.yml").exists() else None
    custom = project.custom if project else {}
    key = resolve(index, custom, item)
    stem = key.split("/")[-1]
    parts = []
    if item in custom:
        parts.append(section("outcome", "\n".join(f"{k}: {v}" for k, v in custom[item].items())))
    else:
        parts.append(section("method", facts(
            index, key, project.lang if project else "en", project.modules() if project else None)))
    for folder_name, title in (("outlines", "outline"), ("guides/phases", "phase_guide")):
        file = METHOD / folder_name / f"{stem}.md"
        if file.exists():
            parts.append(section(title, file.read_text(encoding="utf-8")))
    if use != "explain":
        parts.append(section("working_rules", (METHOD / "working-rules.md").read_text(encoding="utf-8")))
    if project:
        config = project.config
        parts.append(section("project", "\n".join([
            f"name: {(config.get('project') or {}).get('name') or 'not set'}",
            f"document language: {project.lang}",
            f"phase: {project.phase() or 'not started'}",
            *([f"file: {project.folder / project.state['documents'].get(stem, {}).get('file', stem + '.md')}"]
              if writable(index, stem, custom) else []),
            *(f"{role}: {', '.join(people)}" for role, people in project.state["roles"].items())])))
        parts.append(section("existing_documents", documents(project)))
        parts.append(section("context", config.get("context")))
        parts.append(section("rules", "\n".join(f"- {r}" for r in (config.get("rules") or {}).get(stem, []))))
        parts.append(section("project_prompt", prompts(project, use, stem)))
        template = (config.get("templates") or {}).get(stem)
        parts.append(section("own_template", template and project.folder / template))
    return "\n\n".join(p for p in parts if p)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("use", choices=USES)
    ap.add_argument("item", help="outcome, task or phase: id, official name or everyday term")
    ap.add_argument("--dir", type=Path, default=Path("docs/hermes"))
    args = ap.parse_args()
    try:
        print(build(args.use, args.item, args.dir))
    except state.Invalid as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
