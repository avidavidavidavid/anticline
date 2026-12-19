# Contributing to Anticline

Thank you for helping. Anticline is a **beta** non-planar slicer (version 0.1.0b1). Windows 10/11 is the only tested OS. Please read the [Code of Conduct](CODE_OF_CONDUCT.md) first.

Report security problems privately, as described in [SECURITY.md](SECURITY.md). Never open a public issue for them.

## Set up

1. Install [uv](https://docs.astral.sh/uv/). uv fetches Python 3.13 itself, so you don't need to install it.
2. Clone the repository and run `uv sync`.
3. Enable the pre-commit hook once per clone:
   ```
   git config core.hooksPath .githooks
   ```
4. Run the app with `uv run anticline`.

Linux and macOS are untested. The dependencies (PySide6, wgpu, OCP) have wheels there, but nothing has been tried. Reports of what works are welcome.

## Tests

| Tier | Command | When |
|---|---|---|
| Fast | `uv run pytest -m "not slow"` | The pre-commit hook runs it for you. |
| Slow | `uv run pytest -m slow tests/<package>` | Before a PR, for every package you touched. The hook skips these (real slices, test prints). |
| All | `uv run pytest` | Anytime. |

Also run `uv run ruff check .`, `uv run ruff format .`, `uv run mypy` (strict, for `src/` and `tests/`) and `uv run pip-audit`.

The pre-commit hook runs ruff, ruff format, mypy and the fast tests. A commit must pass it. Don't use `--no-verify` without a reason in the commit message.

See the [testing conventions](docs/conventions/testing.md).

## Code standards in brief

Full rules: [docs/conventions/code.md](docs/conventions/code.md).

- Python 3.13, fully typed, mypy strict.
- Every function and class has a docstring (Google style, plus Context / Algorithm / Invariants / Complexity where they apply). Arguments state dtype, shape and units.
- Vectorise numpy hot paths. Don't loop over vertices in Python. Use frozen dataclasses between pipeline stages.
- Every new function gets tests. Geometry gets property tests (Hypothesis). Don't weaken an existing test to make it pass; raise the disagreement instead.
- The headless core never imports UI libraries. Only `anticline.ui` may import PySide6, pygfx, wgpu or rendercanvas.
- Nothing assumes flat layers: layers are iso-surfaces of a layer field ([ADR-0005](docs/adr/0005-layer-field-and-sequence-toolpaths.md)), and every feature is cut by it ([ADR-0019](docs/adr/0019-supports-cut-by-the-layer-field.md)).
- Frames and units: right-handed, Z up, mm, bed origin at the front-left ([ADR-0004](docs/adr/0004-coordinates-units-rotations.md)).
- Security: no `eval`, `exec`, `pickle` or `shell=True`. Untrusted files (CAD, meshes, projects) are parsed in the worker process. Say in your PR if you touched file parsing, process execution or G-code output. See the [security conventions](docs/conventions/security.md).
- Code copied or translated from another project is logged in [THIRD_PARTY.md](THIRD_PARTY.md) in the same commit. Original code comes first.

## Where files go

The table is in [AGENTS.md](AGENTS.md#where-files-go). In short: code in `src/anticline/<package>/`, tests mirroring it in `tests/<package>/`, decisions in `docs/adr/`, test-print logs in `docs/test-prints/`, research notes in `docs/research/`, throwaway scripts in `spikes/<topic>/`, and generated output only under `out/` (gitignored).

## Branches, commits and pull requests

- Branch from `main`: `feat/<short-name>` or `fix/<short-name>`. Open a pull request into `main`.
- Use small [Conventional Commits](https://www.conventionalcommits.org/): `type(scope): summary`, imperative, up to 72 characters. Types: `feat`, `fix`, `perf`, `refactor`, `test`, `docs`, `build`, `chore`. One logical change per commit.
- Before you open the PR: lint, types, all fast tests, and the slow tests of the packages you touched must pass.
- Update [docs/FEATURES.md](docs/FEATURES.md) when a feature lands. Mark a row done only if its tests exist and pass. Update the [architecture overview](docs/architecture/overview.md) and [class diagram](docs/architecture/class-diagram.md) if the code structure changed.
- More detail: [workflow conventions](docs/conventions/workflow.md) and [documentation conventions](docs/conventions/documentation.md).

## Proposing a feature or a decision

- **Feature:** open an issue first and describe the problem. Agree on the approach before you write a lot of code.
- **Decision that is expensive to reverse** (a file format, a layer-field rule, a new dependency): write an ADR.
  1. Copy [docs/adr/0000-template.md](docs/adr/0000-template.md).
  2. Take the next free number (see the [ADR index](docs/adr/README.md)) and name it `NNNN-short-title.md`.
  3. Set the status to **Proposed**.
  4. Open a pull request to discuss it.
- An accepted ADR is not edited in substance. To change a decision, write a new ADR that supersedes it.
- A new runtime dependency needs a vetting pass first (see the checklist in [docs/research/dependency-survey.md](docs/research/dependency-survey.md)).

## Good first issues

Look at [docs/FEATURES.md](docs/FEATURES.md). Rows without a ✅ are planned or only partly built, and the Notes column says what exists. Small fixes, tests, docs and printer-profile checks are good places to start. Ask in an issue before you take a large row.

## Contributor licence agreement

Contributions need the individual CLA in [CLA.md](CLA.md). You sign it once, through the CLA Assistant bot, on your first pull request. The reason: the maintainer may offer the project under a second licence later. The code stays AGPL-3.0-or-later ([LICENSE](LICENSE)). The test models in `3d_models/` are CC BY 4.0 ([3d_models/LICENSE.md](3d_models/LICENSE.md)).

## AI coding assistants

[AGENTS.md](AGENTS.md) and [CLAUDE.md](CLAUDE.md) hold the same rules for AI coding assistants. AI-assisted pull requests are fine. They are reviewed like any other, and you are responsible for what you submit. You don't need an assistant to contribute, and you can ignore the `.claude/` folder.
