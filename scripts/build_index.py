#!/usr/bin/env python3
"""Build method/index.json from HERMES online. Standard library only.

    python scripts/build_index.py            # crawl (cached), then print what changed
    python scripts/build_index.py --write    # same, and replace method/index.json
    python scripts/build_index.py --refresh  # re-fetch pages the sitemap reports as changed

Only facts are extracted: names, relationships, flags, links. Page prose stays in
the cache, which is never committed. Briefs are hand-written in method/briefs.json.
"""
import argparse
import json
import re
import sys
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache" / "site"
OUT = ROOT / "method" / "index.json"
BASE = "https://www.hermes.admin.ch"
LANGS = ("de", "fr", "it", "en")
PHASES = ("initiation", "concept", "implementation", "deployment", "execution", "closure")
TYPES = {"phases": "phase", "scenarios": "scenario", "module": "module",
         "tasks": "task", "outcomes": "outcome", "roles": "role"}
PREFIX = "/en/project-management/"
DELAY = 1.0  # seconds between requests


def fetch(path, stale=False):
    file = CACHE / (path.strip("/").replace("/", "__"))
    if file.exists() and not stale:
        return file.read_text(encoding="utf-8")
    req = urllib.request.Request(BASE + path, headers={"User-Agent": "hermes-index-builder/0.1"})
    with urllib.request.urlopen(req, timeout=60) as res:
        text = res.read().decode("utf-8")
    CACHE.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")
    time.sleep(DELAY)
    return text


class Page(HTMLParser):
    """Collects h1, language links, all anchors, and tables as rows of cells."""

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.h1, self.alt, self.links, self.tables = "", {}, {}, []
        self.in_h1 = self.in_main = False
        self.a = self.cell = self.row = None
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        at = dict(attrs)
        if tag == "link" and at.get("rel") == "alternate" and at.get("hreflang") in LANGS:
            self.alt[at["hreflang"]] = at["href"]
        elif tag == "main":
            self.in_main = True
        elif tag == "h1":
            self.in_h1 = True
        elif tag == "a" and self.in_main:
            self.a = [at.get("href", "").replace(BASE, ""), ""]
        elif tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self.row = []
            self.tables[-1].append(self.row)
        elif tag in ("td", "th") and self.row is not None:
            self.cell = {"text": "", "refs": []}
            self.row.append(self.cell)

    def handle_endtag(self, tag):
        if tag == "h1":
            self.in_h1 = False
        elif tag == "main":
            self.in_main = False
        elif tag == "a" and self.a:
            href, text = self.a[0], squash(self.a[1])
            if text:
                self.links.setdefault(href, text)
            if self.cell is not None and href.startswith(PREFIX):
                self.cell["refs"].append(Path(href).stem)
            self.a = None
        elif tag in ("td", "th"):
            self.cell = None
        elif tag == "tr":
            self.row = None

    def handle_data(self, data):
        if self.in_h1:
            self.h1 += data
        if self.a:
            self.a[1] += data
        if self.cell is not None:
            self.cell["text"] += data


def squash(s):
    return re.sub(r"\s+", " ", s).strip()


def crawl(refresh):
    sitemap = fetch("/sitemap.xml", stale=refresh)
    modified = dict(re.findall(r"<loc>" + re.escape(BASE) + r"([^<]+)</loc><lastmod>([^<]+)", sitemap))
    previous = {}
    if OUT.exists():
        for v in json.loads(OUT.read_text(encoding="utf-8"))["entries"].values():
            german = v["links"]["de"].replace(BASE, "")
            previous[v["links"]["en"].replace(BASE, "")] = v["modified"] == modified.get(german)

    def get(path):  # the sitemap dates only the German pages; they stand in for all languages
        return Page(fetch(path, stale=refresh and not previous.get(path)))

    listings = {s: get(f"{PREFIX}{s}.html") for s in TYPES}
    paths = set(modified)
    for page in listings.values():
        paths |= set(page.links)
    pages = {}
    for path in sorted(paths):
        m = re.fullmatch(re.escape(PREFIX) + r"([a-z]+)/([^/]+)\.html", path)
        if m and m[1] in TYPES:
            pages[path] = (m[1], m[2], get(path))
    print(len(pages), "pages", file=sys.stderr)
    return listings, pages, modified


def localized_names(listings, refresh):
    """Map (lang, path) to the official name, read from the per-language overview pages."""
    names = {}
    for page in listings.values():
        for lang in LANGS:
            if lang != "en":
                path = page.alt[lang].replace(BASE, "")
                for href, text in Page(fetch(path, stale=refresh)).links.items():
                    names.setdefault((lang, href), text)
    return names


def checked(cell):
    return squash(cell["text"]).startswith("X")


