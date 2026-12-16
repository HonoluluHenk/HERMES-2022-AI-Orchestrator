"""Key figures of a document: read them from its front matter and compare them.

A Markdown document may start with

    ---
    figures:
      initiation:            # a phase id, or 'project' for the whole project
        cost_chf: 28000
        cost_ceiling_chf: 25000
        effort_days: 56
        last_delivery: 2027-04-30
        end: 2027-04-30
    ---

The same scope and key must have the same value in every document.
"""
import re
from datetime import date

import yaml

import validate

SCOPES = {"project", "initiation", "concept", "implementation", "deployment", "execution", "closure"}
AMOUNTS = {"cost_chf", "cost_ceiling_chf", "effort_days"}
DATES = {"start", "last_delivery", "end"}
# (smaller or earlier, larger or later) within one scope
ORDERED = (("cost_chf", "cost_ceiling_chf"), ("start", "last_delivery"), ("last_delivery", "end"),
           ("start", "end"))
# Documents that commit to amounts and dates, so missing figures are worth a warning.
EXPECTED = {"project-initiation-order", "project-management-plan", "execution-order"}


def split(text):
    """Return (front matter text or None, body)."""
    match = re.match(r"---\n(.*?)\n---\n?", text, re.S)
    return (match[1], text[match.end():]) if match else (None, text)


def read(text):
    """Return ({'scope.key': value}, problems)."""
    front, _ = split(text)
    if front is None:
        return {}, []
    try:
        data = yaml.load(front, validate.Loader)
    except yaml.YAMLError as error:
        return {}, [f"front matter is not valid YAML: {' '.join(str(error).split())}"]
    block = data.get("figures") if isinstance(data, dict) else None
    if block is None:
        return {}, []
    if not isinstance(block, dict):
        return {}, ["figures: must be grouped by phase or 'project'"]
    values, found = {}, []
    for scope, entries in block.items():
        if scope not in SCOPES or not isinstance(entries, dict):
            found.append(f"figures: '{scope}' is not a phase or 'project', or has no figures")
            continue
        for key, value in entries.items():
            name = f"{scope}.{key}"
            if value is None:  # not known yet
                continue
            if key in AMOUNTS:
                valid = isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0
                expected = "a number without separators, such as 28000"
            elif key in DATES:
                valid, expected = is_date(value), "a date, such as 2027-04-30"
            else:
                valid, expected = False, f"one of {', '.join(sorted(AMOUNTS | DATES))}"
            if valid:
                values[name] = value
            else:
                found.append(f"figures: {name} must be {expected}")
    return values, found


def is_date(value):
    try:
        return isinstance(value, str) and bool(date.fromisoformat(value))
    except ValueError:
        return False


def contradictions(values):
    """Conflicts within one document."""
    found = []
    for low, high in ORDERED:
        for scope in sorted(SCOPES):
            a, b = values.get(f"{scope}.{low}"), values.get(f"{scope}.{high}")
            if a is not None and b is not None and a > b:
                relation = "is above" if low in AMOUNTS else "is after"
                found.append(f"{scope}.{low} ({a}) {relation} {scope}.{high} ({b})")
    return found


def differences(one, other):
    """Keys stated in both documents with different values, as (key, value, other value)."""
    return [(k, one[k], other[k]) for k in sorted(one.keys() & other.keys()) if one[k] != other[k]]


def not_in_body(text, values):
    """Figures that the text itself never states, in any usual notation."""
    _, body = split(text)
    plain = re.sub(r"(?<=\d)['’   ](?=\d{3}(?!\d))", "", body)
    missing = []
    for name, value in values.items():
        if isinstance(value, str):
            y, m, d = value.split("-")
            pattern = (rf"{value}|\b0?{int(d)}\.\s?0?{int(m)}\.\s?{y}\b|\b{int(d)}\.?(?:er|º)?\s+[^\W\d]+\s+{y}\b"
                       rf"|\b[^\W\d]+\s+{int(d)},\s+{y}\b")
        else:
            pattern = rf"(?<![\d.]){re.escape(f'{value:g}' if value < 1e5 else str(value))}(?!\d)"
        if not re.search(pattern, plain):
            missing.append(f"{name} ({value})")
    return missing
