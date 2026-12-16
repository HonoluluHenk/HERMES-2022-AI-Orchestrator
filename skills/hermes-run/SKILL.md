---
name: hermes-run
description: Sets up and steers a project with HERMES 2022 under docs/hermes. Use to start a HERMES project or take one over after its initiation phase, tailor it (scenario, approach, modules, customization.yml), assign roles, see what is next, or record a decision, approval or milestone.
---

# Run a HERMES project

`docs/hermes/customization.yml` holds what the project wants and is edited by hand. `docs/hermes/state.yml` holds what happened and is written only by `state.py`.

Scripts are in `scripts/`, two folders above this file; `<root>` below is that parent folder. Run them from the user's project folder. `--help` shows all options; `--dry-run` previews any change.

## What is next
Run `uv run <root>/scripts/state.py status`, then `instructions.py run <phase>` for the phase guide and the project's own prompts. Before the project is released, use `initiation`. Name the next one to three actions with who does them, and offer to draft the first missing document with hermes-draft.

## Start a project
1. Find out which case applies, and ask only if the request leaves it open: the initiation phase lies ahead, or it was already done elsewhere. For the second, follow **Take over**.
2. `state.py init`. Create `customization.yml` with `format_version: 1`, the project name (a working title is fine; say so) and language. Leave scenario and approach empty: the project manager decides them in *decide on next steps*, based on the study. Note a preference the user already has in `context`.
3. Ask who holds the three minimum roles (`project-sponsor`, `project-management`, `user-representative`), and record the names given: `state.py role <role-id> "<name>"`. Unfilled roles stay open and block the release. `method/guides/roles.md` says who may hold several roles.
4. Validate with `uv run <root>/scripts/validate.py docs/hermes/customization.yml`, then continue with **What is next**.

## Take over
1. `state.py init`, then `customization.yml` with the approach and scenario that were decided (`lookup.py search scenario` lists the ids). Record the roles before the documents: only people with a role can approve or confirm.
2. Register existing documents, Word and PDF included. Who approved a document, and when, must come from the user or from the document itself:
   - both known: `state.py document <id> --file <path> --status approved --by "<approver>" --date <YYYY-MM-DD>`
   - otherwise: `state.py document <id> --file <path> --status existing --by "<name>"`, with the person who tells you that the document is valid. This records a confirmation, not an approval, and is enough for the takeover.
3. Preview with `state.py adopt … --dry-run` and show the gaps. Record the takeover once a person has given the execution release (who, when, evidence) and a reason for the gaps.

## Tailor
Edit `customization.yml`. `examples/customization.yml` two folders up shows every setting; `method/guides/concepts.md` has the limits. Finish with `validate.py`.

## Record a decision or approval
The record is an audit trail, so each fact in it comes from a person in this conversation or from a document they point to: who decided, when, and the evidence.

1. Preview: `state.py decide <decision-id> --by "<name>" --date <YYYY-MM-DD> --evidence "<link or file>" --dry-run`. For a document: `state.py document <id> --status approved --by "<name>" --date <YYYY-MM-DD> --dry-run`. Leave out a date or evidence you do not have yet: the preview names it, and the real run requires it.
2. If it would be blocked, show the findings and offer to resolve them, in this order: close open points, then approve the documents, then decide. A change after approval would need a new approval. An override is the responsible person's choice; record it with their name and their own reason.
3. Run it without `--dry-run`, then show the new status.
