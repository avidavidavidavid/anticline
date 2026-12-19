# S14 blending prototype: numeric results

Throwaway code: `spikes/s14_blending/run.py` (numpy and scipy only; `tessellate_step` read-only).
Raw output: `spikes/s14_blending/results_dx0.1.txt` and `results_dx0.2.txt`. Owner checklist:
`spikes/s14_blending/CHECKLIST.md`. Date 2026-12-05. h = 0.2, r = 0.6, t_min = 0.12, slope limit 11.5 deg.

## Summary

- **Per-column interpolation with linear w(k) = k/N passes every check** on all three real anchors:
  thickness inside [0.12, 0.20] (to 0.001 mm), slope of every layer at most the anchor's slope
  (5.0 and 7.26 deg, below 11.5), |S_N - T| = 0 (float precision), volume error about 1e-16 relative.
- **The roof reproduces PLAN 2.1 exactly:** N = 11, z0 = 2.800, thickness 0.1205 to 0.2000.
- **The thickness clamp never fired** on a correct linear interpolation (0 cells in every case). For
  whole-part anchors it is not needed as a correction; keep it only as an assertion or invariant test.
- **Eased weights as plain w(k) break the thickness bounds.** Smoothstep drops to 0.015 to 0.03 mm
  and rises to 0.30 mm, and no N makes it feasible: the first and last layers get Dw near 0.
  A mild mix (0.75 k/N + 0.25 smoothstep) is feasible only with 2 to 4 times more layers
  and a lower z0, and sometimes does not fit the pillar. Recommend **linear w** by default.
- **The z0 formula needs a boundary-aware search.** For the pillar, `Tmax - N*h` is not a multiple
  of h and the plain N is too small: the angled case needs N = 24 (formula says 22), z0 = 6.2.
- **`continue` mode has a real top problem:** about 20% of the area ends in a final partial layer
  under 0.04 mm and 60% under t_min. A gentle fade over the remaining height ("fade-to-top") avoids
  this: thickness 0.166 to 0.198 (angled) with no slivers.
- **The slope-limiting sweep guarantees the slope and the t_min bound on layers below, but it cannot
  print the anchor.** For a 20 deg V the top layer ends up to 1.6 mm below T. It is not needed for the
  three whole-part anchors (all under 11.5 deg).
- Run time is small: 1 to 15 ms per blend at 0.1 mm grid (201 x 201 x 24 layers), 30 to 370 ms to raster
  a STEP. The sweep's naive implementation does not scale (see section c).

## Method

- Grid: nodes every dx (default 0.1 mm; also checked at 0.2) over the footprint; trapezoid cell
  area per node. Slopes use `np.gradient` on each layer (a measurement, not the closed form).
- Anchors:
  - roof: T = 4.125 + 0.0875 y over 10 x 10 (analytic);
  - angled pillar: 20 x 20, 5 deg plane, mean height shifted to 10 mm (analytic; the tessellated mesh
    rasterises to the same field within 5e-9 mm);
  - wave pillar: `wave_surface.STEP` meshed at 0.01 mm deflection, triangles rasterised to nodes
    (barycentric, max z), shifted to mean 10 mm;
  - V: `collision_surface_test.STEP` raster gives T = 0.364 |y| (20.00 deg, valley along y = 0); the
    sweep uses the analytic equivalent, mean shifted to 10 mm.
- Blend zone: S_k = z0 + w(k/N)(T - z0). Sizing: smallest N >= ceil(dT/(h - t_min)) for which a
  z0 that is a multiple of h exists with `max Dw (Tmax - z0) <= h` and `min Dw (Tmin - z0) >= t_min`.
  For linear w this reduces to the PLAN formula plus the boundary alignment.
- Columns are independent, so thickness is the vertical gap S_{k+1} - S_k. The normal-direction gap
  is smaller by cos(slope) (0.4% at 5 deg, 0.8% at 7.3 deg); ignored here.
- `t-rat` = worst per-layer max/min thickness (limit 1/r = 1.667). `clamped` counts cells outside
  [t_min, h] (1e-7 tolerance); `clampMx` is the largest correction a clamp would have to make.

## (a) Blend below the anchor

Columns: N, z0 or Z1 (mm), min and max thickness over all layers and cells, worst thickness ratio,
max layer slope (deg), max |S_N - T| (mm), relative volume error, cells a clamp would change, largest clamp
change (mm), run time (ms, 0.1 mm grid). `*` = no feasible N exists for this weight (see below), so
the row uses the linear N and z0 to show the violation.

