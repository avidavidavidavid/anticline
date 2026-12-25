# Workflow conventions

## Branches
- **Until the MVP was done (closed 2026-12-06):** commits went directly to `main`.
- **Now (alpha from 2026-12-06, beta from 2026-12-19):** one branch per feature (`feat/<short-name>`, `fix/<short-name>`), merged into `main` after review. Outside contributors open a pull request from their fork; see [CONTRIBUTING.md](../../CONTRIBUTING.md).

## Commits
- **Small and frequent:** one logical change per commit, for traceability. Local commits may be amended or squashed later when that makes the history clearer.
- **Conventional Commits:** `type(scope): summary`, with the summary in the imperative and ≤ 72 characters. The body says *what* changed and *why*, wrapped at about 72 characters.
  - Types: `feat`, `fix`, `perf`, `refactor`, `test`, `docs`, `build`, `chore`.
  - Scopes: the module or area (`slicing`, `io`, `ui`, `plan`, `research`, `adr`, `features`, …).
- **Hook:** enable it once per clone with `git config core.hooksPath .githooks`. It runs ruff, mypy and fast tests on code commits, plus pip-audit when `uv.lock` changes. Use `--no-verify` only with a reason in the commit message.

## Feature loop (Definition of Done)
1. **Spec:** agree on the approach with the maintainer (an issue or a draft PR). Update PLAN/FEATURES; add an ADR if the decision is expensive to reverse.
2. **Tests first where practical:** black-box tests from the spec and docstrings.
3. **Implement** to the [code conventions](code.md).
4. **Self-check:** `uv run ruff check . && uv run mypy && uv run pytest`.
5. **Docs:** update the architecture overview, the class diagram and FEATURES status in the same commit series as the code.
6. **Review:** the maintainer reviews the diff against the spec (an independent AI review may help). Lint, types and tests gate each commit, and security-sensitive code gets a security review.
7. **Fix** blockers and majors. Note any deferred minors in the commit body or PLAN.
8. **Commit** in small steps, then mark the feature ✅ in FEATURES.md.

## Where files go
One table for people and agents, in [AGENTS.md](../../AGENTS.md#where-files-go):
- code in `src/anticline/`, tests mirroring it in `tests/`;
- ADRs, test-print docs and research notes under `docs/`;
- throwaway scripts in `spikes/<topic>/`;
- generated output only in `out/<tool>/`, with test prints as `out/test-prints/sNN_name.gcode`.

`3d_models/`, a local model folder and the repo root are never written to by tools or agents.

## Agents
How AI agents are used, and their rules: [agents.md](agents.md).

## Releases (maintainer)
1. Bump `version` in `pyproject.toml` and `__version__` in `src/anticline/__init__.py` (and `uv lock`), merge to `main`.
2. Tag it `v<version>` (for example `v0.1.0b2`) and push the tag. The **Release (Windows)** workflow builds the app, the installer, the zip and SHA-256 files, and attaches them to a draft release; it refuses a tag that doesn't match the project version.
   Workflows run on tags and manual dispatch only: none triggers on `issues`, `issue_comment` or `pull_request_target` with secrets or a write token (ADR-0022, [security](security.md)).
3. Check the draft on GitHub, write the notes, and publish it.
4. Locally, `ISCC.exe /DAppVersion=<version> packaging\anticline.iss` builds the same installer after the PyInstaller step (see the script's header).

## Stages and decisions
- Progress lives in the PLAN.md header and its open decisions (PLAN §9).
- Decisions that are expensive to reverse go in `docs/adr/NNNN-title.md`, from the [template](../adr/0000-template.md). Accepted ADRs are never edited in substance; they get superseded.
