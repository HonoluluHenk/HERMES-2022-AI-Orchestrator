---
name: hermes-check
description: Checks HERMES 2022 project documents and whether a project is ready for a phase release, milestone or other formal decision. Use for reviewing a HERMES document, "are we ready for the release", or finding gaps and contradictions before a sponsor decides.
---

# Check against HERMES

Checking leaves the project unchanged. Report findings; fixing them is a separate request.

Scripts are in `scripts/`, two folders above this file; `<root>` below is that parent folder. Run them from the user's project folder.

1. **Blocking findings.** Run `uv run <root>/scripts/state.py status`. For readiness, the lines marked `BLOCKS` (in the project language, such as `BLOCKIERT`) under the decision are the complete list. `--details` lists every open point. For a single document, use the lines that name it. Report them as they are: only scripts block, so the result is the same for everyone. Add `--strict` when the user wants a strict check; it turns configured warnings into blocks. The lists of project decisions are kept in `state.yml`, so they are never missing.
2. **Assemble.** For each document in scope, run `uv run <root>/scripts/instructions.py check <id>`, with the id `status` shows in parentheses. `uv run <root>/scripts/lookup.py show <id>` tells who must be involved.
3. **Judge.** Read each document in full and go through:
   - every outline section: does it do what the outline says, for the right phase?
   - every rule and custom check prompt
   - the `figures` in the front matter against the text; every total, recalculated; every date against the others; names, roles and amounts against the other documents
   - every claim a decision rests on: does it have a source?
   - would the person who decides know what they commit to, at what cost and until when?
4. **Report** in this order, worst first in each group:
   - **Blocks** (script)
   - **Contradictions**, quoting both places
   - **Warnings and suggestions**, marked as recommended by AI
   Each finding names file and section, the problem, and what would resolve it. Link the HERMES page when the finding rests on the method.
5. **Close** with one sentence: blocked by how many script findings, how many contradictions to resolve before signing, and who decides. Say "ready" only when both numbers are zero. The release itself is that person's call.
