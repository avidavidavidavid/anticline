# ADR-0008: Configuration schema — system config + per-machine configs

**Status:** Accepted, 2026-12-05 (owner, at the start of S4 implementation).

## Context
- Anticline will eventually know several machines: more printers, multiple toolheads, and direct printer control.
- Configuration should say *what exists*, separately from what to do with it, implemented as a thin MVP subset now, so later direct-control work doesn't need a schema rewrite.

*Edited 2026-12-19: references to a private, unrelated codebase were removed from this record. The decision is unchanged.*

## Decision
Two levels of typed JSON configuration, validated with msgspec:

1. **`anticline_config.json`: the system level.** It lists:
   - every machine Anticline knows, by reference to its machine config
   - the **connection** to each machine (type, parameters, and a *reference* to a credential in the OS store, never the secret)

   MVP: one machine (the A1 mini) with a connection of type `file_export`, since output is a G-code file.

2. **`machine_configs/<machine_id>.json`: what one machine physically is.** Capabilities and fixed settings, not user process presets:
   - `kinematics`: type (bed-slinger, CoreXY, multi-axis, robot), frame per ADR-0004
   - `actuators`/`axes`: travel extents, max velocity and acceleration, homing; rotary axes with their pivot (reserved)
   - `io`: limit switches, endstops, probes (MVP: a declarative list, no behaviour)
   - `toolheads`: named devices with a typed `type` (`extruder` now; `spindle`, `laser`, `camera` reserved), type-specific parameters, mount pose, and a clearance-geometry reference (S6)
   - `build_volume`, `keepouts`, and `post_processor` (dialect plus start/end templates)

**Schema rules:**
- Every file carries `schema_version`, with explicit migration functions between versions.
- `type` + `params` pairs are **msgspec tagged unions**: the `type` value selects a typed parameter struct, never an opaque dict.
- Validation is strict. Every error is reported with its JSON path (for example `$.toolheads.T0.nozzle_diameter_mm`). Cross-references (machine ids, toolhead names) are checked at load time.
- Units are fixed by convention (mm, s, °C, degrees in files) and appear in field names where they could be ambiguous. Keys are snake_case.
- Unknown keys are rejected, except under an `extensions` object, which is preserved and ignored. Reserved sections can therefore arrive later without breaking old files.
- Runtime state (calibration results) goes in separate generated files, never back into the user-edited config.
- Simulation and dry-run are an explicit mode, not a driver-name convention.

**Process and material settings stay in presets** (printer → filament → process → object layering, S4), not in machine configs. Built-in configs ship with the app. User copies live in `%APPDATA%\Anticline\` (`machine_configs/`, `presets/`).

**Not in the MVP:** other device classes are reserved only, under `extensions`.

## Implementation notes (S4, 2026-12-05)
Clarifications made while implementing; the decision above is unchanged.
- **Tagged unions put `type` beside the fields**, msgspec's native form: `{"type": "extruder", "nozzle_diameter_mm": 0.4, ...}`, not a nested `params` object. The `type` value still selects a typed struct; nothing is an opaque dict.
- **Named items are lists with a `name`/`id` field**, not dicts. msgspec reports list indices in error paths but hides dict keys, so errors read `$.toolheads[0].nozzle_diameter_mm` (the example above with `T0` would show as `$.toolheads[...]`).
- **Single-member unions:** while a union has one member (toolheads: `extruder`; connections: `file_export`), msgspec accepts a missing `type`. Adding a second member makes `type` mandatory, so that change must bump `schema_version` and migrate files that omit it.
- **Lists load as tuples**, so a loaded config is immutable and hashable.
- File names: the built-in A1 mini is `machine_configs/bambu_a1_mini.json` (machine-config id `bambu_a1_mini`); its system-config entry id is `a1_mini`.

## Alternatives considered
- **A single flat printer profile (Orca/Bambu style):** simple, but it can't describe multi-machine cells or multiple toolhead types without a later breaking change.

## Consequences
- S4 implements the two schemas, their validator and the A1 mini's built-in configs. The UI's printer dropdown reads from `anticline_config.json`.
- Multi-toolhead and multi-machine support become additive changes later.
- There's a little more structure up front than a slicer strictly needs, a cost the owner has accepted.
