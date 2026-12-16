#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema>=4.10", "pyyaml>=6"]
# ///
"""Track a HERMES project: show what is done, what is next and what blocks.

    uv run scripts/state.py init
    uv run scripts/state.py status [--json] [--strict]
    uv run scripts/state.py role project-sponsor "Anna Muster"
    uv run scripts/state.py document study --status in-review
    uv run scripts/state.py document study --status approved --by "Anna Muster"
    uv run scripts/state.py decide decide-on-next-steps --by "Beat Beispiel" --evidence minutes.md

If the initiation phase was already done elsewhere: run 'init', set approach and scenario in
customization.yml, add roles and existing documents (Word and PDF too), then
    uv run scripts/state.py adopt --released-by "Anna Muster" --released-on 2026-11-02 \\
        --evidence execution-order.pdf --by "Beat Beispiel" [--gaps-reason "..."]

Works on docs/hermes/state.yml; use --dir for another folder. Every command that writes
accepts --dry-run: it reports the same findings, changes nothing and exits with 0.
'status' and 'decide' accept --strict: checks that customization.yml sets to 'warn' block.

'decide' refuses to record an approval while something blocks it, unless a person
overrides that with --override-by and --override-reason.
Exit codes: 0 done, 1 blocked, 2 invalid input or files.
"""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import figures  # noqa: E402
import validate  # noqa: E402

SPONSOR, MANAGER, USER = "project-sponsor", "project-management", "user-representative"
MINIMUM_ROLES = (SPONSOR, MANAGER, USER)
MANDATORY_MODULES = {"project-steering", "project-management", "project-foundations",
                     "deployment-organization"}
INITIATION, NEXT_STEPS, EXECUTION = (
    "decide-on-project-initiation-release", "decide-on-next-steps", "decide-on-execution-release")
PHASE_RELEASE, CLOSURE_RELEASE, CLOSURE, STOP = (
    "decide-on-phase-release", "decide-on-closure-phase-release",
    "decide-on-project-closure", "decide-on-project-discontinuation")
# The whole life cycle: phase -> (decision that ends it, next phase).
PHASES = {None: (INITIATION, "initiation"),
          "initiation": (EXECUTION, {"traditional": "concept", "agile": "execution"}),
          "concept": (PHASE_RELEASE, "implementation"),
          "implementation": (PHASE_RELEASE, "deployment"),
          "deployment": (CLOSURE_RELEASE, "closure"),
          "execution": (CLOSURE_RELEASE, "closure"),
          "closure": (CLOSURE, "closed"),
          "closed": (None, None)}
# Usual order of the decisions within a phase, following the phase pages of HERMES online.
ORDER = (INITIATION, NEXT_STEPS, EXECUTION,
         "decide-on-product-concept", "decide-on-solution-architecture", "decide-on-isdp-concept",
         "decide-on-call-for-tenders", "decide-on-contract-award",
         "decide-on-preliminary-acceptance", "decide-on-acceptance-of-migration",
         "decide-on-launch-of-operation", "decide-on-acceptance",
         "decide-on-release", PHASE_RELEASE, CLOSURE_RELEASE, CLOSURE, STOP)
OPTIONAL = {STOP, "decide-on-release"}  # never required to finish a phase
LISTS = {"list-of-steering-project-decisions", "list-of-management-project-decisions"}  # = state.yml
# (module, outcome) needed only if the event happens, so their absence is a warning, not a block.
EVENT_DRIVEN = {("project-management", o) for o in
                ("change-request", "change-status-list", "quote-request", "offer", "evaluation-report")}

OPEN = re.compile(r"\[(?:OPEN|OFFEN|À CLARIFIER|DA CHIARIRE)\b[^\]]*\]")
AI_MARK = re.compile(r"\((?:recommended by AI|decided by AI|von KI empfohlen|von KI entschieden|"
                     r"recommandé par l'IA|décidé par l'IA|raccomandato dall'IA|deciso dall'IA)\)", re.I)


class Invalid(Exception):
    """Input or files that cannot be processed. Cannot be overridden."""


