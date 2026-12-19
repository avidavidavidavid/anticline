# ADR-0006: Developer tooling

**Status:** Accepted, 2026-12-05. **The type-checker choice is superseded by [ADR-0007](0007-type-checker-mypy.md)**; everything else stands.

## Context
The owner wants unit testing, enforced conventions and security analysis on every change, with supply-chain safety as a priority ([dependency survey](../research/dependency-survey.md)). The survey found that the PyPI `pyright` wrapper downloads Node.js and the npm package at first run, outside the lockfile. The `pre-commit` framework likewise clones hook repositories from GitHub at run time.

## Decision
- **Environment:** `uv`, with `uv.lock` (hashes), Python 3.13, and a 14-day `exclude-newer` quarantine.
- **Lint and format:** `ruff`, including the bandit (`S`), bugbear, pydocstyle (Google convention), numpy and pytest rule sets.
- **Types:** `basedpyright`, which ships Node as a hash-pinned PyPI wheel (`nodejs-wheel-binaries`). It is strict on `src/anticline` and standard elsewhere. `cadquery-ocp-stubs` provides OCP types.
- **Tests:** pytest, hypothesis, pytest-qt (offscreen), pytest-benchmark (once by default), syrupy and pytest-cov. Warnings are errors.
- **Hooks:** a plain git hook (`.githooks/pre-commit`, enabled with `core.hooksPath`) that runs only locked tools. Docs-only commits skip it. `pip-audit` runs whenever `uv.lock` changes.

## Alternatives considered
- **pyright (PyPI wrapper):** a runtime Node download outside the lock.
- **mypy:** mature, but slower, and its results diverge from Pylance/pyright, which the editor already shows.
- **ty (Astral):** promising, but not yet established enough to standardize on. Revisit later.
- **The pre-commit framework:** convenient, but it downloads hook code at run time, which bypasses our lock.

## Consequences
- Every tool runs from `.venv`, so a clean `uv sync` reproduces the whole toolchain.
- The hook must be enabled manually per clone (documented in CLAUDE.md and the workflow conventions).
- Moving the quarantine cutoff forward means re-vetting deliberately in a commit of its own.
