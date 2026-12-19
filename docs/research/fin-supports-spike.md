# Spike: fin supports (ADR-0018)

Code: `spikes/fin_supports/` (throwaway; README has a hand-run checklist). Output: `out/spikes/fin_supports/` (tables, `layout_*.svg`). Measured 2026-12-12 on the A1 mini defaults (h = 0.2 mm). R = wave reach 5.0 mm less 20 % = 4.0 mm; fin 0.8 mm; bead 0.4 mm. Items marked **guess** are not measured.

## Summary
1. **Layout:** parallel fins with the outermost fin at the free edge (a2) is the shortest full-coverage layout on all three shapes (156 / 120 / 76 mm on rect / L / island) and meets every free corner. Skeleton, perimeter rib and corner fins need 1.3 to 2.0x the length once patched to full coverage. A crossed grid costs 1.6x (rect) for stiffness only.
2. **Waves from fin tops:** with `below` = supported footprint + fin tops, `wave_band` leaves **0.00 mm2** fallback for every strategy on every shape (the island 400 mm2 and the rect 995 mm2 are all fallback without fins). No `wave_band` change is needed to get this.
3. **Real reach:** waves reach about **5.13 mm from a fin's edge** (14 rings x 0.35 + half a bead), so 0.8 mm fins fail only above about **11.06 mm** centre spacing (measured: gap 0.94 mm at s = 12, none at 11). R = 4 (s = 8) leaves 28 % slack on spacing. The "20 % margin" is a quality choice, not a coverage need (guess: shrink it after the print).
4. **Pipeline:** the fin solid cut with the part's own layers works flat and on `angled_surface` (58 layers, 38 curved; 0.8 s). Zero overlap with the part on every layer. Zero gap holds (0 empty layers, 0.000 mm) if the XY distance on the top layer is 0; with the default 0.2 mm XY distance the curved case loses one layer (0.19 mm) in columns near where the field crosses the underside.
5. **Printing:** `support_fill` prints nothing for a 0.4 mm fin and one closed 2-bead loop (40.0 mm for a 20 mm fin) for 0.8 mm. **Recommend 2 beads as a closed loop via `support_fill` (no new code), and a small open-path (serpentine) emitter only for 1 and 3 beads.**
6. **Slenderness:** a free 0.8 mm fin stands to H = 16 mm (H/t 20); 20 and 40 mm fins at 0.8 mm need T ribs at the ends (H/t 25) or ends plus "+" every H/2 (H/t 50). Rib rule is a guess.

## 1. Layout strategies (R = 4.0)
Coverage = max Euclidean distance from any overhang point to a fin centre line or the supported edge, plus exact uncovered area (Region offset by R). `raw` is the strategy alone; `+fill` adds x-parallel fins through the farthest uncovered point until maxd <= R (needed for a fair length). Corners = free convex corners with a fin centre line within 1.0 mm. Crossings = fin x fin crossings.

| Shape | Strategy | raw: len mm, maxd, uncov mm2 | +fill: fins, len mm, maxd | corners met | notes |
|---|---|---|---|---|---|
| rect 40x30 (edge on a 40 mm side) | a1 parallel, tiled | 156, 3.62, 0.0 | 4, 156 | 0/2 (3.3 mm off) | covered with no fill |
| | **a2 parallel, edge-aligned** | 156, 3.65, 0.0 | 4, 156 | **2/2** | best |
| | b skeleton | 64, 13.97, 601 | 128 pieces, 260 | 2/2 | skeleton = a Y; far too sparse |
| | c rib R inset + inner | 75, 12.88, 439 | 5, 231 | 2/2 | rib is 3 sides |
| | d corner bisectors (2R long) | 16, 15.88, 884 | 7, 211 | 2/2 | |
| | e crossed (cross at 4R) | 243, 3.62, 0.0 | 7, 243, 12 crossings | 0/2 | the "+" version of a1 |
| L (40x30, notch 25x18) | a1 | 81, 4.64, 16.6 | 5, 120 | 1/3 | misses a 0.75 mm strip in the short arm |
| | **a2** | 81, 4.52, 14.5 | 5, 120 | **3/3** | |
| | b / c / d / e | 58 / 75 / 24 / 132 | 178 / 167 / 158 / 171 | 3/3, 3/3, 3/3, 1/3 | |
| island 20x20 (fins only) | a1 | 57, 3.31, 0.0 | 3, 57 | 0/4 | |
| | **a2** | 76, 3.19, 0.0 | 4, 76 | **4/4** | one more fin than a1 |
| | b / c / d / e | 53 / 48 / 32 / 95 | 148 / 105 / 127 / 95 | 4/4, 4/4, 4/4, 0/4 | |

