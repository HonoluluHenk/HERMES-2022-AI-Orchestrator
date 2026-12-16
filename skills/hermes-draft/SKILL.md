---
name: hermes-draft
description: Drafts and revises HERMES 2022 project documents in Markdown under docs/hermes, and exports them to Word, such as a project initiation order (Projektinitialisierungsauftrag), study (Studie), execution order or release checklist. Use when someone wants a HERMES document written, filled in, updated or delivered as a Word file.
---

# Draft a HERMES document

Scripts are in `scripts/`, two folders above this file; `<root>` below is that parent folder. Run them from the user's project folder.

1. **Assemble.** Run `uv run <root>/scripts/instructions.py draft <document>`, with the official name or id of the document (`uv run <root>/scripts/lookup.py search <term>` finds it). Its output governs this draft: outline, working rules, project context, rules and custom prompts. If it reports no project (`<project>` is missing), use the hermes-run skill to set one up first.
2. **Collect facts.** Read the existing documents it lists and the material the user points to. Go through the outline section by section and note the source of each fact. Where sources disagree, keep both values for the question in step 3.
3. **Ask once.** Put the missing facts that only the user can know into one short, numbered list, the ones that would change the document most first. If they cannot answer or want a draft now, continue with open points.
4. **Write** the file named in `<project>`, in the document language. Every outline section is present and holds facts, an open point, or a statement that it does not apply. Without an outline, use the contents listed on the source page. Start the file with:
   ```
   ---
   version: "0.1"
   date: YYYY-MM-DD
   author: <the project manager, unless told otherwise>
   classification: "<from the user, or an open point; keep the quotes>"
   figures:
     initiation:            # phase the figures belong to, or: project
       cost_chf: 28000
       end: 2027-04-30
   ---
   ```
   `figures` repeats the amounts and dates people commit to, so that scripts can compare documents. Allowed keys: `cost_chf`, `cost_ceiling_chf`, `effort_days`, `start`, `last_delivery`, `end`. State a figure only if the text states it too; leave out what is open. Raise the version when you revise.
5. **Reconcile.** Recalculate every total, and compare dates, amounts and names across sections and with the existing documents. Done when each figure that appears twice is the same, and `figures` matches the text.
6. **Register.** Run `uv run <root>/scripts/state.py document <id> --status in-progress` and read its findings. Open points are expected; empty sections are yours to fix. A person moves the document to `in-review` or `approved`.
7. **Report** briefly: the file, the open points with who can close them, and your marked recommendations.

# Export to Word

Run `uv run <root>/scripts/export.py <document>`. It fills the official template and takes cover page and document log from the front matter, `state.yml` and `customization.yml`. The Markdown file stays the master, so correct findings there and export again.

- **Template not found:** pass on the link and the folder from the message. The user downloads it, because hermes.admin.ch does not allow automated downloads.
- **Edited in Word** (exit code 1): the file holds someone's changes. Ask whether to bring them into the Markdown file first; `--force` is the user's choice, `--out` writes another file.
- **Chapters of the template missing:** draft them, or state in the document why they do not apply.

Report the file, the number of open points and the cover lines left out. `number`, `administrative_unit`, `business_area` and `internal_order` under `project` in `customization.yml` fill those lines. Mention that Word asks on opening whether to update fields: "Yes" adds the page numbers to the table of contents.
