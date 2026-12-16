# Project agreement

Agreed with the project owner on 2026-12-16.

## Purpose

Agent skills that help people run projects with HERMES 2022 project management. The model is OpenSpec: scripts report status and assemble instructions, the agent writes the documents, and each project can customize the workflow.

**Users:** project managers, delivery teams and the owner. Other HERMES role holders will probably use the skills too.

## Skills

One Claude Code plugin with four skills in portable `SKILL.md` format, sharing one method index and one set of scripts. They are not split by phase; each loads the guide for the current phase.

| Skill | Job |
|---|---|
| `hermes-explain` | Answer method questions with sources |
| `hermes-draft` | Write project documents |
| `hermes-check` | Check documents and readiness for a decision |
| `hermes-run` | Set up and tailor a project, track its state, show what is next |

## Method knowledge

- `method/index.json`: facts extracted by script from HERMES online (names in four languages, relationships, minimum flags, templates, links).
- `method/briefs.json`: explanations of at most 25 words, in our own words.
- `method/glossary.json`: everyday terms mapped to HERMES entries.
- `method/guides/`: concepts, roles, and one guide per phase.
- `scripts/lookup.py` returns single entries, so the index never fills the agent's context.
- Full-text search over the manual is built locally from the user's own PDF. An MCP server may wrap the same code later.

## Project files

Markdown is the master. Everything lives in the project's `docs/hermes/`:

- `customization.yml`: what the project wants (configuration)
- `state.yml`: where the project stands (roles, documents, decisions). Only `scripts/state.py` writes it. The current phase is derived from the decisions, so the two cannot disagree
- the project documents

Real project data never enters this repository. Examples here are invented.

## Customization

`docs/hermes/customization.yml` holds configuration and custom prompts. It replaces the separate organisation folder discussed earlier. Templates and longer prompts can be files that it refers to. The approved format is shown in [`examples/customization.yml`](../examples/customization.yml).

`format_version` is the version of the file format. It is a whole number that only increases when existing files would stop working. Scripts refuse a file with a missing or newer version, and offer to migrate an older one after showing the changes.

The structure is defined by a JSON Schema, `schemas/customization.v1.schema.json`, which editors can use for completion and inline errors. `scripts/validate.py` applies the schema, then checks what a schema cannot express: unknown ids, missing files, duplicate keys and circular requirements.

Customization may add and tighten. It cannot silently remove a HERMES minimum: that is a blocking finding which needs a recorded override. The limits are in `method/guides/concepts.md`.

## Checks

- Scripts alone decide what blocks: missing minimum documents, unfilled sections, missing or conflicting roles, contradictions in dates, costs, versions or names, and decisions without person and date.
- Documents state the amounts and dates people commit to as `figures` in their front matter. Scripts compare them within a document (cost and ceiling, last delivery and phase end) and between documents.
- `checks` in `customization.yml` sets conflicting figures and changes after approval to `block` (default) or `warn`. `--strict` on `status` and `decide` turns these warnings into blocks for one run. No switch loosens a check.
- If a document's text differs from what was approved, that blocks.
- Documents that depend on an event, such as a change request, only cause a warning when missing.
- An override cannot lift errors that would make the record itself wrong: a decider without the responsible role, an impossible date, or a decision outside its phase.
- Findings that need judgement come from the model. They are warnings and never block.
- A named person can override a block, with a reason that goes into the decision log.
- `--dry-run` reports the same findings, changes nothing and never blocks.

## Taking over a project after initiation

- For projects whose initiation was done elsewhere. `state.py adopt` starts tracking in execution (agile) or concept (traditional).
- It needs the execution release with person, date and evidence. Approach and scenario come from `customization.yml`.
- Missing initiation documents need one reason from a named person and stay visible in `status` until they are closed. Checklists of past decisions are not asked for.
- A document whose approver or approval date is unknown gets the status `existing`: a named person confirms that it is valid. No approval is recorded, and outside a takeover it does not replace one.
- Existing Word and PDF files can be registered. Changes to them are detected; their content is not checked.
- Takeover in later phases is not supported yet. The `baseline` section in `state.yml` already names the starting phase, so it can be added without a new format.

## Decisions

- The AI may decide reversible matters inside a document, such as structure. It marks them "(decided by AI)", and its proposals "(recommended by AI)", translated into the document's language.
- Only people decide HERMES decision tasks, releases, milestones, acceptances, budget, contracts, role assignments and risk acceptance.
- A recorded decision has person, role, date and evidence. Dates are never filled in by default. The script checks that the person holds the responsible role. This is an audit trail, not a signature.
- On confirmation, name and date replace the marker; the decision log keeps the AI origin. Unconfirmed markers stay visible in exports.
- Missing facts are marked open, never invented.

## Word

- Export fills the official template. The user downloads the template ZIP, because the site's `robots.txt` blocks automated download.
- The Markdown file stays the master. Cover page and document log are filled from the recorded facts; an approval appears only while the text is unchanged. Open points and AI markers are highlighted. Help texts and examples of the template are left out.
- An export never replaces a file that someone edited in Word, unless a person asks for it.
- Import lists comments, tracked changes and changed text, to accept or reject. Layout changes are ignored.

## Language and technology

- Skills in English, project documents in the project's language, German tested first.
- Python, run through `uv`, on Windows, macOS and Linux. The lookup and index scripts need only the standard library; the validator needs `pyyaml` and `jsonschema`, the Word export also `python-docx` and `markdown-it-py`.

## Copyright and licence

- The owner considers the repository permitted, because HERMES is an open standard of the Swiss Federal Administration. Publication does not wait for a reply to the letter asking the administration for consent (kept outside the repository).
- Manual text and official templates are not committed.
- MIT for our own work, with a notice that HERMES belongs to the Swiss Confederation and that this is not an official product.

## Milestones

1. Method index (done)
2. State file and status script (done)
3. The test project's project initiation order, through all four skills
4. Version 1: the complete initiation phase, accepted as usable by the project manager

The approach (traditional or agile) of the test project is open. The study prepares it, and the project manager decides it after consulting the sponsor.

## Open

- Names for sponsor, project manager and user representative
