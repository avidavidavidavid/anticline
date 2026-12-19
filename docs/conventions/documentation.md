# Documentation conventions

Plain markdown, written to be read cold. Each document states its purpose at the top and links to the source of truth rather than repeating it.

## Where things live
| Doc | Purpose | Updated when |
|---|---|---|
| `README.md` | What Anticline is, status, links | Status changes |
| `CLAUDE.md` | Rules for Claude sessions and agents | Conventions or architecture rules change |
| `docs/PLAN.md` | Stages, progress, open items, risks | Every stage boundary; new decisions or risks |
| `docs/FEATURES.md` | Every feature → stage; ✅ when done | A feature lands, or scope changes |
| `docs/adr/` | Decisions that are expensive to reverse ([template](../adr/0000-template.md)) | A new decision; supersede, never rewrite |
| `docs/architecture/overview.md` | What exists now: modules, responsibilities, dependency rules | **Same commit series** as any structural change |
| `docs/architecture/class-diagram.md` | Mermaid class diagram, implemented vs planned | Same commit series as any class/interface change |
| `docs/algorithms/*.md` | One page per non-trivial algorithm: math, invariants, references | When the algorithm is implemented or changed |
| `docs/conventions/*.md` | How we work | When a convention changes, with the owner's agreement |
| `docs/research/*.md` | Point-in-time research and audits | Append dated sections; don't rewrite history |
| `docs/test-prints/*.md` | One log per physical print | After each print |
| `THIRD_PARTY.md` | Provenance of anything borrowed | Same commit as the borrowed code |

## Style
- Short sentences, plain words. Use tables for comparisons, lists for steps.
- Give units on every number (mm, mm/s, °C, s). State uncertainty explicitly (**unverified**).
- Diagrams are Mermaid in fenced blocks, so they render on GitHub and in VS Code.
- Relative links between docs. Reference code as `path/to/file.py:line`.
- Write dates as `YYYY-MM-DD`.

## Code-level docs
Docstrings follow the template in [code.md](code.md). Docstrings carry the *how* and *why* of a function. The `docs/algorithms/` pages carry the math and references behind a whole subsystem.
