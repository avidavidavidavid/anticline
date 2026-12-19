# Spike: supports as 3D solids cut by the layer field (ADR-0019)

Code: `spikes/supports_in_field/` (throwaway, run by hand with its README checklist). Output: `out/spikes/supports_in_field/` (`side_table.txt`, `res.npz`). Measured 2026-12-12 on the A1 mini defaults (h = 0.2 mm, slope limit 11.5 deg). Timings are medians of 5 on one dev machine.

## Summary
1. **Works.** A grid support solid (232 mm3, 26 triangles) built before slicing and cut with the part's own layer surfaces gives per-layer support regions that stop exactly N layers below the part's lowest layer in every column (760 of 760 columns: 1 empty layer).
2. **Gap in layers is uniform; gap in Z is not.** Support top to the part's lowest layer bottom: 0.171 to 0.192 mm (std 0.006), against 0.200 flat. Support top to the flat arm underside: 0.092 to 0.284 mm (std 0.059), because the layers are tilted against that underside. The nozzle never touches the part (min 0.09 mm).
3. **Cheap.** Build 0.02 s; cutting 58 layers adds 0.04 s to a 0.34 s slice (about 12 %). 400 tree-like branches (2000 primitives): union 0.77 s, cut 0.15 s.
4. **Only the least invasive route works:** reuse the part's `_PartStack` layers and cut the support solid with them (option b'). Adding the support as a plate part (option a) gives it a different, unrelated stack or none.
5. **Hard limit found:** `section_along` raises if the support sticks out past the part's shadow, where the extended anchor does not reach (a leaning branch). ADR-0011 coverage has to grow to cover supports.

## Setup (what was actually built)
- Part: the 5 mm wave strip on the bed centre: leg x 85..95, y 82.5..92.5, z 0..10; arm y 92.5..97.5, z 5..10 (flat underside at z = 5, 50 mm2).
- Field: `angled_surface.STEP` (about 5 deg) as a free anchor at z = 6 through the arm. `slice_plate` accepts anchor z = 4 to 7; z = 8 is refused (too close to the top). Zone 3..9 mm, 58 layers, 38 curved.
- The underside here is flat, so "curved underside" means curved **relative to the layers**. A second case rotates the part 6 deg about X (underside tilted, `TILT=6`).

## Method that worked (option b')
1. Downward faces: normal z < -cos 45 deg and above the bed (2 triangles). Project to the bed (a `CrossSection` union), extrude to the highest underside z, subtract the part grown 0.35 mm in XY (Minkowski with a 1 um-high disc). Result x 85..95, y 92.85..97.5, z 0..5.
2. Take the planner's own `_part_stack` and its layers. Cut the support with each layer exactly as `_stack_jobs` and `_cut` cut the part: zone-trimmed and `refined(CURVED_REFINE_MM)` inside the zone, whole outside, `section_along(layer.surface.mid)`.
3. Gap: `support_k = cut_k minus union(part outlines of layers 0..k+N)`, N = 1. This is the crude per-layer version and it was enough.

