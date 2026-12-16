#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema>=4.10", "pyyaml>=6"]
# ///
"""Validate a customization.yml: first against the JSON Schema, then references.

    uv run scripts/validate.py docs/hermes/customization.yml

The schema covers structure. Checked here is what a schema cannot express: that ids
exist in HERMES or in the file itself, that files exist, and that 'requires' has no cycle.
Exit code 0 means valid, 1 means problems were found.
"""
import argparse
import json
import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
SUPPORTED = 1


class Loader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate keys, which YAML would silently overwrite."""


def _mapping(loader, node):
    seen = set()
    for key, _ in node.value:
        if key.value in seen:
            raise yaml.constructor.ConstructorError(
                None, None, f"duplicate key '{key.value}'", key.start_mark)
        seen.add(key.value)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=True)


Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)
# Keep dates as text, so that quoted and unquoted dates mean the same.
Loader.yaml_implicit_resolvers = {
    first: [r for r in resolvers if r[0] != "tag:yaml.org,2002:timestamp"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()}


def check_version(data):
    if not isinstance(data, dict):
        return ["file must contain settings, starting with 'format_version: 1'"]
    version = data.get("format_version")
    if type(version) is not int or version < 1:
        return ["format_version: missing or not a whole number; add 'format_version: 1'"]
    if version > SUPPORTED:
        return [f"format_version: {version} is newer than supported ({SUPPORTED}); update the skills"]
    return []


def check_schema(data, kind):
    schema = json.loads((ROOT / "schemas" / f"{kind}.v{data['format_version']}.schema.json")
                        .read_text(encoding="utf-8"))
    errors = sorted(Draft202012Validator(schema).iter_errors(data), key=lambda e: e.json_path)
    return [f"{e.json_path.removeprefix('$.')}: {e.message}" for e in errors]


def check_references(data, folder):
    entries = json.loads((ROOT / "method" / "index.json").read_text(encoding="utf-8"))["entries"]
    ids = {}
    for key in entries:
        kind, stem = key.split("/")
        ids.setdefault(kind, set()).add(stem)
    decisions = {k.split("/")[1] for k, e in entries.items() if e.get("decision")}
    custom = data.get("outcomes") or {}
    outcomes = ids["outcome"] | custom.keys()
    found = []

    def known(where, value, allowed, what):
        if value not in allowed:
            found.append(f"{where}: unknown {what} '{value}'")

    def exists(where, path):
        if not (folder / path).is_file():
            found.append(f"{where}: file not found: {path}")

    method = data.get("method") or {}
    if method.get("scenario"):
        known("method.scenario", method["scenario"], ids["scenario"], "scenario")
    for module in method.get("add_modules") or []:
        known("method.add_modules", module, ids["module"], "module")
    for key in data.get("rules") or {}:
        known("rules", key, outcomes, "outcome")
    for check, rules in (data.get("checks") or {}).items():
        for key in rules or {}:
            known(f"checks.{check}", key, outcomes | {"all"}, "outcome")
    for key, path in (data.get("templates") or {}).items():
        known("templates", key, outcomes, "outcome")
        exists(f"templates.{key}", path)
    for skill, prompts in (data.get("prompts") or {}).items():
        for key, prompt in (prompts or {}).items():
            known(f"prompts.{skill}", key, outcomes | ids["task"] | ids["phase"] | {"all"},
                  "outcome, task or phase")
            if isinstance(prompt, dict):
                exists(f"prompts.{skill}.{key}", prompt["file"])
    for key, outcome in custom.items():
        if key in ids["outcome"]:
            found.append(f"outcomes.{key}: already a HERMES outcome; use 'rules' to extend it")
        known(f"outcomes.{key}.responsible", outcome["responsible"], ids["role"], "role")
        for ref in outcome.get("requires") or []:
            known(f"outcomes.{key}.requires", ref, outcomes, "outcome")
        for ref in outcome.get("blocks") or []:
            known(f"outcomes.{key}.blocks", ref, decisions, "decision task")

    # A cycle exists if some outcomes can never have all their requirements met.
    waiting = {k: set(o.get("requires") or []) & custom.keys() for k, o in custom.items()}
    while ready := [k for k, needs in waiting.items() if not needs & waiting.keys()]:
        for key in ready:
            del waiting[key]
    if waiting:
        found.append(f"outcomes: 'requires' forms a cycle: {', '.join(sorted(waiting))}")
    return found


def read(path, kind):
    """Return (data, problems) after the version and schema checks for this kind of file."""
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        return None, [f"cannot read file: {error}"]
    return data, check_version(data) or check_schema(data, kind)


def validate(path):
    data, found = read(path, "customization")
    return found or check_references(data, path.parent)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", type=Path)
    path = ap.parse_args().file
    found = validate(path)
    for problem in found:
        print(f"{path}: {problem}")
    if not found:
        print(f"{path}: valid")
    return 1 if found else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
