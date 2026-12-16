# HERMES project management skills

Agent skills for running projects with [HERMES 2022 project management](https://www.hermes.admin.ch/en/project-management/method-overview.html). Scripts track the project and decide what blocks; the agent explains, writes and reviews; people decide.

> Not an official product of the Swiss Confederation. HERMES is an open standard of the Swiss Federal Administration, and the Swiss Confederation holds its copyright. The binding source is [hermes.admin.ch](https://www.hermes.admin.ch).

| Skill | Use it to |
|---|---|
| `hermes-run` | set up, take over and tailor a project, see what is next, record decisions |
| `hermes-draft` | write project documents and export them to Word |
| `hermes-check` | review documents and readiness for a release |
| `hermes-explain` | ask about the method |

## Setup

You need [uv](https://docs.astral.sh/uv/), which also provides Python where it is missing. In Claude Code:

```
claude --plugin-dir /path/to/this/repository
```

Other agents that support `SKILL.md` need the whole repository, because the skills share `scripts/` and `method/`.

Then open your project folder and ask, for example: "Set up a HERMES project here."

## Your project

Everything is in your project's `docs/hermes/`: Markdown documents, `state.yml` (written by scripts) and `customization.yml` (yours to edit, see [the example](examples/customization.yml)).

### Word files

Documents are written in Markdown and exported to the official Word templates. The templates are not included here: download them from [hermes.admin.ch](https://www.hermes.admin.ch) in your project's language and put them, zipped or not, into `docs/hermes/templates/`. Then ask for the export, or run `uv run scripts/export.py <document>`.

## Status

Early version. Document outlines exist for the project initiation order, its release checklist and the study. Word export works with the official German and English templates; French and Italian are untested. Word import is not built yet. See [the agreement](docs/agreement.md) for scope and decisions.

## Development

```
uv run --no-project --with pyyaml --with jsonschema --with python-docx --with markdown-it-py python -m unittest discover tests
python scripts/lookup.py check
```

## Licence

[MIT](LICENSE) for the code and texts of this repository. It does not cover HERMES itself.