### Options tried
- **(a) Support as an extra part body.** `slice_plate` runs without error, but `_anchored_parts` only shapes parts the anchor *passes through*. With the anchor at z = 6 (above the support's top at 5) the support is a flat part: flat layers beside the part's curved ones, no shared gap, and it prints as part wall. With the anchor at z = 4 the support is anchored, but gets its own stack and fails to size ("the part's top (5.00 mm) is too close above its anchor"); even if it sized, its layer surfaces would not match the part's, because a stack depends on that body's height and shadow. At z = 6 a standalone stack for it fails too ("no footprint to blend over"). ADR-0010 sizing is per body, so (a) cannot give one field.
- **(b) Union part + support into one body, split afterwards.** Not built. It would change the part's shadow and zone sizing (the support would count as part), and then needs the same split as (b'), so it only adds risk. Guess.
- **(b') Same stack, two solids.** Works, see above. It needs no change to blend sizing, because the support lies inside the part's shadow.

## Gap measurements (N = 1, 0.25 mm column grid, anchor z = 6)
| Case | columns | support top to part's lowest layer bottom (mm) | support top to arm underside (mm) | empty layers |
|---|---|---|---|---|
| curved field | 760 | 0.171..0.192, std 0.006 | 0.092..0.284, std 0.059 | 1 everywhere |
| flat layers | 760 | 0.200 | 0.200 | 1 everywhere |
| curved, part tilted 6 deg | 1840 | 0.173..0.200, std 0.009 | 0.104..0.299, std 0.049 | 1 everywhere |
| flat, part tilted 6 deg | 1840 | 0.198 | 0.103..0.297 | 1 everywhere |

Anchor z = 5: same (0.171..0.192; to the underside 0.091..0.260). Anchor z = 4: 0.124..0.145 (layers thin more there). Top support layer index is 23..25 across the column (flat: 23), i.e. the support stair-steps with the field. Side view at x = 90: `out/spikes/supports_in_field/side_table.txt` (matplotlib is not installed, so no PNG).

Reading: the gap is uniform in layers (what the ADR promises), not in Z. A Z-gap of 0.2 flat becomes 0.09..0.28 against a flat underside. If the underside is flat and you want a uniform Z gap, the field is the wrong ruler; this is inherent to ADR-0019 decision 4. Support was never above the underside.

## Timings (s, medians)
| Step | Time |
|---|---|
| support solid build | 0.016..0.021 |
| `slice_plate` anchored, no support | 0.34 (first call about 1.8, warm-up) |
| `slice_plate` with support body as a part (option a) | 0.35 to 0.36 (0.49 tilted) |
| option b' cuts: part 58 layers / support 58 layers | 0.004 / 0.033..0.044 |
| tree-like, n branches (5 primitives each) | primitives, union, minus part, refine, cut 58 layers |
| n = 20 | 0.00, 0.03, 0.01, 0.01, 0.11 |
| n = 100 | 0.02, 0.18, 0.01, 0.02, 0.17 |
| n = 400 | 0.08, 0.77, 0.01, 0.01, 0.15 |

Most of an anchored slice is `_part_stack` (extension, blend), not cutting. The tree numbers are over a 9 x 4 mm footprint, so many overlapping branches; real trees over a Benchy-size area are larger (guess: a few seconds for union).

## What the planner would need to change
- New module `slicing/support_solid.py`: overhang faces from the mesh (shared with the S13 warnings), column and grown-part booleans, later trees.
- `planner.slice_plate`: after `_stack_jobs` (and after the flat group is built), build the support solid per part or group, then make a second job per layer with `_Job(support_solid, layer)` using the **same `Layer` objects**; `_Job` gets a `support_outline` slot; run `_cut` on it. Replace the `any(job.layer.surface ...)` skip in the supports loop and drop `support_skipped`.
- A gap function (N layers, per column) over part outlines, then `slicing.supports.support_fill` takes the region instead of calling `detect_overhang`. `_plan_supports`, `plan_supports`, `plan_tree_supports` retire as 2D planners.
- `_stack_jobs`: the zone-trimmed and refined support solid, like `stack.bent`.
- ADR-0011 `extension.extend_anchor`: the shadow must include the support footprint (union of part and support), and `_part_stack` sizing must not change because of it (guess: extend over the union but size over the part).
- Flat pieces beside a zone and `own = False` context series: supports under flat pieces need their own planar pass.

## Risks for tree supports
- Coverage: any branch outside the extended anchor's domain makes `section_along` raise (reproduced: 100 branches leaning 3 mm past the footprint fail at layer 15).
- Triangle count: spheres and cylinders refined to `CURVED_REFINE_MM` gave 6k to 27k triangles; cost looked fine at 400 branches but is untested at Benchy scale.
- Tree branches rising over the part's lower layers between support and the zone need slope checks like part moves (the layers only guarantee the field's slope, not the branch's).
- Sphere/cylinder unions are manifold-safe in manifold3d; the grown-part subtraction needs the part to be a valid manifold (it is, since it already slices).

## Open questions from ADR-0019
- **Cost of 3D booleans for trees:** 400 branches union in 0.8 s here (new evidence, small footprint). Benchy scale open.
- **Blend sizing and support columns:** sizing can ignore supports if they lie within the part's shadow (shown); outside it, the anchor extension must cover them. Not tested: a support that needs a *longer* zone than the part.
- **Support-on-model:** not tested. The gap filter already handles "part above"; a branch landing on the part needs part layers below it, not above, so it would use the same filter mirrored (guess).
- **Overhang detection relative to the layer:** not tested; guess: the mesh-normal test is off by at most the layer slope (about 5 deg here), small against the 45 deg threshold; not measured.

## Limits
One part, one 5 deg anchor, a flat underside (plus a 6 deg tilt); grid only (no walls, interface or print); the gap is the crude per-layer subtraction; XY gap by a 1 um Minkowski disc (vertical shrink under 1 um); no G-code, no collision gate, no sliver or thin-region cleanup. The `GeometryError` for out-of-footprint supports is shown only with a synthetic tree.
