# Testing conventions

## Layout and running
- `tests/` mirrors `src/anticline/` (for example `src/anticline/slicing/field.py` → `tests/slicing/test_field.py`). Shared fixtures live in `tests/conftest.py`.
- `uv run pytest` runs everything. The pre-commit hook runs `pytest -m "not slow"`.
- **Markers** (strict: unknown markers are errors):
  - `slow`: more than about 1 s; excluded from the hook.
  - `gui`: needs Qt; runs **offscreen** (conftest sets `QT_QPA_PLATFORM=offscreen`), so no windows appear.
- **Warnings are errors** (`filterwarnings = ["error"]`). If a third-party warning is unavoidable, add a narrowly scoped ignore in `pyproject.toml`, with a comment saying why.

## What to test
- **Behaviour and invariants, not implementation.** Tests are written from the docstring and spec. Ideally the `test-writer` agent writes them before seeing the implementation.
- **Geometry gets property tests** (Hypothesis) on invariants. For example:
  - Offsets never grow a polygon.
  - Layer surfaces never cross: S_{k+1} ≥ S_k + t_min.
  - The final blend layer equals the anchor.
  - **Flow conservation:** Σ width·height·length is within ±5% of the part volume.
  - Every move stays inside the build volume.
- Use the `dev` profile (50 examples, the default) locally, and `HYPOTHESIS_PROFILE=ci` (500 examples) for thorough runs.
- **Golden files** (syrupy snapshots) for G-code and other text outputs. Snapshot updates (`--snapshot-update`) must be reviewed in the diff like code.
- **Round trips:** IR → G-code → reader → IR must agree.
- **Reference oracle:** compare totals and timing with OrcaSlicer/Bambu Studio output for the same model.
- **Fixtures as tests:** `tests/test_models.py` pins the CAD test models' geometry, so editing a model can't silently invalidate plan numbers.
- **Architecture tests:** `tests/test_package.py` asserts that the core never imports UI libraries.

## Benchmarks
- Mark performance-relevant paths with the `benchmark` fixture. By default they run once, untimed (`--benchmark-disable`). Time them with `uv run pytest --benchmark-enable --benchmark-only`.
- **Baselines** (RTX 3070 / Ryzen 9 7950X machine):

| Benchmark | Median | Recorded |
|---|---|---|
| `test_bench_step_import` (10 mm cube STEP read) | 2.84 ms | 2026-12-05 |

- A regression above 20% against the baseline fails review (PLAN §6.3). Update this table whenever a baseline legitimately changes.

## Coverage
`uv run pytest --cov` gives branch coverage of `anticline`. There's no hard threshold yet. New code should come with tests covering its branches, and the reviewer checks this.

## Physical prints are tests too
Each test print gets a log in `docs/test-prints/YYYY-MM-DD-<name>.md` with settings, the G-code hash, measurements (calipers), photos, and pass/fail against the stage's exit criteria.
