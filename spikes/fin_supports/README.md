# fin_supports (throwaway spike for ADR-0018)

Write-up: `docs/research/fin-supports-spike.md`. Never import this from `src/`.
Run everything from the worktree root; outputs go to `out/spikes/fin_supports/`.
Layout code uses `manifold3d` (via `Region`), numpy and scipy only (no matplotlib; pictures are hand-written SVG).

## Files
- `fins.py`: shapes, strategies (a1/a2 parallel, b skeleton, c rib+inner, d corner, e crossed), `fill`, coverage.
- `layout.py [R]`: Q1 table plus SVG per shape (`layout_*.svg`, red dots = uncovered samples).
- `waves_seed.py`: Q2, `wave_band` with fins as seeds, margin sweep, shorter span.
- `spacing_break.py`: Q2, the fin spacing where `wave_band` starts to leave a gap.
- `pipeline.py [anchor_z]`: Q3, fin solid cut by the part's own layers (flat and `angled_surface`).
- `print_fin.py`: Q4, `support_fill` on fins versus a serpentine open path.
- `slender.py`: Q5, H/t table and rib rule.

## Checklist (each line pass/fail; paste commands from the root)
1. `uv run --no-sync python spikes/fin_supports/layout.py`
   - [ ] prints 36 rows (3 shapes x 6 strategies x raw/+fill) and writes 3 SVGs.
   - [ ] every `+fill` row has `unc mm2` <= 2.0 and `maxd` <= 4.0 (R = 4.0); the `raw` rows may fail.
   - [ ] `a2_par_edge` rect: 4 fins, length 156.2 mm, corners 2/2.
   - [ ] open `layout_rect40x30_R4.0.svg` in a browser: black fins, green supported edge at the bottom, no red dots on `+fill` panels.
2. `uv run --no-sync python spikes/fin_supports/waves_seed.py`
   - [ ] every strategy row (not `no fins`) has `fallback` 0.00; the `no fins` rows do not (rect 994.80).
   - [ ] with span 3.0 the rect `a2_par_edge` fallback is > 0 (97.71), at 3.5 it is 0.
3. `uv run --no-sync python spikes/fin_supports/spacing_break.py`
   - [ ] gap column is 0.00 up to s = 11.0 and 0.94 at s = 12.0 (reach about 5.13 mm from the fin edge).
4. `uv run --no-sync python spikes/fin_supports/pipeline.py`
   - [ ] `max overlap of fin region with the part's own outline` is 0.0000 in all five cases.
   - [ ] flat: `empty layers between` is `[0]` and the z gap is 0.000.
   - [ ] curved, xy distance 0.0: `empty layers between` is `[0]`; with xy distance 0.2 it includes 1 (0.19 mm).
5. `uv run --no-sync python spikes/fin_supports/print_fin.py`
   - [ ] t = 0.4: `support_fill` returns 0 polylines; t = 0.8: one closed loop of 40.0 mm; the serpentine rows cover 0.99.
6. `uv run --no-sync python spikes/fin_supports/slender.py`
   - [ ] 10 mm x 0.8 mm is `free` (H/t 12.5); 40 mm x 0.4 mm is `I + '+'` (H/t 100).
