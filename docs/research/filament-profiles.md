# Filament profile sources, batch 1

Purpose: record where each number in `spikes/filament_profiles/*.json` came from, so the owner can review before anything ships. Written 2026-12-12. Nothing here is committed or installed.

Method: for temperatures and density I preferred the manufacturer data sheet; for flow, volumetric speed, fan and layer times I took the slicer system profile (numbers only, AGPL-3.0, no files copied). Profiles prefer A1 mini (`A1M`) variants, 0.4 mm nozzle, textured PEI. Bambu/Orca profiles were resolved through their `inherits` chain down to `fdm_filament_common`. Chamber temperature is omitted everywhere (no source). `filament_diameter_mm` is 1.75 for all (all slicer profiles).

## Table

Tags are defined under Sources. "Slicer" means the resolved Orca BBL profile named in the row.

| Preset | Temps (nozzle / bed) | Density | Flow, vol. speed, fan, layer times | Conflicts and unverified |
|---|---|---|---|---|
| Generic PLA+ | 220 / 65 C: [eSUN-TDS] 190-220 / 60-80, [Orca-A1M] eSUN PLA+ | 1.25 [eSUN-TDS] | 0.98, 16 mm3/s, fan 60-80 %, off 1 layer, 80 s / 8 s / 20 mm/s: [Orca-A1M] eSUN PLA+ | No true "generic PLA+" exists upstream; this clones eSUN PLA+. |
| Generic PETG | 255 / 70 C: [Orca-A1M] Generic PETG | 1.27 [Orca-A1M] | 0.95, 8 mm3/s, fan 40-90 %, off 3, 30 / 12 / 20: [Orca-A1M] | 255 C is hot next to Prusament PETG 250 +-10 C [Prusa-PETG]; kept slicer value. No data sheet for a generic. Density unverified. |
| Generic ABS | 260 / 100 C: [eSUN-TDS] 220-260 / 90-110 | 1.04 [eSUN-TDS] | 0.95, 15 mm3/s, fan 10-20 %, off 3, 30 / 3 / 20: [Orca-A1] Generic ABS | Orca A1 uses 270/260 C; I used 260 to stay in the data-sheet range. |
| Generic TPU 95A | 230 / 30 C: [Orca-A1M] Bambu TPU 95A | 1.22 [Orca-A1M] | 1.0, 3.6 mm3/s, fan 100 %, off 1, 100 / 8 / 10: [Orca-A1M] | Bambu TPU for AMS TDS [Bambu-TPU] says 220-240 C, bed 30-35 C, 1.26 g/cm3 (a different, softer-spec product). Density for 95A **unverified**. Orca Generic TPU: 240 C, 3.2 mm3/s, 1.24. |
| Generic PLA-CF | 220 / 65 C: [Orca-A1M] Generic PLA-CF | 1.24 [Orca-A1M] | 0.95, 12 mm3/s, fan 60-80 %, off 1, 80 / 8 / 20: [Orca-A1M] | Bambu PLA-CF TDS V3 [Bambu-PLACF] density 1.22; nozzle range **unverified** (PDF text garbled, test used 230 C). |
| Generic PETG-CF | 255 / 70 C: [Orca-A1] Generic PETG-CF; TDS range 240-270 [Bambu-PETGCF] | 1.25 [Bambu-PETGCF], same in slicer | 0.95, 8 mm3/s, fan 5-40 %, off 3, 30 / 6 / 10: [Orca-A1] | Bambu PETG-CF slicer profile uses 9 mm3/s and fan 0-30 %. |
| Generic PA6-CF | 275 / 100 C: [Orca-A1] Bambu PA6-CF | 1.09 [Bambu-PA6CF-retail] | 0.96, 8 mm3/s, fan 10-30 %, off 3, 5 / 2 / 20: [Orca-A1] | No generic PA6-CF upstream. Orca Generic PA-CF is 290 C, flow 1.0, 1.04 g/cm3. Slicer density 1.10 vs 1.09 retail (secondary copies of the Bambu TDS, official PDF **not read**). |
| Generic PC | 280 / 100 C: [Bambu-PC-TDS] 260-280, [Orca-A1] Generic PC 280/270 | 1.20 [Bambu-PC-TDS] | 0.94, 16 mm3/s, fan 10-20 %, off 3, 30 / 2 / 20: [Orca-A1] | Orca generic density is 1.04; Bambu PC TDS (secondary copy, V2) says 1.20; data sheet preferred. Bed: TDS 90-110 C (with glue), Orca base 110 C, A1 100 C. |
| Bambu PLA Basic | 220 / 65 C: [Bambu-PLA-TDS] 190-230 C nozzle, [Orca-A1M] textured bed 65 | 1.24 [Bambu-PLA-TDS] | 0.98, 21 mm3/s, fan 60-80 %, off 1, 80 / 6 / 20: [Orca-A1M] | Slicer density 1.26 vs TDS 1.24 (TDS used). TDS bed 35-45 C is for the cool plate with glue; the textured-plate 65 C is from Bambu's own profile. |
| Polymaker PolyLite PLA | 220 / 60 C: [Poly-TDS] 190-230 / 25-60 | 1.17 [Poly-TDS] | 0.95, 15 mm3/s, fan 60-80 %, off 1, 80 / 8 / 20: [Orca-A1M] PolyLite PLA | Slicer density 1.24 and bed 65 C vs TDS 1.17 and max 60 C (TDS used). Read from Polymaker's wiki mirror, not the PDF. 1.17 looks low for PLA; **flag for the owner**. |
| Prusament PETG | 250 / 80 C: [Prusa-PETG] 250 +-10 / 80 +-10 | 1.27 [Orca-Prusa] | 0.95, 10 mm3/s, fan 40-90 %, off 3, 30 / 8 / 10: [Orca-Prusa] @MK4 | Density **unverified** against the Prusament TDS (not reachable). Product page says fan 50 %. Orca @CORE One (enclosed): 250 C, bed 85, flow 1.0, 12 mm3/s, chamber 35. Orca Prusa profiles set no textured-plate bed temperature, so 80 C (smooth-sheet value, TDS centre) was used. |
| eSUN PLA+ | 220 / 65 C: [eSUN-TDS] 190-220 / 60-80, [Orca-A1M] | 1.25 [eSUN-TDS] | 0.98, 16 mm3/s, fan 60-80 %, off 1, 80 / 8 / 20: [Orca-A1M] eSUN PLA+ | eSUN datasheet is a 2019 multi-product table; web copies show 1.23-1.24 and 205-225 C. Orca A1 (not A1M) profile uses bed 65 too. |