def build(listings, pages, modified, refresh=False):
    names = localized_names(listings, refresh)
    entries = {}
    for path, (section, stem, page) in pages.items():
        kind = TYPES[section]
        key = f"{kind}/{stem}"
        links = {l: page.alt[l] for l in LANGS}
        title = {"en": squash(page.h1)}
        for lang in LANGS[:3]:
            local = links[lang].replace(BASE, "")
            title[lang] = names.get((lang, local)) or squash(Page(fetch(local)).h1)
        entry = {"type": kind, "names": {l: title[l] for l in LANGS}, "links": links,
                 "modified": modified.get(links["de"].replace(BASE, ""))}
        if kind == "outcome":
            raw = fetch(path)
            found = re.search(r"([\w-]+\.(?:dotx|docx|xltx|xlsx|potx|pptx))", raw)
            entry["template"] = found[1] if found else None
        if kind == "task":
            entry["decision"] = stem.startswith("decide-on-")
        entries[key] = entry

    # Outcome category and minimum-required flag: outcomes overview tables.
    for table in listings["outcomes"].tables:
        header = squash(table[0][0]["text"]).lower().rstrip("s")
        for row in table[1:]:
            for ref in row[0]["refs"]:
                entry = entries[f"outcome/{ref}"]
                entry["category"] = header
                if header == "document":
                    entry["minimum_required"] = checked(row[1])
    # Checklists and milestones are only listed as groups; the group carries the flag.
    for key, entry in entries.items():
        for group in ("checklist", "milestone"):
            if key == f"outcome/{group}s":
                entry["category"] = "group"
            elif key.startswith("outcome/") and key.endswith(f"-{group}"):
                entry["category"] = group
                if group == "checklist":
                    entry["minimum_required"] = entries["outcome/checklists"]["minimum_required"]

    # Modules per phase, modules per scenario.
    for table, section, target in ((listings["module"].tables[0], "module", "phases"),
                                   (listings["scenarios"].tables[0], "scenario", "modules")):
        heads = [c["refs"][0] for c in table[0][1:]]
        for row in table[1:]:
            entries[f"{section}/{row[0]['refs'][0]}"][target] = [
                h for h, c in zip(heads, row[1:]) if checked(c)]

    # Role hierarchy, partner groups, minimum roles.
    level = None
    for row in listings["roles"].tables[0][1:]:
        level = squash(row[0]["text"]).lower() or level
        if row[1]["refs"]:
            entries[f"role/{row[1]['refs'][0]}"].update(
                level=level, minimum_required="*" in row[1]["text"],
                partner_groups=[g for g, c in zip(("user", "creator", "operator"), row[2:]) if checked(c)])

    # Phases per task and outcome: tasks overview table.
    phases, task = {}, None
    for row in listings["tasks"].tables[0][2:]:
        task = row[0]["refs"][0] if row[0]["refs"] else task
        for ref in row[1]["refs"]:
            phases[task, ref] = [p for p, c in zip(PHASES, row[2:]) if checked(c)]

    # Responsibility and participation: the relationship table on each task page.
    relations, used = [], set()
    for section, stem, page in pages.values():
        if section != "tasks":
            continue
        for table in page.tables:
            if len(table[0]) != 5:
                continue
            for module, task, responsible, outcome, involved in table[1:]:
                for ref in outcome["refs"]:
                    used.add((task["refs"][0], ref))
                    relations.append({
                        "module": module["refs"][0], "task": task["refs"][0], "outcome": ref,
                        "phases": phases.get((task["refs"][0], ref), []),
                        "responsible": responsible["refs"], "involved": involved["refs"]})
    edition = {"method": "HERMES project management", "edition": "2022",
               "source": BASE, "latest_change": max(filter(None, modified.values()))}
    return {"meta": edition, "entries": entries, "relations": relations}, phases.keys() - used


def problems(index, unmatched):
    """Integrity checks. Anything returned here means the site layout or method changed."""
    entries, rel = index["entries"], index["relations"]
    found = [f"phases known but no responsibility: {k}" for k in unmatched]
    for r in rel:
        refs = [("module", r["module"]), ("task", r["task"]), ("outcome", r["outcome"])]
        refs += [("role", x) for x in r["responsible"] + r["involved"]]
        found += [f"unknown {k}/{v} in relation" for k, v in refs if f"{k}/{v}" not in entries]
        if not r["phases"] or not r["responsible"]:
            found.append(f"incomplete relation: {r['task']} -> {r['outcome']}")
    for key, e in entries.items():
        kind, stem = key.split("/")
        if kind in ("task", "outcome") and e.get("category") != "group" and not any(r[kind] == stem for r in rel):
            found.append(f"no relation: {key}")
        if kind == "outcome" and "category" not in e:
            found.append(f"no category: {key}")
        if not all(e["names"].values()):
            found.append(f"missing name: {key}")
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()
    index, unmatched = build(*crawl(args.refresh), refresh=args.refresh)
    for p in problems(index, unmatched):
        print("CHECK", p)

    old = json.loads(OUT.read_text(encoding="utf-8"))["entries"] if OUT.exists() else {}
    new = index["entries"]
    for key in sorted(old.keys() | new.keys()):
        if old.get(key) != new.get(key):
            print("removed" if key not in new else "added" if key not in old else "changed", key)
    if args.write:
        OUT.write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("wrote", OUT.relative_to(ROOT))


if __name__ == "__main__":
    main()
