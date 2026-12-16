# HERMES project management skills

Agent skills for running projects with [HERMES 2022 project management](https://www.hermes.admin.ch/en/project-management/method-overview.html). Scripts track the project and decide what blocks; the agent explains, writes and reviews; people decide.

> Not an official product of the Swiss Confederation. HERMES is an open standard of the Swiss Federal Administration, and the Swiss Confederation holds its copyright. The binding source is [hermes.admin.ch](https://www.hermes.admin.ch).

| Skill | Use it to |
|---|---|
| `hermes-run` | set up, take over and tailor a project, see what is next, record decisions |
| `hermes-draft` | write project documents |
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

## Status

Early version. Document outlines exist for the project initiation order, its release checklist and the study. Word export and import are not built yet. See [the agreement](docs/agreement.md) for scope and decisions.

## Development

```
uv run --no-project --with pyyaml --with jsonschema python -m unittest discover tests
python scripts/lookup.py check
```

## Licence

[MIT](LICENSE) for the code and texts of this repository. It does not cover HERMES itself.