def is_markdown(path):
    return path.suffix.lower() == ".md"


def digest(path):
    """Hash of the content. Markdown line endings are normalized, so hashes match on all systems."""
    data = path.read_text(encoding="utf-8").encode("utf-8") if is_markdown(path) else path.read_bytes()
    return hashlib.sha256(data).hexdigest()


def empty_sections(text):
    """Headings followed by no text and no subsection."""
    text = re.sub(r"(?s)<!--.*?-->", "", text)
    found, last, filled, fenced = [], None, True, False
    for line in text.splitlines() + ["# end"]:
        if line.lstrip().startswith("```"):
            fenced = not fenced
        heading = None if fenced else re.match(r"(#{1,6})\s+(.+)", line)
        if heading:
            if last and not filled and len(heading[1]) <= len(last[1]):
                found.append(last[2].strip())
            last, filled = heading, False
        elif line.strip():
            filled = True
    return found


class Project:
    def __init__(self, folder, strict=False):
        self.folder, self.strict = folder, strict
        self.file = folder / "state.yml"
        raw = json.loads((validate.ROOT / "method" / "index.json").read_text(encoding="utf-8"))
        self.entries, self.relations = raw["entries"], raw["relations"]
        if not self.file.exists():
            raise Invalid(f"{self.file} not found; run 'init' first")
        self.state, found = validate.read(self.file, "state")
        self.config = {}
        custom = folder / "customization.yml"
        if not found and custom.exists():
            found = [f"customization.yml: {p}" for p in validate.validate(custom)]
            self.config = {} if found else validate.read(custom, "customization")[0]
        if found:
            raise Invalid("\n".join(found))
        self.lang = (self.config.get("project") or {}).get("language") or "en"
        self.method = self.config.get("method") or {}
        self.custom = self.config.get("outcomes") or {}
        self.baseline = self.state.get("baseline") or {}
        for kind, ids in (("role", self.state["roles"]), ("outcome", self.state["documents"]),
                          ("outcome", self.baseline.get("gaps", {}).get("documents", [])),
                          ("task", [d["task"] for d in self.state["decisions"]])):
            for item in ids:
                self.require(kind, item)

    # --- method facts -----------------------------------------------------------------

    def require(self, kind, item):
        if f"{kind}/{item}" not in self.entries and not (kind == "outcome" and item in self.custom):
            raise Invalid(f"unknown {kind} '{item}'; find the id with: lookup.py search {item}")

    def name(self, kind, item):
        if kind == "outcome" and item in self.custom:
            names = self.custom[item]["names"]
            return names.get(self.lang) or next(iter(names.values()))
        return self.entries[f"{kind}/{item}"]["names"][self.lang]

    def modules(self):
        scenario = self.method.get("scenario")
        chosen = self.entries[f"scenario/{scenario}"]["modules"] if scenario else []
        return MANDATORY_MODULES | set(chosen) | set(self.method.get("add_modules") or [])

    def minimum(self, relation):
        return bool(self.entries[f"outcome/{relation['outcome']}"].get("minimum_required"))

    def responsible(self, task):
        return next(r["responsible"][0] for r in self.relations if r["task"] == task)

    # --- derived state ----------------------------------------------------------------

    def approved(self, task):
        return [d for d in self.state["decisions"] if d["task"] == task and d["result"] == "approved"]

    def chosen(self):
        """Where approach and scenario were decided: on next steps, or before the takeover."""
        taken = self.approved(NEXT_STEPS)
        return taken[-1] if taken else self.baseline

    def phase(self):
        """Current phase id, None before the project exists, or 'closed'."""
        phase = self.baseline.get("phase")
        for decision in self.state["decisions"]:
            if decision["result"] != "approved":
                continue
            if decision["task"] == STOP:
                return "closed"
            ending, following = PHASES[phase]
            if decision["task"] == ending:
                if isinstance(following, dict) and "approach" not in self.chosen():
                    raise Invalid("state.yml: execution was released without a decided approach")
                phase = following[self.chosen()["approach"]] if isinstance(following, dict) else following
        return phase

    def ending(self, phase):
        return PHASES[phase][0]

    def open_decisions(self):
        """Decision tasks still to take in this phase; the one that ends the phase comes last."""
        phase, last = self.phase(), self.ending(self.phase())
        if phase is None or phase == "closed":
            return [last] if last else []
        tasks = {r["task"] for r in self.relations
                 if phase in r["phases"] and r["module"] in self.modules()
                 and self.entries[f"task/{r['task']}"].get("decision")}
        tasks = {t for t in tasks if t not in OPTIONAL and t != last and not self.approved(t)}
        return sorted(tasks, key=ORDER.index) + [last]

    # --- findings ---------------------------------------------------------------------

    def blocks(self, check, *items):
        """Whether a configurable check blocks for these documents. One exception is enough to warn."""
        rules = (self.config.get("checks") or {}).get(check) or {}
        return self.strict or all(rules.get(i, rules.get("all", "block")) == "block" for i in items)

    def text(self, item):
        """Text of a registered Markdown document, or None."""
        path = self.folder / self.state["documents"].get(item, {}).get("file", "")
        return path.read_text(encoding="utf-8") if path.is_file() and is_markdown(path) else None

    def figure_findings(self, item, text):
        label = f"{self.name('outcome', item)} ({item})"
        values, problems = figures.read(text)
        block, warn = [f"{p}: {label}" for p in problems], []
        (block if self.blocks("conflicting_figures", item) else warn).extend(
            f"conflicting figures: {label}: {c}" for c in figures.contradictions(values))
        for other in self.state["documents"]:
            if other == item or (text_b := self.text(other)) is None:
                continue
            a, b = sorted((item, other))
            target = block if self.blocks("conflicting_figures", item, other) else warn
            for key, mine, theirs in figures.differences(values, figures.read(text_b)[0]):
                in_a, in_b = (mine, theirs) if item == a else (theirs, mine)
                target.append(f"conflicting figures: {key} is {in_a} in {a}, but {in_b} in {b}")
        if missing := figures.not_in_body(text, values):
            warn.append(f"key figures not found in the text: {label}: {', '.join(missing)}")
        if item in figures.EXPECTED and not values:
            warn.append(f"no key figures, so costs and dates are not compared: {label}")
        return block, warn

    def role_findings(self):
        roles = self.state["roles"]
        found = [f"role not filled: {self.name('role', r)} ({r})" for r in MINIMUM_ROLES if r not in roles]
        both = set(roles.get(SPONSOR, [])) & set(roles.get(MANAGER, []))
        found += [f"{n} cannot be both project sponsor and project manager" for n in sorted(both)]
        if len(roles.get(SPONSOR, [])) > 1:
            found.append("the project sponsor must be a single person")
        return found

    def document_findings(self, item, must_be_approved):
        """Return (blocking findings, warnings) for one required document."""
        label = f"{self.name('outcome', item)} ({item})"
        doc = self.state["documents"].get(item)
        if not doc:
            return [f"missing: {label}"], []
        path = self.folder / doc["file"]
        if not path.is_file():
            return [f"file not found: {label}: {doc['file']}"], []
        text, block, warn = "", [], []
        if is_markdown(path):
            text = path.read_text(encoding="utf-8")
        else:
            warn.append(f"content not checked, not a Markdown file: {label}")
        if not (text.strip() if is_markdown(path) else path.stat().st_size):
            block.append(f"empty: {label}")
        if doc["status"] == "in-progress":
            block.append(f"still in progress: {label}")
        elif doc["status"] == "in-review" and must_be_approved:
            block.append(f"not approved yet: {label}")
        elif doc["status"] == "approved" and digest(path) != doc["approved_hash"]:
            (block if self.blocks("changed_after_approval", item) else warn).append(
                f"changed after approval: {label}")
        if marks := OPEN.findall(text):
            block.append(f"{len(marks)} open point(s): {label}: {' '.join(marks)}")
        if sections := empty_sections(text):
            block.append(f"empty section(s): {label}: {', '.join(sections)}")
        if marks := AI_MARK.findall(text):
            warn.append(f"{len(marks)} unconfirmed AI marker(s): {label}")
        if is_markdown(path):
            more_block, more_warn = self.figure_findings(item, text)
            block, warn = block + more_block, warn + more_warn
        return block, warn

    def needed(self, task):
        """Documents for a decision as {outcome id: must be approved}, and event-driven ones."""
        docs, events, phase = {}, set(), self.phase()
        if task == self.ending(phase) and phase is not None:
            for r in self.relations:
                if (phase in r["phases"] and r["module"] in self.modules() and self.minimum(r)
                        and not self.entries[f"task/{r['task']}"].get("decision")):
                    if (r["module"], r["outcome"]) in EVENT_DRIVEN:
                        events.add(r["outcome"])
                    else:
                        docs[r["outcome"]] = True
        for item, outcome in self.custom.items():
            if task in (outcome.get("blocks") or []):
                docs[item] = True
        # The decision itself approves its own documents, so "in review" is enough for them.
        for r in self.relations:
            if r["task"] == task and self.minimum(r):
                docs[r["outcome"]] = False
        return ({k: v for k, v in docs.items() if k not in LISTS},
                {e for e in events if e not in docs and e not in self.state["documents"]})

    def findings(self, task):
        block, warn = self.role_findings(), []
        phase = self.phase()
        if task == self.ending(phase):
            block += [f"decision not taken: {self.name('task', t)} ({t})"
                      for t in self.open_decisions() if t != task]
        if task == NEXT_STEPS:
            if not self.method.get("approach"):
                block.append("approach not set: method.approach in customization.yml")
            if not self.method.get("scenario") and not self.method.get("add_modules"):
                block.append("scenario not set: method.scenario in customization.yml"
                             " (or add_modules for a custom scenario)")
        chosen = self.chosen()
        for field in ("approach", "scenario") if chosen else ():
            if chosen.get(field) != self.method.get(field):
                block.append(f"{field} in customization.yml ({self.method.get(field)}) differs from"
                             f" what was decided ({chosen.get(field)})")
        docs, events = self.needed(task)
        for item, must_be_approved in sorted(docs.items()):
            b, w = self.document_findings(item, must_be_approved)
            block, warn = block + b, warn + w
        warn += [f"needed only if it applies: {self.name('outcome', e)} ({e})" for e in sorted(events)]
        # A conflict between two documents is found from both sides; report it once.
        return list(dict.fromkeys(block)), list(dict.fromkeys(warn))

    def initiation_gaps(self):
        """Minimum initiation documents that are not in order, as {outcome id: findings}.

        Checklists are left out: the decisions they supported have already been taken.
        """
        docs = {r["outcome"] for r in self.relations
                if "initiation" in r["phases"] and r["module"] in self.modules() and self.minimum(r)
                and self.entries[f"outcome/{r['outcome']}"]["category"] == "document"} - LISTS
        docs |= {k for k, o in self.custom.items()
                 if {INITIATION, NEXT_STEPS, EXECUTION} & set(o.get("blocks") or [])}
        found = {d: self.document_findings(d, True)[0] for d in sorted(docs)}
        return {d: block for d, block in found.items() if block}

    def open_gaps(self):
        """Gaps accepted at takeover that still exist."""
        accepted = self.baseline.get("gaps", {}).get("documents", [])
        return [text for d in accepted for text in self.document_findings(d, True)[0]]

    def check_decision(self, decision):
        """Errors that no override can lift: they would make the record itself wrong."""
        task, phase = decision["task"], self.phase()
        self.require("task", task)
        entry = self.entries[f"task/{task}"]
        if not entry.get("decision"):
            raise Invalid(f"{task} is not a decision task")
        allowed = {p for r in self.relations if r["task"] == task for p in r["phases"]}
        if task != INITIATION and phase not in allowed or task == INITIATION and phase is not None:
            raise Invalid(f"{task} cannot be taken now; current phase: {phase or 'not started'}")
        if self.relations and not any(r["task"] == task and r["module"] in self.modules() for r in self.relations):
            raise Invalid(f"{task} belongs to a module this project does not use")
        if task == NEXT_STEPS and self.approved(task):
            raise Invalid("the decision on next steps is already approved")
        if task == EXECUTION and decision["result"] == "approved" and not self.chosen():
            raise Invalid("next steps must be decided first: they set the approach, and so the next phase")
        if decision["by"] not in self.state["roles"].get(decision["role"], []):
            raise Invalid(f"{decision['by']} does not hold the responsible role: {decision['role']}")
        check_date(decision["date"])
        earlier = [d["date"] for d in self.state["decisions"]]
        if self.baseline:
            earlier.append(self.baseline["released_on"])
        if earlier and decision["date"] < max(earlier):
            raise Invalid(f"date {decision['date']} is before the latest recorded decision ({max(earlier)})")

    def person(self, name):
        if not any(name in people for people in self.state["roles"].values()):
            raise Invalid(f"{name} holds no role in this project")

    # --- output -----------------------------------------------------------------------

    def report(self):
        phase, decisions = self.phase(), []
        for task in self.open_decisions():
            block, warn = self.findings(task)
            role = self.responsible(task)
            decisions.append({"id": task, "name": self.name("task", task), "responsible": role,
                              "people": self.state["roles"].get(role, []),
                              "state": "blocked" if block else "ready",
                              "blocking": block, "warnings": warn})
        documents = [{"id": k, "name": self.name("outcome", k), **v}
                     for k, v in self.state["documents"].items()]
        for doc in documents:
            waits = [r for r in self.custom.get(doc["id"], {}).get("requires") or []
                     if self.state["documents"].get(r, {}).get("status") != "approved"]
            if waits:
                doc["waits_for"] = waits
        return {"phase": phase or "not started", "approach": self.chosen().get("approach"),
                "scenario": self.method.get("scenario"), "baseline": self.baseline or None,
                "open_gaps": self.open_gaps(), "modules": sorted(self.modules()),
                "roles": self.state["roles"], "documents": documents,
                "decisions_taken": self.state["decisions"], "open_decisions": decisions}

    def save(self):
        found = validate.check_schema(self.state, "state")
        if found:
            raise Invalid("\n".join(found))
        write(self.file, self.state)