| Case | w | N | z0 | t_min | t_max | ratio | slope | land | vol err | clamped | clampMx | ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| roof | linear | 11 | 2.800 | 0.1205 | 0.2000 | 1.660 | 5.00 | 0 | 1.6e-16 | 0 | 0 | 1 |
| roof | smoothstep* | 11 | 2.800 | 0.0309 | 0.2992 | 1.660 | 5.00 | 0 | 1.6e-16 | 71710 | 0.099 | 4 |
| roof | mix25* | 11 | 2.800 | 0.0981 | 0.2248 | 1.660 | 5.00 | 0 | 1.6e-16 | 21816 | 0.025 | 5 |
| roof | mix50* | 11 | 2.800 | 0.0757 | 0.2496 | 1.660 | 5.00 | 0 | 0 | 45652 | 0.050 | 5 |
| angled pillar | linear | 24 | 6.200 | 0.1219 | 0.1948 | 1.598 | 5.00 | 0 | 1.5e-16 | 0 | 0 | 7 |
| angled pillar | smoothstep* | 24 | 6.200 | 0.0148 | 0.2915 | 1.598 | 5.00 | 0 | 1.5e-16 | 623904 | 0.105 | 10 |
| angled pillar | mix25* | 24 | 6.200 | 0.0951 | 0.2190 | 1.598 | 5.00 | 0 | 3.0e-16 | 161604 | 0.025 | 10 |
| angled pillar | mix50* | 24 | 6.200 | 0.0683 | 0.2431 | 1.598 | 5.00 | 0 | 3.0e-16 | 373056 | 0.052 | 10 |
| wave pillar | linear | 14 | 7.800 | 0.1252 | 0.1877 | 1.499 | 7.26 | 0 | 1.3e-16 | 0 | 0 | 4 |
| wave pillar | smoothstep* | 14 | 7.800 | 0.0256 | 0.2796 | 1.499 | 7.26 | 0 | 0 | 365882 | 0.094 | 7 |
| wave pillar | mix25 | 43 | 2.800 | 0.1205 | 0.1996 | 1.130 | 7.26 | 0 | 0 | 0 | 0 | 13 |
| wave pillar | mix50* | 14 | 7.800 | 0.0754 | 0.2337 | 1.499 | 7.26 | 0 | 2.6e-16 | 216980 | 0.045 | 8 |

Grid points: 101 x 101 (roof) and 201 x 201 (pillars). At dx = 0.2 every N, z0, slope and bound is unchanged.

Findings:

