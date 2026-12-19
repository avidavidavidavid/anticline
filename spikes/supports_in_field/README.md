# supports_in_field (throwaway spike for ADR-0019)

Write-up: `docs/research/supports-in-field-spike.md`. Never import this from `src/`.
Run everything from the worktree root; outputs go to `out/spikes/supports_in_field/`.

## Files
- `common.py`: part, anchor and machine setup. `TILT=<deg>` env var rotates the part about X.
- `spike.py <anchor_z>`: support solid, options (a) and (b), gap, table, timings.
- `bench_tree.py`: cost of 20/100/400 tree-like branch solids, and a branch leaning past the footprint.
- `table.py`: text side view at x = 90 (matplotlib is not installed). Run after `spike.py`.
- `try_anchor.py`: which anchor heights slice.

## Checklist (run by hand; each line is pass/fail)
1. `cd spikes/supports_in_field; uv run --no-sync --project ../.. python spike.py 6.0`
   - [ ] prints `support [85. 92.85 0.] [95. 97.5 5.]` (support under the arm, top at the underside).
   - [ ] curved field: `empty layers between` is `[1]`.
   - [ ] curved field: `support top to part's lowest layer bottom` std < 0.01 mm (layer-relative gap uniform).
   - [ ] curved field: `support top (nozzle z) to underside` min > 0 (support never reaches the part).
   - [ ] flat layers: same table gives 0.200 everywhere.
   - [ ] `option a slice ok`, but `option a anchored parts` lists only the part (the support is not field-cut).
2. `uv run --no-sync --project ../.. python spike.py 4.0`
   - [ ] `option a ERR: ... too close above its anchor` (support-as-part gets its own, different stack).
   - [ ] option (b) table still shows `[1]` empty layers.
3. `TILT=6 uv run --no-sync --project ../.. python spike.py 6.0`
   - [ ] still `[1]` empty layers; gap to the layer bottom std < 0.01 mm.
4. `uv run --no-sync --project ../.. python bench_tree.py`
   - [ ] the three "inside shadow" rows finish with no error (under 1 s each for union + cut).
   - [ ] the "leaning past footprint" row ends in `SliceError: ... doesn't cover the whole part`.
5. `uv run --no-sync --project ../.. python table.py`
   - [ ] curved `support top` rises with y by ~0.02 mm per 0.25 mm, in steps of one layer; `part-bottom` minus `support top` stays about 0.17 to 0.19.
