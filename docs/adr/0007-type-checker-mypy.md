# ADR-0007: Type checker — mypy replaces basedpyright

**Status:** Accepted, 2026-12-05. Supersedes the type-checker part of [ADR-0006](0006-developer-tooling.md).

## Context
ADR-0006 chose basedpyright because its Node runtime ships as a hash-pinned wheel. The dev-dependency vetting then found two problems (security register (maintainers' notes, not published) SEC-001, SEC-002):
- The bundled `nodejs-wheel-binaries` 24.19.0 is a third-party source build of Node. It lags two Node security releases, and no fixed stable wheel exists.
- The owner is uncomfortable with the basedpyright project's name and associations, and chose "the secure option".

## Decision
- Use **mypy** (2.4.1, MIT, from the python/mypy project). It needs no Node runtime.
- `strict = true` covers both `src/` and `tests/`, plus `warn_unreachable`. `spikes/` is excluded. `cadquery-ocp-stubs` still provides the OCP types.
- The pre-commit hook and the reviewer agent run `uv run mypy`.

## Alternatives considered
- **Keep basedpyright:** rejected for the reasons above.
- **ty (Astral):** reached 1.x only on 2026-12-05, inside our 14-day quarantine (the newest release past quarantine is 0.0.107). Revisit once a 1.x release has cleared quarantine, since it's fast and comes from the same vendor as uv and ruff.
- **pyright via npm:** brings back a Node toolchain outside the uv lock.

## Consequences
- Node is removed from the dev toolchain entirely, which resolves SEC-001 and SEC-002.
- mypy is slower than pyright, which doesn't matter at our size. The editor's Pylance diagnostics can differ slightly from mypy's. **mypy is the authority**: the hook and the reviewer use it.
- mypy's new transitive dependencies (`mypy-extensions`, `pathspec`, `ast-serialize`, `librt`) are vetted in the [dependency survey](../research/dependency-survey.md).