def write(path, state):
    text = ("# Written by scripts/state.py. Edit customization.yml instead of this file.\n"
            + yaml.safe_dump(state, allow_unicode=True, sort_keys=False, width=100))
    temp = path.with_suffix(".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


def check_date(value):
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise Invalid(f"not a date (YYYY-MM-DD): {value}") from None
    if parsed > date.today():
        raise Invalid(f"date is in the future: {value}")


def print_findings(block, warn):
    for text in block:
        print(f"  BLOCKS  {text}")
    for text in warn:
        print(f"  warning {text}")


def print_status(report):
    print(f"Phase: {report['phase']} | approach: {report['approach'] or 'not decided'}"
          f" | scenario: {report['scenario'] or 'not set'}")
    if base := report["baseline"]:
        print(f"Taken over after initiation; execution released by {base['released_by']}"
              f" on {base['released_on']} ({base['evidence']})")
    if report["open_gaps"]:
        print(f"\nGaps from initiation, accepted by {base['recorded_by']}: {base['gaps']['reason']}")
        for text in report["open_gaps"]:
            print(f"  gap     {text}")
    print("\nRoles")
    for role, people in report["roles"].items():
        print(f"  {role}: {', '.join(people)}")
    if not report["roles"]:
        print("  none")
    print("\nDocuments")
    for doc in report["documents"]:
        waits = f" | waits for: {', '.join(doc['waits_for'])}" if "waits_for" in doc else ""
        print(f"  {doc['name']} ({doc['id']}): {doc['status']} | {doc['file']}{waits}")
    if not report["documents"]:
        print("  none")
    print("\nDecisions taken")
    for d in report["decisions_taken"]:
        print(f"  {d['date']} {d['task']}: {d['result']} by {d['by']}"
              + (" (with override)" if "override" in d else ""))
    if not report["decisions_taken"]:
        print("  none")
    print("\nNext decisions")
    for d in report["open_decisions"]:
        who = ", ".join(d["people"]) or "nobody yet"
        print(f"- {d['name']} ({d['id']}): {d['state']} | decides: {d['responsible']} ({who})")
        print_findings(d["blocking"], d["warnings"])
    if not report["open_decisions"]:
        print("  none, the project is closed")


# --- commands -------------------------------------------------------------------------

def cmd_init(args):
    path = args.dir / "state.yml"
    if path.exists():
        raise Invalid(f"{path} already exists")
    if args.dry_run:
        print(f"dry run: would create {path}")
        return 0
    args.dir.mkdir(parents=True, exist_ok=True)
    write(path, {"format_version": 1, "roles": {}, "documents": {}, "decisions": []})
    print(f"created {path}")
    return 0


def cmd_status(args):
    report = Project(args.dir, args.strict).report()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print_status(report)
    return 0


def finish(project, args, message):
    if args.dry_run:
        print(f"dry run, nothing changed: {message}")
    else:
        project.save()
        print(message)
    return 0


def cmd_role(args):
    project = Project(args.dir)
    project.require("role", args.role)
    roles, name = project.state["roles"], args.name.strip()
    if not name:
        raise Invalid("name is empty")
    people = roles.setdefault(args.role, [])
    if args.remove:
        if name not in people:
            raise Invalid(f"{name} does not hold {args.role}")
        people.remove(name)
        if not people:
            del roles[args.role]
    elif name not in people:
        people.append(name)
    code = finish(project, args, f"{args.role}: {', '.join(people) or 'nobody'}")
    # Roles still to be filled are shown by 'status'; here only what is wrong with this entry.
    print_findings([f for f in project.role_findings() if not f.startswith("role not filled")], [])
    return code


def cmd_document(args):
    project = Project(args.dir)
    project.require("outcome", args.id)
    entry = project.entries.get(f"outcome/{args.id}")
    if args.id in LISTS or entry and entry["category"] not in ("document", "checklist"):
        raise Invalid(f"{args.id} is not a document to write"
                      + ("; it is kept in state.yml" if args.id in LISTS else ""))
    old = project.state["documents"].get(args.id, {})
    new = {"file": args.file or old.get("file") or f"{args.id}.md",
           "status": args.status or old.get("status") or "in-progress"}
    path = project.folder / new["file"]
    if not path.is_file():
        raise Invalid(f"file not found: {path}")
    if args.status == "approved":
        if not args.by:
            raise Invalid("--status approved needs --by: only a person can approve")
        project.person(args.by)
        check_date(args.date)
        new.update(approved_by=args.by, approved_on=args.date, approved_hash=digest(path))
    elif new["status"] == "approved":
        if new["file"] != old["file"]:
            raise Invalid("the file of an approved document cannot be changed; set a new --status")
        new = old
    project.state["documents"][args.id] = new
    print_findings(*project.document_findings(args.id, False))
    return finish(project, args, f"{args.id}: {new['status']} ({new['file']})")


def cmd_adopt(args):
    project = Project(args.dir)
    if project.baseline or project.state["decisions"]:
        raise Invalid("takeover is only possible before any decision is recorded")
    approach, scenario = project.method.get("approach"), project.method.get("scenario")
    if not approach or not (scenario or project.method.get("add_modules")):
        raise Invalid("set method.approach and method.scenario in customization.yml first"
                      " (add_modules instead of scenario for a custom one)")
    project.person(args.by)
    check_date(args.released_on)
    baseline = {"phase": PHASES["initiation"][1][approach], "approach": approach,
                **({"scenario": scenario} if scenario else {}),
                "released_by": args.released_by, "released_on": args.released_on,
                "evidence": args.evidence, "recorded_by": args.by,
                "recorded_on": date.today().isoformat()}
    gaps = project.initiation_gaps()
    print_findings([], project.role_findings())
    for text in (t for block in gaps.values() for t in block):
        print(f"  gap     {text}")
    if gaps and not args.gaps_reason:
        print(f"{'dry run, nothing changed: would need' if args.dry_run else 'nothing recorded: needs'}"
              f" --gaps-reason for {len(gaps)} document(s)")
        return 0 if args.dry_run else 1
    if gaps:
        baseline["gaps"] = {"documents": list(gaps), "reason": args.gaps_reason}
    project.state["baseline"] = baseline
    return finish(project, args, f"taken over; current phase: {baseline['phase']}")


def cmd_decide(args):
    project = Project(args.dir, args.strict)
    project.require("task", args.task)
    decision = {"task": args.task, "result": args.result, "by": args.by,
                "role": project.responsible(args.task), "date": args.date, "evidence": args.evidence}
    project.check_decision(decision)
    if bool(args.override_by) != bool(args.override_reason):
        raise Invalid("an override needs both --override-by and --override-reason")
    if args.override_by:
        project.person(args.override_by)
    if args.result == "rejected":
        return finish(project, args, record(project, decision))
    block, warn = project.findings(args.task)
    print_findings(block, warn)
    if args.task == NEXT_STEPS:
        decision.update({k: project.method[k] for k in ("approach", "scenario") if project.method.get(k)})
    if block and not args.override_by:
        print(f"{'dry run, nothing changed: would be blocked' if args.dry_run else 'blocked, nothing recorded'}"
              f" by {len(block)} finding(s)")
        return 0 if args.dry_run else 1
    if block:
        if args.task == NEXT_STEPS and "approach" not in decision:
            raise Invalid("the approach must be set before deciding on next steps; no override possible")
        decision["override"] = {"by": args.override_by, "reason": args.override_reason, "findings": block}
    return finish(project, args, record(project, decision))


def record(project, decision):
    project.state["decisions"].append(decision)
    return f"{decision['task']}: {decision['result']} by {decision['by']} on {decision['date']}"


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--dir", type=Path, default=Path("docs/hermes"))
    writes = argparse.ArgumentParser(add_help=False, parents=[common])
    writes.add_argument("--dry-run", action="store_true")
    today = date.today().isoformat()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)

    sub.add_parser("init", parents=[writes]).set_defaults(run=cmd_init)
    p = sub.add_parser("status", parents=[common])
    p.add_argument("--json", action="store_true")
    p.add_argument("--strict", action="store_true", help="configured warnings block")
    p.set_defaults(run=cmd_status)
    p = sub.add_parser("role", parents=[writes])
    p.add_argument("role")
    p.add_argument("name")
    p.add_argument("--remove", action="store_true")
    p.set_defaults(run=cmd_role)
    p = sub.add_parser("document", parents=[writes])
    p.add_argument("id")
    p.add_argument("--file", help="relative to the project folder; default <id>.md")
    p.add_argument("--status", choices=("in-progress", "in-review", "approved"))
    p.add_argument("--by", help="person who approved the document")
    p.add_argument("--date", default=today)
    p.set_defaults(run=cmd_document)
    p = sub.add_parser("adopt", parents=[writes], help="take over a project after its initiation")
    p.add_argument("--released-by", required=True, help="who decided the execution release")
    p.add_argument("--released-on", required=True, help="YYYY-MM-DD")
    p.add_argument("--evidence", required=True, help="signed execution order, minutes or similar")
    p.add_argument("--by", required=True, help="person who records the takeover and accepts its gaps")
    p.add_argument("--gaps-reason", help="why initiation documents are missing")
    p.set_defaults(run=cmd_adopt)
    p = sub.add_parser("decide", parents=[writes])
    p.add_argument("task")
    p.add_argument("--result", choices=("approved", "rejected"), default="approved")
    p.add_argument("--by", required=True)
    p.add_argument("--evidence", required=True, help="link to minutes, signed document or similar")
    p.add_argument("--date", default=today)
    p.add_argument("--strict", action="store_true", help="configured warnings block")
    p.add_argument("--override-by")
    p.add_argument("--override-reason")
    p.set_defaults(run=cmd_decide)

    args = ap.parse_args()
    try:
        return args.run(args)
    except Invalid as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