- Fins run through every convex free corner only for b, c, d (by construction) and a2 (corner within 0.7 mm). a1 leaves the corner 3.3 mm from a fin, covered by waves but not "met".
- The skeleton is the wrong tool: it is set by the overhang's width, not by the reach. Raw coverage is poor and the fill ends up bigger than parallel fins (rect 260 vs 156 mm).
- The perimeter rib spends 75 mm on the edge before the inner fins; worth it only if a rib is wanted anyway for edge quality. Corner fins alone leave the middle open.
- Inside corner (L): waves are clipped to the outline and grow around it; Euclidean coverage (which ignores that) and `wave_band` agree (0 fallback).
- Picture: `layout_<shape>_R4.0.svg` (black = fins at true 0.8 mm, green = supported edge, red dots = uncovered samples; 12 panels per shape).
- Limits: Euclidean distance, not geodesic; the fill is greedy, not optimal; fins clipped 0.45 mm inside the overhang outline.

## 2. Waves seeded from fin tops
`wave_band(overhang, below = S + fin tops, outline)`; overhang = outline - S grown 0.2 mm (as `_plan_waves`); fin tops = centre lines buffered to 0.8 mm. Fallback mm2 (all strategies after fill): rect 0.00, L 0.00, island 0.00; without fins rect 994.80 (of 1192), L 544.80 (of 742), island 400.00 (of 400, `below` empty).
- Calls take 6 to 15 ms; ring count 39 to 145; rings total 1.4 to 3.6 m (that is a solid monolayer: 0.35 mm spacing).
- Layouts at 0 to 40 % margin (R 5.0 to 3.0) and even -20 % (R 6.0) all give 0 fallback, except L corner fins at -20 % (21 mm2). So the margin buys nothing for coverage; the wave limit only bites when the span is cut: with span 3.0 the rect a2 layout leaves 97.7 mm2, at 3.5 it is 0 (worst point 3.65 mm, effective reach 3.5 + 0.23).
- **No change to `wave_band` is needed.** Ring 0 sits on the fin's edges (two beads along each fin top), and rings from neighbouring fins merge where fronts meet.
- Planner-side needs: pass `below = outlines[i-1] union support_layer[i-1].area`; plan waves after supports (today `_plan_waves` runs first, `waves.py` is flat-only); fin top must be at layer i-1, which zero gap gives. Possible tidy: a `seeds=` argument instead of widening `below`, so the fallback and ring-0 rules can tell fin from part (guess: not needed).

## 3. Fin solid through the real pipeline
Fin solid = centre lines buffered 0.4, extruded to the part's top, minus the part grown by 0.2 mm (Minkowski disc). Cut with `planner._plan_field_supports` (grid builder monkeypatched in the spike only); `support_z_gap_mm` 0, interface layers 0. Part: 5 mm overhang strip (arm x 85..95, y 92.5..97.5, underside z 5.0). a2 fins: R 4.0 gives one fin at y = 96.98 (volume 37.8 mm3); R 1.6 gives two (y = 93.85, 96.98; 75.6 mm3), which lets the test show two fins.

| Case | layers (curved) | fin layers | overlap with part | empty layers between fin top and part | z gap fin top to part bottom |
|---|---|---|---|---|---|
| flat, xy 0.2 | 50 (0) | 0..24 | 0.0000 mm2 | 0 | 0.000 |
| angled_surface z = 6, xy 0.2, R 4 | 58 (38) | 0..25 | 0.0000 | 1 | 0.190 |
| same, R 1.6 | 58 (38) | 0..25 | 0.0000 | 0 or 1 | 0.000 to 0.190 |
| angled_surface z = 6, **xy 0.0**, R 1.6 | 58 (38) | 0..26 | 0.0000 | **0** | **0.000** |

- Per-layer fin area is constant (7.56 mm2 per fin) up to the last layers; the top layer is partial where the tilted field crosses the flat underside (12.17 of 15.12 mm2; layer 26 has a 0.16 mm2 sliver to drop).
- Cause of the lost layer: `layers_from_cuts` removes the part's outline grown by the XY distance on the *same* layer, and on a tilted field the two surfaces cross inside the fin footprint. Zero gap on a curved field therefore means XY distance 0 for the fin's top layer (or a rule "no XY distance against the layer just above"). With xy 0 the fin never overlaps the part (0.0000).
- Cost: 0.8 s per curved slice call here, similar to grid.

## 4. Printing a fin layer
Fin 20 mm long, bead 0.4 mm. `support_fill` (hollow or grid+wall, loops 1 or 2):

| t mm | polylines, path mm | covered by beads |
|---|---|---|
| 0.4 | 0 (nothing printed) | 0.00 |
| 0.6 | 1 loop, 39.6 | 0.99 |
| 0.8 | 1 closed loop, 40.0 | 1.00 |
| 1.2 | 1 loop, 40.8 (hollow, middle 0.4 mm empty); grid+wall loops 1: 11 pieces | 0.68 to 0.73 |
| 1.6 | hollow 1 loop 41.6 (0.52); 2 loops 80.0 (1.00) | |

