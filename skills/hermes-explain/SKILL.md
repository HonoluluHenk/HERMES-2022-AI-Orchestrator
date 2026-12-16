---
name: hermes-explain
description: Explains HERMES 2022, the Swiss project management method, with sources. Use for questions about its phases, modules, roles, outcomes, milestones or terms in German, French, Italian or English, such as who decides something, what a document is for, or what is mandatory.
---

# Explain HERMES

Answer from the method index. Remembered HERMES knowledge is often from older editions (5, 5.1), which had other phases and terms.

Scripts are in `scripts/`, two folders above this file; `<root>` below is that parent folder. They need only Python 3.10+.

1. Look up every HERMES element the question touches:
   - `python <root>/scripts/lookup.py search <term>` finds ids from official names and everyday words
   - `python <root>/scripts/lookup.py show <id> --lang <de|fr|it|en>` gives roles, phases, minimum flags and source link
   - `python <root>/scripts/lookup.py phase <phase> --modules <ids>` lists the work of a phase
2. For tailoring, approach or how elements fit together, read `method/guides/concepts.md`. For who decides, `method/guides/roles.md`. For the flow of a phase, `method/guides/phases/<phase>.md`.
3. If the question needs more detail than that, read the linked source page.
4. Answer in the user's language with the official terms, and link the source page of each element you rely on. Say which parts are HERMES and which are your advice. If neither index nor page settles it, say so.
