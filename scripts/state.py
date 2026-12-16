#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema>=4.10", "pyyaml>=6"]
# ///
"""Track a HERMES project: show what is done, what is next and what blocks.

    uv run scripts/state.py init
    uv run scripts/state.py status [--json] [--strict] [--details]
    uv run scripts/state.py role project-sponsor "Anna Muster"
    uv run scripts/state.py document study --status in-review
    uv run scripts/state.py document study --status approved --by "Anna Muster" --date 2027-03-31
    uv run scripts/state.py decide decide-on-next-steps --by "Beat Beispiel" \\
        --date 2027-04-09 --evidence minutes.md

If the initiation phase was already done elsewhere: run 'init', set approach and scenario in
customization.yml, add roles and existing documents (Word and PDF too), then 'adopt':
    uv run scripts/state.py document study --file ../../old/study.docx --status existing --by "Beat Beispiel"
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
import messages  # noqa: E402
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
    def __init__(self, folder, strict=False, details=False):
        self.folder, self.strict, self.details = folder, strict, details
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
        self.say = messages.Messages(self.lang)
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

    def label(self, kind, item):
        return f"{self.name(kind, item)} ({item})"

    def text(self, item):
        """Text of a registered Markdown document, or None."""
        path = self.folder / self.state["documents"].get(item, {}).get("file", "")
        return path.read_text(encoding="utf-8") if path.is_file() and is_markdown(path) else None

    def figure_findings(self, item, text):
        label = self.label("outcome", item)
        values, problems = figures.read(text)
        block, warn = [self.say("bad_figure", problem=p, label=label) for p in problems], []
        (block if self.blocks("conflicting_figures", item) else warn).extend(
            self.say("conflict_within", label=label, **c) for c in figures.contradictions(values))
        for other in self.state["documents"]:
            if other == item or (text_b := self.text(other)) is None:
                continue
            a, b = sorted((item, other))
            target = block if self.blocks("conflicting_figures", item, other) else warn
            for key, mine, theirs in figures.differences(values, figures.read(text_b)[0]):
                in_a, in_b = (mine, theirs) if item == a else (theirs, mine)
                target.append(self.say("conflict_between", key=key, a=in_a, one=a, b=in_b, other=b))
        if missing := figures.not_in_body(text, values):
            warn.append(self.say("not_in_text", label=label, names=", ".join(missing)))
        if item in figures.EXPECTED and not values:
            warn.append(self.say("no_figures", label=label))
        return block, warn

    def open_roles(self):
        return [self.say("role_open", label=self.label("role", r))
                for r in MINIMUM_ROLES if r not in self.state["roles"]]

    def role_conflicts(self):
        roles = self.state["roles"]
        both = set(roles.get(SPONSOR, [])) & set(roles.get(MANAGER, []))
        found = [self.say("both_roles", name=n) for n in sorted(both)]
        if len(roles.get(SPONSOR, [])) > 1:
            found.append(self.say("one_sponsor"))
        return found

    def role_findings(self):
        return self.open_roles() + self.role_conflicts()

    def document_findings(self, item, must_be_approved):
        """Return (blocking findings, warnings) for one required document."""
        label = self.label("outcome", item)
        doc = self.state["documents"].get(item)
        if not doc:
            return [self.say("missing", label=label)], []
        path = self.folder / doc["file"]
        if not path.is_file():
            return [self.say("no_file", label=label, file=doc["file"])], []
        text, block, warn = "", [], []
        if is_markdown(path):
            text = path.read_text(encoding="utf-8")
        else:
            warn.append(self.say("not_checked", label=label))
        if not (text.strip() if is_markdown(path) else path.stat().st_size):
            block.append(self.say("empty", label=label))
        if doc["status"] == "in-progress":
            block.append(self.say("in_progress", label=label))
        elif doc["status"] == "in-review" and must_be_approved:
            block.append(self.say("not_approved", label=label))
        elif doc["status"] == "approved" and digest(path) != doc["approved_hash"]:
            (block if self.blocks("changed_after_approval", item) else warn).append(
                self.say("changed", label=label))
        elif doc["status"] == "existing" and digest(path) != doc["confirmed_hash"]:
            (block if self.blocks("changed_after_approval", item) else warn).append(
                self.say("changed_existing", label=label))
        if marks := list(dict.fromkeys(OPEN.findall(text))):
            detail = f": {' '.join(marks)}" if self.details or len(marks) <= 3 else f"; {self.say('more')}"
            block.append(self.say("open_points", count=len(marks), label=label, detail=detail))
        if sections := empty_sections(text):
            block.append(self.say("empty_sections", label=label, sections=", ".join(sections)))
        if marks := AI_MARK.findall(text):
            warn.append(self.say("ai_marks", count=len(marks), label=label))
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
            block += [self.say("undecided", label=self.label("task", t))
                      for t in self.open_decisions() if t != task]
        if task == NEXT_STEPS:
            if not self.method.get("approach"):
                block.append(self.say("no_approach"))
            if not self.method.get("scenario") and not self.method.get("add_modules"):
                block.append(self.say("no_scenario"))
        chosen = self.chosen()
        for field in ("approach", "scenario") if chosen else ():
            if chosen.get(field) != self.method.get(field):
                block.append(self.say("differs", field=f"method.{field}", now=self.method.get(field),
                                      decided=chosen.get(field)))
        docs, events = self.needed(task)
        for item, must_be_approved in sorted(docs.items()):
            b, w = self.document_findings(item, must_be_approved)
            # Confirming a document as existing replaces its approval only in a project taken over.
            if self.state["documents"].get(item, {}).get("status") == "existing" and not self.baseline:
                b.append(self.say("existing_only", label=self.label("outcome", item)))
            block, warn = block + b, warn + w
        warn += [self.say("if_applies", label=self.label("outcome", e)) for e in sorted(events)]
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
                     if self.state["documents"].get(r, {}).get("status") not in ("approved", "existing")]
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


def print_findings(say, block, warn):
    for text in block:
        print(f"  {say('BLOCKS')} {text}")
    for text in warn:
        print(f"  {say('warning')} {text}")


def print_status(report, say):
    phase, approach = report["phase"], report["approach"]
    print(f"{say('phase')}: {say(phase) if phase in ('not started', 'closed') else phase}"
          f" | {say('approach')}: {say(approach or 'not decided')}"
          f" | {say('scenario')}: {report['scenario'] or say('not set')}")
    if base := report["baseline"]:
        print(say("taken_over", by=base["released_by"], on=base["released_on"], evidence=base["evidence"]))
    if report["open_gaps"]:
        print("\n" + say("gaps", by=base["recorded_by"], reason=base["gaps"]["reason"]))
        for text in report["open_gaps"]:
            print(f"  {say('gap')} {text}")
    print(f"\n{say('Roles')}")
    for role, people in report["roles"].items():
        print(f"  {role}: {', '.join(people)}")
    if not report["roles"]:
        print(f"  {say('none')}")
    print(f"\n{say('Documents')}")
    for doc in report["documents"]:
        waits = f" | {say('waits')}: {', '.join(doc['waits_for'])}" if "waits_for" in doc else ""
        print(f"  {doc['name']} ({doc['id']}): {say(doc['status'])} | {doc['file']}{waits}")
    if not report["documents"]:
        print(f"  {say('none')}")
    print(f"\n{say('Decisions taken')}")
    for d in report["decisions_taken"]:
        print(f"  {d['date']} {d['task']}: {say(d['result'])}, {d['by']}"
              + (f" ({say('override')})" if "override" in d else ""))
    if not report["decisions_taken"]:
        print(f"  {say('none')}")
    print(f"\n{say('Next decisions')}")
    for d in report["open_decisions"]:
        who = ", ".join(d["people"]) or say("nobody")
        print(f"- {d['name']} ({d['id']}): {say(d['state'])} | {say('decides')}: {d['responsible']} ({who})")
        print_findings(say, d["blocking"], d["warnings"])
    if not report["open_decisions"]:
        print(f"  {say('project_closed')}")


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
    project = Project(args.dir, args.strict, args.details)
    report = project.report()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print_status(report, project.say)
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
    print_findings(project.say, project.role_conflicts(), [])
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
    if not path.is_file() and args.file and Path(args.file).is_file():  # given from the current folder
        path = Path(args.file)
        new["file"] = Path(os.path.relpath(path, project.folder)).as_posix()
    if not path.is_file():
        raise Invalid(f"file not found: {path}")
    if args.status == "approved":
        missing = [f for f, v in (("--by", args.by), ("--date", args.date)) if not v]
        if missing:
            raise Invalid(f"--status approved needs {' and '.join(missing)}: a person approves, on a known date."
                          " If only its validity is known, use --status existing when taking over a project")
        project.person(args.by)
        check_date(args.date)
        new.update(approved_by=args.by, approved_on=args.date, approved_hash=digest(path))
    elif args.status == "existing":
        if project.state["decisions"]:
            raise Invalid("--status existing is for documents from before the takeover;"
                          " decisions are already recorded here")
        if not args.by:
            raise Invalid("--status existing needs --by: a person confirms that this is the valid version")
        if args.date:
            raise Invalid("--status existing takes no --date: it records today as the day of confirmation")
        project.person(args.by)
        new.update(confirmed_by=args.by, confirmed_on=date.today().isoformat(), confirmed_hash=digest(path))
    elif new["status"] in ("approved", "existing"):
        if new["file"] != old["file"]:
            raise Invalid("the file of an approved or confirmed document cannot be changed; set a new --status")
        new = old
    project.state["documents"][args.id] = new
    print_findings(project.say, *project.document_findings(args.id, False))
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
    print_findings(project.say, [], project.role_findings())
    for text in (t for block in gaps.values() for t in block):
        print(f"  {project.say('gap')} {text}")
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
    missing = [f for f, v in (("--date", args.date), ("--evidence", args.evidence)) if not v]
    if missing and not args.dry_run:
        raise Invalid(f"a decision needs {' and '.join(missing)}")
    if missing:
        print(f"still needed to record it: {', '.join(missing)}")
        args.date = args.date or date.today().isoformat()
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
    print_findings(project.say, block, warn)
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
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)

    sub.add_parser("init", parents=[writes]).set_defaults(run=cmd_init)
    p = sub.add_parser("status", parents=[common])
    p.add_argument("--json", action="store_true")
    p.add_argument("--strict", action="store_true", help="configured warnings block")
    p.add_argument("--details", action="store_true", help="list every open point")
    p.set_defaults(run=cmd_status)
    p = sub.add_parser("role", parents=[writes])
    p.add_argument("role")
    p.add_argument("name")
    p.add_argument("--remove", action="store_true")
    p.set_defaults(run=cmd_role)
    p = sub.add_parser("document", parents=[writes])
    p.add_argument("id")
    p.add_argument("--file", help="relative to the state file or the current folder; default <id>.md")
    p.add_argument("--status", choices=("in-progress", "in-review", "approved", "existing"),
                   help="existing: was valid before this project was taken over")
    p.add_argument("--by", help="person who approved it, or who confirms it as existing")
    p.add_argument("--date", help="day of the approval, YYYY-MM-DD")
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
    p.add_argument("--evidence", help="link to minutes, signed document or similar")
    p.add_argument("--date", help="day of the decision, YYYY-MM-DD")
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