Serpentine open path (n beads joined by U-turns, one polyline): 1 bead 19.6 mm, 2 beads 39.6, 3 beads 59.6; coverage 0.99 each.
- **1 bead:** needs a dedicated emitter (one start and stop per layer; `support_fill` cannot, the loop collapses). Its stop/start sits at a fin end: alternate the end every layer.
- **2 beads:** a closed loop from `support_fill` is equal in path length (40.0 vs 39.6) with one seam; the loop closes the far end (a 0.4 mm cross bead) so the end is stronger. Keep it as is.
- **3 beads:** hollow leaves a 0.4 mm slot; use the serpentine (or loops = 2 with the loop-offset rule, which needs t >= 1.6).
- **Recommendation:** default 2 beads / closed loop (zero new code); write the open-path emitter (about 20 lines, `open_path` in `print_fin.py`) for 1 and 3 beads and for perforated tops. Not measured: print time, seam quality, retraction need (guess).

## 5. Slenderness
Rule (prior art): free fin up to H/t about 20. Deflection d = 4 F H^3 / (E W t^3) with F = 0.5 N, E = 2000 MPa, W = 20 mm (**guesses**).

| H mm | t 0.4 | t 0.8 | t 1.2 |
|---|---|---|---|
| 10 | 25, I, 0.78 mm | 12.5, free, 0.10 | 8.3, free, 0.03 |
| 20 | 50, I+"+", 6.3 | 25, I, 0.78 | 16.7, free, 0.23 |
| 40 | 100, I+"+", 50 | 50, I+"+", 6.3 | 33, I, 1.85 |

Each cell: H/t, rib type, deflection. Rib rule (**guess**): H/t <= 20 free; 20 to 40 T at both ends (I, rib length H/4); above 40 also "+" crossings every H/2 (one on a 20 mm long fin at H = 20 and 40). Max free height: 8 / 16 / 24 mm for 0.4 / 0.8 / 1.2. The deflection criterion is stricter than H/t for thin fins (0.4 mm, 10 mm: 0.78 mm) and looser for thick ones.

## What the planner and `waves.py` would need
- `support_pattern = fin`: a builder beside `grid_support_solid` that takes the overhang footprint (union of `overhang_triangles` projected) and the supported edges (where footprint meets the part below), lays out a2 fins at spacing <= 2R, and returns a `SupportSolid` (fin solid as in section 3). Edge detection: footprint boundary shared with the part's section just below.
- Overhang shape per layer is 3D: the underside height varies; the spike used a single flat underside. Under sloped faces fins have to be per-face (guess: layout per connected overhang region, fins pass through the field cut).
- `layers_from_cuts`: allow XY distance 0 on the top layer for fins; drop slivers under about 0.3 mm2.
- Fin printing: closed loop via `support_fill` (2 beads); open-path emitter for other widths. No interface layers.
- Waves: `below` gets `union(part below, fin top layer)`; wave planning after support planning; `waves.py` itself unchanged. Waves on curved layers remain flat-only (ADR-0014).
- Stiffeners and base (T ribs, brim) are not built here.

## Proposed coupon variant matrix
Test overhang: 40 x 30 mm flat underside at 15 mm above the bed (the existing 15 mm wave overhang models) supported along one 40 mm edge; fins stand on the bed. One overhang per variant, side by side, interleaved by layer.

| # | Layout | Fin t | R (spacing) | Top gap | Question answered |
|---|---|---|---|---|---|
| V1 | a2 parallel | 0.8 (loop) | 4.0 (8) | 0 | baseline |
| V2 | a2 parallel | 0.8 | 5.0 (10) | 0 | does waves' 5.13 reach hold on PLA (margin 0 %) |
| V3 | a2 parallel | 0.8 | 3.0 (6) | 0 | cost of a big margin: lost quality? |
| V4 | a2 parallel | 0.4 (open path) | 4.0 | 0 | 1 bead fin viable? |
| V5 | a2 parallel | 1.2 (serpentine) | 4.0 | 0 | 3 beads: easier to break or stronger? |
| V6 | c rib + inner | 0.8 | 4.0 | 0 | rib at the free edge: edge quality |
| V7 | e crossed (T/+ at 4R) | 0.8 | 4.0 | 0 | stiffeners at H = 15 mm (H/t 19, borderline free) |
| V8 | a2 parallel | 0.8 | 4.0 | 0.1 mm (1 layer = 0.2 if field-counted) | zero vs gap: fused or loose (guess) |

Control: the existing grid support on the same overhang. Measure: underside finish, break-off force by feel, fin tipping (a taller V1 at 30 mm is a good H/t = 37 check, guess), print time and filament.

## Limits
Euclidean layout metric; polygonal overhangs only; one flat underside through the real pipeline; no G-code, collision gate or print; wave-reach figures are from the planner's own rings, not printed PLA; patent items in ADR-0018 untouched.