## Notes for the owner
- **Engineering filaments (PA6-CF, PC, PETG-CF, PLA-CF)**: need a hardened-steel nozzle (carbon fibre wears brass); PA and PC need drying (PA6-CF 80 C 8-12 h, PC 80 C 8 h per Bambu store pages) and print best in a heated chamber. The A1 mini is open frame, so expect warping; the Qidi Plus 4 chamber fits better. No `chamber_temp_c` was set because no source gave one; add it per printer.
- **TPU 95A**: print slowly (3.6 mm3/s is about 15 mm/s at 0.2 mm x 0.4 mm lines), fan on; it needs an extruder with a short, well-supported filament path, so it may not suit every extruder (general knowledge, not from a cited source).
- **PETG**: it can bond very strongly to PEI; Prusa advises against isopropyl cleaning for this reason [Prusa-PETG].
- **ABS/PC**: draughts cause cracking; an enclosure matters more than bed temperature.
- **Filament density** drives mass/cost estimates only, so conflicts there are low risk; temperatures and volumetric speed matter for print quality.
- All numbers are slicer starting points for 0.4 mm nozzles, not tuned for Anticline; nothing was test-printed.
- Bambu/Orca profiles are shared by many printers; A1M variants were used when they exist, A1 otherwise.

## Sources
Orca commit `f147b6f76ee56e0c25b7fbc45011ee7ff02c42d5` (repo now at https://github.com/OrcaSlicer/OrcaSlicer; formerly SoftFever/OrcaSlicer; the main branch head on 2026-12-12). Raw path pattern: `https://raw.githubusercontent.com/OrcaSlicer/OrcaSlicer/f147b6f76ee56e0c25b7fbc45011ee7ff02c42d5/resources/profiles/BBL/filament/<name>.json` (Bambu/Orca; chain through `<name> @base`, `fdm_filament_*`, `fdm_filament_common`).

- [Orca-A1M] `resources/profiles/BBL/filament/` files: `eSUN PLA+ @BBL A1M`, `Generic PETG @BBL A1M`, `Generic TPU @BBL A1M` (not used) / `Bambu TPU 95A @BBL A1M`, `Generic PLA-CF @BBL A1M`, `Bambu PLA Basic @BBL A1M`, `PolyLite PLA @BBL A1M`.
- [Orca-A1] same directory: `Generic ABS @BBL A1`, `Generic PETG-CF @BBL A1`, `Bambu PA6-CF @BBL A1`, `Generic PC @BBL A1`.
- [Orca-Prusa] `resources/profiles/Prusa/filament/Prusament PETG @MK4.json` and `... @CORE One.json` at the same Orca commit (Orca's converted Prusa profiles, not PrusaSlicer's own repo).
- [eSUN-TDS] eSUN 3D Printing Material Datasheet (2019): https://cdn.shopify.com/s/files/1/1745/6181/files/eSUN_3D_Printing_Filament_Datasheet.pdf
- [Bambu-PLA-TDS] Bambu PLA Basic TDS: https://cdn.shopify.com/s/files/1/0380/5149/files/Bambu_PLA_Basic_Technical_Data_Sheet.pdf (read 2026-12-12)
- [Bambu-PLACF] https://cdn.shopify.com/s/files/1/0584/7236/6216/files/Bambu_PLA-CF_Technical_Data_Sheet_V3.pdf
- [Bambu-PETGCF] https://cdn.shopify.com/s/files/1/0380/5149/files/Bambu_PETG-CF_Technical_Data_Sheet.pdf
- [Bambu-TPU] Bambu TPU for AMS TDS: https://cdn.shopify.com/s/files/1/1339/4265/files/Bambu_TPU_for_AMS_Technical_Data_Sheet.pdf
- [Bambu-PC-TDS] Bambu PC TDS V2 (third-party copy): https://www.additive-x.com/shop/mpattachments/file/viewonline/id/591/product_id/2340
- [Bambu-PA6CF-retail] retailer/store pages quoting the Bambu data (secondary): https://www.matterhackers.com/store/l/bambu-lab-pa6-cf-filament/sk/MHUAEMPV and https://simplyprint.io/filaments/bambu-lab/pa6-cf
- [Poly-TDS] Polymaker PolyLite PLA TDS (wiki mirror): https://wiki.polymaker.com/polymaker-products/more-about-our-products/documents/technical-data-sheets/pla/polylite-tm-pla
- [Prusa-PETG] https://prusament.com/materials/prusament-petg/ (read 2026-12-12)

Not used: Bambu Studio and PrusaSlicer repos (Orca mirrors the Bambu and Prusa vendor profiles; pinned PrusaSlicer head was a765244dc9b but its profiles were not read).
