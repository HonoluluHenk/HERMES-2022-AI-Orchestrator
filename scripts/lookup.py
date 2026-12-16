#!/usr/bin/env python3
"""Look up HERMES method facts without loading the whole index. Standard library only.

    python scripts/lookup.py show study             # one entry: id, official name or glossary term
    python scripts/lookup.py search Datenschutz     # matches in names, briefs and glossary
    python scripts/lookup.py phase initiation       # tasks, outcomes and roles in a phase
    python scripts/lookup.py phase concept --modules it-system,tests
    python scripts/lookup.py check                  # integrity of index, briefs and glossary

Add --lang de|fr|it|en for names and links (default: the project's language, else en), --json for raw data.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "method"
MAX_BRIEF_WORDS = 25


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


KINDS = {"scenario": ("scenario", "scenarios", "szenario", "szenarien", "scénario", "scénarios", "scenari"),
         "module": ("module", "modules", "modul", "modulo", "moduli"),
         "role": ("role", "roles", "rolle", "rollen", "rôle", "rôles", "ruolo", "ruoli"),
         "phase": ("phase", "phases", "phasen", "fase", "fasi")}


class Index:
    def __init__(self):
        raw = load("index.json")
        self.entries, self.relations = raw["entries"], raw["relations"]
        self.briefs, self.glossary = load("briefs.json"), load("glossary.json")

    def name(self, key, lang):
        return self.entries[key]["names"][lang]

    def find(self, query):
        """Exact matches on id or name; failing that, on a glossary term."""
        q = query.strip().lower()
        hits = [k for k, e in self.entries.items()
                if q in (k, k.split("/")[1]) or q in (n.lower() for n in e["names"].values())]
        return hits or [k for g in self.glossary if q in g["terms"] for k in g["entries"]]

    def notes(self, query):
        """Glossary explanations of terms that are no HERMES entry themselves."""
        return [g["note"] for g in self.glossary if "note" in g and query.strip().lower() in g["terms"]]

    def search(self, query):
        q = query.strip().lower()
        hits = self.find(query)
        hits += [k for k in self.entries if q in KINDS.get(k.split("/")[0], ())]  # "scenarios": all of them
        hits += [k for k, e in self.entries.items()
                 if any(q in t.lower() for t in (*e["names"].values(), self.briefs.get(k, "")))]
        return list(dict.fromkeys(hits))

    def related(self, key):
        kind, stem = key.split("/")
        if kind in ("task", "outcome", "module"):
            return [r for r in self.relations if r[kind] == stem]
        if kind == "role":
            return [r for r in self.relations if stem in r["responsible"] + r["involved"]]
        if kind == "phase":
            return [r for r in self.relations if stem in r["phases"]]
        return []


def relation_lines(ix, relations, lang, subject=""):
    """One line per task and outcome. Repetitions across modules are merged, and what the
    subject itself already says (its own name) is left out."""
    names = lambda kind, ids: ", ".join(ix.name(f"{kind}/{i}", lang) for i in ids)
    merged = {}
    for r in relations:
        line = merged.setdefault((r["task"], r["outcome"]), {k: [] for k in ("module", "phases", "responsible", "involved")})
        for field, values in (("module", [r["module"]]), *((f, r[f]) for f in ("phases", "responsible", "involved"))):
            line[field] += [v for v in values if v not in line[field]]
    for (task, outcome), line in merged.items():
        flag = " [minimum required]" if ix.entries[f"outcome/{outcome}"].get("minimum_required") else ""
        involved = [i for i in line["involved"] if i not in line["responsible"]]
        parts = [f"- {names('task', [task])} -> {names('outcome', [outcome])} ({outcome}){flag}",
                 "" if subject.startswith("module/") else f"module: {names('module', line['module'])}",
                 "" if subject.startswith("phase/") else f"phases: {names('phase', line['phases'])}",
                 f"responsible: {names('role', line['responsible'])}",
                 f"involved: {names('role', involved)}" if involved else ""]
        yield " | ".join(p for p in parts if p)


def show(ix, key, lang, modules=None):
    e = ix.entries[key]
    print(f"# {e['names'][lang]} ({key})\n{ix.briefs[key]}")
    print("names: " + " | ".join(f"{l}: {n}" for l, n in e["names"].items()))
    for field in ("category", "minimum_required", "decision", "level", "partner_groups",
                  "phases", "modules", "template"):
        if e.get(field) not in (None, []):
            value = e[field]
            print(f"{field}: {', '.join(value) if isinstance(value, list) else value}")
    print("source:", e["links"][lang])
    rel = [r for r in ix.related(key) if not modules or r["module"] in modules or not key.startswith("phase/")]
    if key.startswith("phase/"):  # long: keep to what every project needs; 'phase' prints all
        rel = [r for r in rel if ix.entries[f"outcome/{r['outcome']}"].get("minimum_required")]
    title = "relations, minimum required only:" if key.startswith("phase/") else "relations:"
    if key.startswith("role/"):  # leading roles are involved in nearly everything
        leads = [r for r in rel if key.split("/")[1] in r["responsible"]]
        title = f"responsible for (also involved in {len(rel) - len(leads)} others):" if leads else "involved in:"
        rel = leads or rel
    if rel:
        print(title)
        print("\n".join(relation_lines(ix, rel, lang, key)))


def check(ix):
    found = [f"no brief: {k}" for k in ix.entries if k not in ix.briefs]
    found += [f"brief for unknown entry: {k}" for k in ix.briefs if k not in ix.entries]
    found += [f"brief over {MAX_BRIEF_WORDS} words: {k}" for k, b in ix.briefs.items()
              if len(b.split()) > MAX_BRIEF_WORDS]
    found += [f"glossary points to unknown entry: {k}" for g in ix.glossary
              for k in g["entries"] if k not in ix.entries]
    return found


def project_language():
    """Language of the project in the current folder; a light look that needs no YAML library."""
    try:
        text = Path("docs/hermes/customization.yml").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return "en"
    match = re.search(r"""^\s+language:\s*["']?(de|fr|it|en)\b""", text, re.M)
    return match[1] if match else "en"


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--lang", choices=("de", "fr", "it", "en"), default=project_language())
    common.add_argument("--json", action="store_true")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("show", "search", "phase"):
        p = sub.add_parser(cmd, parents=[common])
        p.add_argument("query", nargs="+")
        if cmd == "phase":
            p.add_argument("--modules", help="comma-separated module ids")
            p.add_argument("--minimum", action="store_true", help="only minimum required documents")
    sub.add_parser("check")
    args = ap.parse_args()
    ix = Index()

    if args.cmd == "check":
        found = check(ix)
        print("\n".join(found) or f"ok: {len(ix.entries)} entries, {len(ix.relations)} relations")
        return 1 if found else 0

    query = " ".join(args.query)
    keys = ix.search(query) if args.cmd == "search" else ix.find(query)
    if args.cmd == "phase":
        keys = [k for k in keys if k.startswith("phase/")]
    if args.cmd == "search":
        for note in ix.notes(query):
            print(note)
    if not keys and not (args.cmd == "search" and ix.notes(query)):
        print(f"nothing found for '{query}'", file=sys.stderr)
        return 1

    if args.cmd == "phase":
        rel = ix.related(keys[0])
        if args.modules:
            wanted = set(args.modules.split(","))
            unknown = [m for m in wanted if f"module/{m}" not in ix.entries]
            if unknown:
                print(f"unknown modules: {', '.join(sorted(unknown))}", file=sys.stderr)
                return 1
            rel = [r for r in rel if r["module"] in wanted]
        if args.minimum:
            rel = [r for r in rel if ix.entries[f"outcome/{r['outcome']}"].get("minimum_required")]
        if args.json:
            print(json.dumps(rel, ensure_ascii=False, indent=1))
        else:
            print(f"# {ix.name(keys[0], args.lang)}\n{ix.briefs[keys[0]]}")
            print("\n".join(relation_lines(ix, rel, args.lang, keys[0])))
    elif args.json:
        print(json.dumps([{"id": k, "brief": ix.briefs[k], **ix.entries[k],
                           **({"relations": ix.related(k)} if args.cmd == "show" else {})}
                          for k in keys], ensure_ascii=False, indent=1))
    elif args.cmd == "search":
        for k in keys:
            print(f"{k} | {ix.name(k, args.lang)} | {ix.briefs[k]}")
    else:
        for k in keys:
            show(ix, k, args.lang)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to a legacy code page
    try:
        code = main()
        sys.stdout.flush()
    except BrokenPipeError:  # output cut short, for example by 'head'
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        code = 0
    sys.exit(code)
