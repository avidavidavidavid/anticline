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
| `test_bench_slice_cylinder_through_two_joined_anchors` (40 mm cylinder, two generated anchors) | 2.93 s | 2026-12-26 |

- A regression above 20% against the baseline fails review (PLAN §6.3). Update this table whenever a baseline legitimately changes.

## Coverage
`uv run pytest --cov` gives branch coverage of `anticline`. There's no hard threshold yet. New code should come with tests covering its branches, and the reviewer checks this.

## Physical prints are tests too
Each test print gets a log in `docs/test-prints/YYYY-MM-DD-<name>.md` with settings, the G-code hash, measurements (calipers), photos, and pass/fail against the stage's exit criteria.

### Test coupons: labelled, and tall and thin (owner, 2026-12-23)
Every coupon on a test plate must say, on the part itself, **which test it belongs to and where it sat in the pattern**. A plate gets scraped off, coupons get mixed up, and the photo of an underside is useless if nobody knows which coupon it was.

**Always:**
- **The G-code** carries one `; COUPON <test> r<row>c<col> <parameters> x=… y=…` comment per coupon, and the plate's write-up has a layout table with row 1 at the front and column 1 on the left.
- **The coupon** carries its test ID and position in one of the marks below. Pick the one that fits the coupon. The test ID is short (Q12, S24…).
- **An orientation mark**: a chamfer on the front-left vertical edge, so a loose coupon can be put back the right way round and its underside photo matched to the plate.

**A plate marker, on printers with a camera:** one ArUco marker (dictionary `DICT_4X4_50`) printed on the plate, in front where the camera sees it best. The plate's write-up records its ID, next to the layout table and the G-code hash. It identifies the plate and gives a camera the plate's position, so each coupon can be found in the picture. It doesn't replace the marks on the coupons, which still identify a coupon once it's off the plate.
- Print it as a white tile, 0.6 mm thick, with the marker's dark cells left as holes so the black PEI shows through. One filament is enough.
- Make the marker at least **40 mm across** (5 mm cells, 8 × 8 cells with a 1-cell white border). On the Qidi Plus 4's camera a 40 mm marker read with default settings, a 32 mm one only with tuning, and a 24 mm one not at all (spike, 2026-12-24).

**Marks to choose from** (all are geometry, so they survive printing in one colour):
- **Raised text** on the front face, for example `Q12 C3`: at least 5 mm tall and 0.6 mm proud. Side walls print text well; tops of small coupons don't.
- **Ring code**: grooves about 0.4 mm deep and one layer band tall around a tall coupon, at fixed heights, read like a barcode from any side. For example, a start groove, then row in binary, then column in binary. Made for tall coupons and readable by a camera.
- **Notch count**: small notches on the left vertical edge for the row and on the right edge for the column. Easy to count by eye and by camera.
- **Domino pips**: dimples on the top face, with the row on the left half and the column on the right.
- **Step tally**: a small staircase on the back face with one step per column.
- **Break-off flag**: a thin tab carrying the text, snapped off once the coupon is scored, for coupons too small to mark.
- **Colour bands**, on printers that can change filament: a stripe at a coded height.
- **Its own anchor**: a small non-planar top whose tilt direction or wave count encodes the position. It's fun to read and tests the slicer on the way, but use it only alongside a plainer mark.

**Shape: tall and thin**, so coupons come off the plate easily, by hand or pushed by the toolhead, and a whole plate can be cleared quickly:
- Footprint about 6–10 mm a side, and height at least three times the footprint's width, typically 25–40 mm. Above about five times the width, the coupon wobbles under the nozzle while printing, so widen the base with a small foot instead.
- No brim unless the footprint is under 6 mm.
- Put the feature under test (an overhang, a wave ledge, a surface) near the top, and record its height. A feature high up prints with different cooling and wobble than one near the bed, which is part of the result.
- Space coupons at least 15 mm apart. Lay them out in rows so pushing one over can't hit a neighbour.