- **Roof and pillars, linear:** all bounds met with no clamp needed. Pillar anchors have T_max - T_min of
  1.75 mm (angled) and 0.875 mm (wave; the file's real relief is 0.875 mm, not the +-3 mm in PLAN 2.2).
- **z0 alignment.** Roof: `Tmax - N*h` = 2.800 is already a boundary. Angled pillar: formula N = 22 gives
  z0 = 6.475 (not a boundary); the valid window for N = 22 is z0 in [6.475, 6.485], which holds no multiple of 0.2, so the search
  moved to N = 24, z0 = 6.2. Wave pillar: formula N = 11, z0 = 8.228; search gives N = 14, z0 = 7.8.
  Expect 0 to 3 extra layers; the sizing must be a search, not a closed form.
- **Why easing fails.** Thickness of layer k in a column is (w_{k+1} - w_k)(T - z0). The smallest
  Dw of an eased w is far below 1/N and the largest is above it (smoothstep: 3/N^2 and 1.5/N),
  while the column-to-column ratio (T_max - z0)/(T_min - z0) already uses up 1/r. Smoothstep is infeasible
  for any N (checked to N = 400). A mild mix has Dw in [0.75/N, 1.125/N], ratio 1.5, which fits under
  1/r = 1.667 only when (T_max - z0)/(T_min - z0) <= 1.11, i.e. z0 far from T. That costs layers: 43 vs 14 on the wave,
  and for the angled pillar mix25 has no feasible N up to 400 (z0 would go below the first layer).
  Benefit of easing: the worst thickness ratio drops (1.13 vs 1.50), so layers are closer to parallel.
  Cost: many more layers and tighter slack. Not worth it by default.
- **Slope.** Slope(S_k) = w_k slope(T), maximum 5.00 and 7.26 deg, always at S_N. Easing does not
  change the maximum, only how fast it is approached.
- **Volume.** Sum of thickness x cell area equals the integral of (T - z0) to 1e-15 (a telescoping
  identity; it confirms no cell loses material to numerical clipping, not much more).

## (b) After the anchor, pillar of 20 mm

### (b1) blend_to_neutral: T to flat Z1, sized with the same rule (mirrored)

| Case | w | M | Z1 | t_min | t_max | ratio | slope | land | clamped | layers: flat + blend + anchor + blend + flat | ms |
|---|---|---|---|---|---|---|---|---|---|---|---|
| angled | linear | 24 | 13.800 | 0.1219 | 0.1948 | 1.598 | 5.00 | 0 | 0 | 31 + 24 + 1 + 24 + 31 | 6 |
| angled | mix25 | 93 | 25.6 | 0.1200 | 0.1993 | 1.119 | 5.00 | 0 | 0 | does not fit in 20 mm | 26 |
| wave | linear | 13 | 12.000 | 0.1209 | 0.1882 | 1.556 | 7.26 | 0 | 0 | 39 + 14 + 1 + 13 + 40 | 4 |
| wave | mix25 | 42 | 17.000 | 0.1201 | 0.1994 | 1.133 | 7.26 | 0 | 0 | 14 + 43 + 1 + 42 + 15 | 13 |

Linear works and leaves 31 to 40 flat layers on top, so the top skin is planar and unaffected. Z1 lands on a
planar boundary (multiple of h) by the same search. The mirrored formula has the same extra-layer
behaviour (angled needs 24, formula says 22).

### (b2) continue: stacked copies S_j = T + j h

| Case | first layer leaving the part | last partial layer | wedge layers | last layer r >= t_min | split with previous (0.04 <= r < t_min) | r < 0.04 |
|---|---|---|---|---|---|---|
| angled | j = 46 (T_max + j h = 20.075) | j = 54 | 9 | 41.2% | 38.2% | 20.5% |
| wave | j = 48 (20.028) | j = 52 | 5 | 43.1% | 33.5% | 23.5% |

- **Containment.** The copies are vertical shifts, so x,y never leaves the footprint and the layers
  cannot exit through the walls. They leave only through the top plane z = 20, from j = 46 (angled)
  onward, and layers are fully gone after j = 54. No copy falls below the anchor.
- **Top handling.** The flat top cuts each stacked surface, so the last layer in a column has
  thickness r uniformly distributed in (0, h]. Only 41 to 43% of the area has r >= t_min.
  Splitting r with the previous layer fixes about 33 to 38%; the remaining 20 to 24% (r < 0.04) cannot
  satisfy both t_min and h, so the previous layer would exceed h by up to 0.04 mm (20%) or the
  layer must be dropped. Also a 9-layer wedge region at 2.3 mm run per layer (0.2/tan 5 deg).
  This is a toolpath headache (many thin sliver regions) for little benefit.
- **Alternative that works: "fade-to-top".** A linear blend from T to the flat top (Z1 = 20) over
  M layers: angled M = 55, thickness 0.1659 to 0.1977, ratio 1.19; wave M = 53, thickness 0.1806 to
  0.1971, ratio 1.09. No slivers, slope falls linearly to zero at the top, top skin is planar. This is
  `blend_to_neutral` with the zone extending to the part top. It is a one-line implementation change
  (Z1 = top), and keeps the anchor's shape for most of the height.
- Layer counts (angled): continue 55, fade 55; planar-reference 100.

## (c) Slope-limiting sweep (QuickCurve-style, top to bottom)

Algorithm: S'_N = E(T); for k = N-1 down to 0: S'_k = E(min(S_k, S'_{k+1} - t_min)), where
E(s)(p) = min_q s(q) + tan(11.5 deg) |p - q| is the largest function under s with the slope limit
(exact grey-scale erosion with a cone, `scipy.ndimage.grey_erosion`). Grid dx = 0.5 mm (see time below).

| Anchor | N | z0 | slope before | slope after | thickness after | cells with t > h | max |S_N - T| | mean gap | unprintable volume |
|---|---|---|---|---|---|---|---|---|---|
| collision_surface_test V, 20 deg | 46 | 2.80 | 20.00 | 11.50 | 0.1200 to 0.1961 | 0 | 1.605 mm | 0.803 mm | 321 mm3 |
| synthetic V, 14 deg | 32 | 5.00 | 14.00 | 11.50 | 0.1200 to 0.1952 | 0 | 0.459 mm | 0.229 mm | 91.8 mm3 |
| synthetic V, 12 deg | 27 | 5.80 | 12.00 | 11.50 | 0.1200 to 0.1949 | 0 | 0.091 mm | 0.046 mm | 18.2 mm3 |

What the sweep guarantees for the layers below the anchor: every layer slope is at most 11.5 deg
(exactly the limit), thickness is at least t_min (by construction), and in these runs also at most h
(no layer ever exceeded it; not proven in general). What it cannot do: the top layer S'_N is below
the anchor by up to 1.6 mm (20 deg V), so **the anchor cannot be printed** and the surface above
the sweep needs another rule (continue as limited surface, fill, or reject the anchor). The deviation
equals roughly (tan 20 - tan 11.5) x distance from the valley. The limited surface is a cone rising at 11.5 deg from the valley floor, so the gap grows with distance from the valley.
The sweep also leaves S_N != T, which breaks the "land exactly on the anchor" lesson, by design.
A check (S13 `fails everywhere`) should still flag 20 deg as non-printable; the sweep is for anchors
slightly over the limit (up to about 14 deg gives under 0.5 mm deviation).

**Run time.** 449 ms (20 deg) at dx = 0.5, 6.1 s at dx = 0.25, so about dx^-4 growth (footprint radius and
node count both scale); extrapolated about 4 minutes at dx = 0.1. The naive erosion is too slow
for production. A Euclidean distance transform approach (separable lower envelope, O(n) per layer) or
a chamfer would be needed, plus a restriction to cells that violate. Not needed for whole-part anchors.

## (d) Thickness clamp post-pass

| Case | clamped cells (linear) | clamped cells (eased, linear sizing) |
|---|---|---|
| roof | 0 | 21816 to 71710 |
| angled pillar | 0 | 161604 to 623904 |
| wave pillar | 0 | 216980 to 365882 |
| fade-to-top (both pillars) | 0 | not tested |
| sweep outputs (c) | 0 (t >= t_min by construction, t <= h in these runs) | n/a |

A correct per-column interpolation with linear w never needs the clamp. If it is applied to an
eased weight with wrong sizing it would change up to 100 microns per cell and wreck the landing on the anchor
(clamping thickness cumulatively moves S_N off T). So the clamp conflicts with "land exactly"; use it as
an assertion, not a correction, and keep it for partial anchors (2D smoothing) where it is
the only guarantee.

## Recommended defaults

1. **w(k) = k/N (linear)**, with the boundary-aware search for N and z0 (up to a few layers more than
   the closed form). Offer easing only as an experiment; a feasible ease needs 2 to 4 times the layers.
2. **No sweep and no clamp correction for whole-part anchors** whose slope is at most 11.5 deg
   (all three tested). Do check the anchor slope against the limit up front (S13 already flags it) and
   report anchors over the limit as unprintable. A sweep is a later option for anchors up to about 14 deg and
   needs a fast implementation.
3. **After an anchor in a pillar:** `blend_to_neutral` with the mirrored search (or a fade up to the
   top). Treat `continue` as risky: it needs a defined top-skin rule for the 20 to 24% sliver area.
4. Keep the thickness invariant test (t_min <= t <= h) in S15 as an assertion on the per-column result.

## Problems and risks found

- **Pillar sizing is not the PLAN formula.** The angled pillar needs 2 more layers than
  ceil(dT/(h - t_min)); PLAN 2.1's rule `z0 = Tmax - N h` only works when T_max is a boundary
  (roof: 5.0 = 25 h). PLAN text should mention the search. Window width is N(h - t_min) - dT; it is
  at least one layer thick only when N is a bit larger than the minimum.
- **Pillar height is mean 10 mm, z0 = 6.2 and 7.8, so blend zones occupy 3 to 5 mm** of a 20 mm pillar.
  Large anchor relief needs many layers (dT 3.64 mm gives N = 46).
- **Interior curving layers are cheap numerically, but untested physically:** the zone is 14 to 24
  layers where the surface tilts up to 5 to 7.3 deg and nothing prints it yet. Wall following and the
  top-skin print quality are not addressed here.
- **Wave file has only 0.875 mm relief** (z from -0.875 to 0, max slope 7.26 deg), unlike the PLAN text
  of about +-3 mm and "probably too steep". It passes the 11.5 deg limit with margin. Needs a steeper
  test file (or a scaled copy) to exercise the sweep on a real spline.
- **Facet noise.** The rasterised wave comes from a tessellation (0.01 mm deflection); slopes are
  measured on its facets. The real spline slope may differ slightly (7.3 deg stated by the owner).
- **Easing not feasible within the bounds** unless it is partial and costs layers.
- **Sweep limits:** can't land on the anchor, naive version about 4 min at 0.1 mm, and it only
  handles height functions on a grid.
- **Not covered:** partial anchors, horizontal blend field, flow modulation, toolpaths, chord
  subdivision, the thickness measured along the print chord, and the real printed gap (see ArcLayer
  lesson), and the first layer height if it differs from h (z0 >= h was assumed).

## Run time per case (0.1 mm grid)

| Step | Time |
|---|---|
| roof blend (101 x 101 x 11 layers) | 1 ms (sizing and evaluation) |
| pillar blend (201 x 201 x 14 to 24 layers) | 4 to 7 ms (linear), up to 26 ms (93 layers) |
| rasterise STEP triangles to grid | 28 ms (wave, 447 vertices), 372 ms (angled; 2 triangles, first import/OCCT load dominates) |
| tessellate + all (wave) | well under 1 s |
| sweep, dx = 0.5, 46 layers | 449 ms; dx = 0.25: 6.1 s; dx = 0.1: about 4 min (extrapolated) |

The per-column blend itself is far cheaper than STEP loading; the slicer can afford it per slice
change. Layer surfaces were generated one at a time (not stored), so memory is a single grid.
