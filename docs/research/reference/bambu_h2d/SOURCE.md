# Bambu Lab H2D G-code templates (verbatim reference)

Verbatim copies of Bambu Studio's official H2D 0.4 nozzle templates, saved for adapting later. Each `.gcode` file is the JSON string value decoded unchanged (real newlines, LF), nothing trimmed.

- Project: bambulab/BambuStudio, https://github.com/bambulab/BambuStudio
- Tag: `v02.09.02.62` (annotated tag object `655f38a036af1d733697597e7a6b5c66b592a0b1`)
- Commit: `23a33758933e712c6041e1f8f135f7d6b50004aa` (as recorded in `docs/research/bambu-a1-mini.md`; the tag-object SHA above was read from the GitHub refs API, the commit SHA was **not** re-derived in this session)
- Fetched: 2026-12-06 from `https://raw.githubusercontent.com/bambulab/BambuStudio/v02.09.02.62/resources/profiles/BBL/machine/`
- Machine-config chain used for `machine_values.json` (blob SHAs at the tag):

| File | Blob SHA |
|---|---|
| `Bambu Lab H2D 0.4 nozzle.json` | `dd4b1721b5ccb48d8e62a2b14030c0f780fd4313` |
| `fdm_bbl_3dp_002_common.json` | `b31a895cafa4d432fbc96d7b80f8b1eda8ede80e` |
| `fdm_machine_common.json` | `fe3e7090d5dabaa099d3b13620fbd3cd255664a0` |
| `Bambu Lab H2D.json` | `cf40f5f93de6c30f8c4174c618ddb2cd3c9f45f1` |

## Files

| Saved file | JSON file | Key | Blob SHA of the JSON file |
|---|---|---|---|
| `machine_start_gcode.gcode` | `resources/profiles/BBL/machine/Bambu Lab H2D 0.4 nozzle template machine_start_gcode.json` | `machine_start_gcode` | `1564c95c1871918f298fd129fb15eb7275a7cacb` |
| `machine_end_gcode.gcode` | `resources/profiles/BBL/machine/Bambu Lab H2D 0.4 nozzle template machine_end_gcode.json` | `machine_end_gcode` | `f191f9ea484f50e0d0be514373316e6fe56a28be` |
| `layer_change_gcode.gcode` | `resources/profiles/BBL/machine/Bambu Lab H2D 0.4 nozzle template layer_change_gcode.json` | `layer_change_gcode` | `7916a42ad99fb662efc9dca5936113853d400510` |
| `change_filament_gcode.gcode` | `resources/profiles/BBL/machine/Bambu Lab H2D 0.4 nozzle template change_filament_gcode.json` | `change_filament_gcode` | `b095e721c959af24f98f1a68d111f1f13b2d0137` |
| `time_lapse_gcode.gcode` | `resources/profiles/BBL/machine/Bambu Lab H2D 0.4 nozzle template time_lapse_gcode.json` | `time_lapse_gcode` | `90677f2b84dc3c8d904a58ec9a1ead0b0eacb39f` |
| `wrapping_detection_gcode.gcode` | `resources/profiles/BBL/machine/Bambu Lab H2D 0.4 nozzle template wrapping_detection_gcode.json` | `wrapping_detection_gcode` | `5d4236446158a4a97239aaa4c63a4f585071bd81` |

## Licence

Copyright the Bambu Studio authors. Bambu Studio is licensed **AGPL-3.0** (`LICENSE` at the tag). These files are reproduced under that licence, unmodified. Anything adapted from them in Anticline must keep this notice, be marked as modified, and be logged in `THIRD_PARTY.md`.

`machine_values.json` holds numeric facts from the profile chain, each with the file it came from. The placeholders (`{...}`, `[...]`) are Bambu Studio template variables and mean nothing to Anticline until mapped.
