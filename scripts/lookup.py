#!/usr/bin/env python3
"""Look up HERMES method facts without loading the whole index. Standard library only.

    python scripts/lookup.py show study             # one entry: id, official name or glossary term
    python scripts/lookup.py search Datenschutz     # matches in names, briefs and glossary
    python scripts/lookup.py phase initiation       # tasks, outcomes and roles in a phase
    python scripts/lookup.py phase concept --modules it-system,tests
    python scripts/lookup.py check                  # integrity of index, briefs and glossary

Add --lang de|fr|it|en for names and links (default en), --json for raw data.
"""
import argparse
import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "method"
MAX_BRIEF_WORDS = 25


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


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

    def search(self, query):
        q = query.strip().lower()
        hits = self.find(query)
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


def relation_line(ix, r, lang):
    names = lambda kind, ids: ", ".join(ix.name(f"{kind}/{i}", lang) for i in ids)
    outcome = ix.entries[f"outcome/{r['outcome']}"]
    flag = " [minimum required]" if outcome.get("minimum_required") else ""
    return (f"- {names('task', [r['task']])} -> {names('outcome', [r['outcome']])}{flag}"
            f" | module: {names('module', [r['module']])} | phases: {names('phase', r['phases'])}"
            f" | responsible: {names('role', r['responsible'])} | involved: {names('role', r['involved'])}")


def show(ix, key, lang):
    e = ix.entries[key]
    print(f"# {e['names'][lang]} ({key})\n{ix.briefs[key]}")
    print("names: " + " | ".join(f"{l}: {n}" for l, n in e["names"].items()))
    for field in ("category", "minimum_required", "decision", "level", "partner_groups",
                  "phases", "modules", "template"):
        if e.get(field) not in (None, []):
            value = e[field]
            print(f"{field}: {', '.join(value) if isinstance(value, list) else value}")
    print("source:", e["links"][lang])
    rel = ix.related(key)
    if rel:
        print("relations:")
        print("\n".join(relation_line(ix, r, lang) for r in rel))


def check(ix):
    found = [f"no brief: {k}" for k in ix.entries if k not in ix.briefs]
    found += [f"brief for unknown entry: {k}" for k in ix.briefs if k not in ix.entries]
    found += [f"brief over {MAX_BRIEF_WORDS} words: {k}" for k, b in ix.briefs.items()
              if len(b.split()) > MAX_BRIEF_WORDS]
    found += [f"glossary points to unknown entry: {k}" for g in ix.glossary
              for k in g["entries"] if k not in ix.entries]
    return found


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--lang", choices=("de", "fr", "it", "en"), default="en")
    common.add_argument("--json", action="store_true")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("show", "search", "phase"):
        p = sub.add_parser(cmd, parents=[common])
        p.add_argument("query", nargs="+")
        if cmd == "phase":
            p.add_argument("--modules", help="comma-separated module ids")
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
    if not keys:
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
        if args.json:
            print(json.dumps(rel, ensure_ascii=False, indent=1))
        else:
            print(f"# {ix.name(keys[0], args.lang)}\n{ix.briefs[keys[0]]}")
            print("\n".join(relation_line(ix, r, args.lang) for r in rel))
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
    sys.exit(main())
