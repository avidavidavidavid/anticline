# Bambu Lab P1S G-code templates (verbatim reference)

Verbatim copies of Bambu Studio's official P1S 0.4 nozzle templates, saved for adapting later. Each `.gcode` file is the JSON string value decoded unchanged (real newlines, LF), nothing trimmed.

- Project: bambulab/BambuStudio, https://github.com/bambulab/BambuStudio
- Tag: `v02.09.02.62` (annotated tag object `655f38a036af1d733697597e7a6b5c66b592a0b1`)
- Commit: `23a33758933e712c6041e1f8f135f7d6b50004aa` (as recorded in `docs/research/bambu-a1-mini.md`; the tag-object SHA above was read from the GitHub refs API, the commit SHA was **not** re-derived in this session)
- Fetched: 2026-12-06 from `https://raw.githubusercontent.com/bambulab/BambuStudio/v02.09.02.62/resources/profiles/BBL/machine/`
- Machine-config chain used for `machine_values.json` (blob SHAs at the tag):

| File | Blob SHA |
|---|---|
| `Bambu Lab P1S 0.4 nozzle.json` | `1b2d359ccf99266441b6dfa50735bf8cde8e3972` |
| `fdm_bbl_3dp_001_common.json` | `7257c1b91928775b3303ad2526a52ef463eefb8c` |
| `fdm_machine_common.json` | `fe3e7090d5dabaa099d3b13620fbd3cd255664a0` |
| `Bambu Lab P1S.json` | `461235d93507371a9aa9e9f66a45c6a18c472345` |

## Files

| Saved file | JSON file | Key | Blob SHA of the JSON file |
|---|---|---|---|
| `machine_start_gcode.gcode` | `resources/profiles/BBL/machine/Bambu Lab P1S 0.4 nozzle template machine_start_gcode.json` | `machine_start_gcode` | `a2e2f7d370c5292fab4ae591e5e858cb6cd18b06` |
| `machine_end_gcode.gcode` | `resources/profiles/BBL/machine/Bambu Lab P1S 0.4 nozzle template machine_end_gcode.json` | `machine_end_gcode` | `1dc913592e0db6d455157d8dcd117f087d06db40` |
| `layer_change_gcode.gcode` | `resources/profiles/BBL/machine/Bambu Lab P1S 0.4 nozzle template layer_change_gcode.json` | `layer_change_gcode` | `5ace00ae02843c2d60bc138dc8119d65552efa05` |
| `change_filament_gcode.gcode` | `resources/profiles/BBL/machine/Bambu Lab P1S 0.4 nozzle template change_filament_gcode.json` | `change_filament_gcode` | `53fa4f73e84c4937abd14619f3e21dab0b326daf` |
| `time_lapse_gcode.gcode` | `resources/profiles/BBL/machine/Bambu Lab P1S 0.4 nozzle template time_lapse_gcode.json` | `time_lapse_gcode` | `1d997609eaeb1dcbb5b491dfdfd3462e0b050ee5` |

## Licence

Copyright the Bambu Studio authors. Bambu Studio is licensed **AGPL-3.0** (`LICENSE` at the tag). These files are reproduced under that licence, unmodified. Anything adapted from them in Anticline must keep this notice, be marked as modified, and be logged in `THIRD_PARTY.md`.

`machine_values.json` holds numeric facts from the profile chain, each with the file it came from. The placeholders (`{...}`, `[...]`) are Bambu Studio template variables and mean nothing to Anticline until mapped.
