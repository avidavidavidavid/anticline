# Class diagram

**Purpose:** the shape of Anticline's main types and how they relate. **Implemented** shows what exists in `src/anticline` today. **Planned** is the target domain model from PLAN §4. Update this file in the same commit series as any class or interface change ([documentation conventions](../conventions/documentation.md)).

> **Stale as of 2026-12-08.** This file was last updated in `f44d863` (2026-12-05, S7–S10-lite). Since then the non-planar field (S12–S21), heightfield collision, the CLI and the shared pipeline landed, so the diagrams below cover only settings, machine, the planar S7/S9/S10-lite types and the project file. The current module map is in [overview.md](overview.md) and feature status in [FEATURES.md](../FEATURES.md). A full refresh is queued; `git log -- docs/architecture/class-diagram.md` shows this file's own history.

## Implemented

### `anticline.settings` (S4)
Built-in settings are Python definitions; presets are JSON files layered over them. See the module docstrings for the rules.

```mermaid
classDiagram
    direction LR

    class SettingDef {
        <<frozen dataclass>>
        +str key
        +str label
        +str help
        +Group group
        +Scope scope
        +SettingValue default
        +str unit
        +float|None minimum, maximum
        +tuple~str~ choices
        +tuple~str~ choice_labels
        +bool quick_access
        +value_type
        +label_for(choice) str
        +coerce(value, json_path) SettingValue
    }
    class Catalog {
        <<Mapping[str, SettingDef]>>
        +in_scope(Scope)
        +groups(keys)
        +defaults()
        +default_pins()
        +search(query)
    }
    class Preset {
        <<msgspec.Struct, frozen>>
        +int schema_version
        +str name
        +LayerKind kind
        +str|None inherits
        +dict values
        +dict extensions
    }
    class ResolvedSettings {
        <<frozen dataclass>>
        +Mapping values
        +Mapping sources  (key -> LayerKind or None)
        +Mapping history  (key -> (kind, value) bottom-up)
        +is_overridden(key) bool
        +value_below(key, kind) SettingValue
    }
    class Scope {
        <<StrEnum>>
        machine
        filament
        process
    }
    class LayerKind {
        <<StrEnum>>
        machine
        filament
        process
        project
        object
    }

    Catalog "1" o-- "*" SettingDef : BUILTIN_CATALOG
    SettingDef --> Scope
    Preset --> LayerKind
    LayerKind ..> Scope : ALLOWED_SCOPES
    Preset ..> Catalog : validate_preset
    ResolvedSettings ..> Preset : resolve(catalog, layers)
```

Provenance is keyed by `LayerKind`, not preset name (names can collide; kinds are unique per stack). `value_below` gives the per-setting reset target.

Step 4 adds `PresetLibrary` (frozen snapshot: built-in + user presets by kind, `flattened`, `errors`), `SettingsSession` (mutable UI model: selected preset per kind plus unsaved edits; `value`, `preset_value`, `is_modified`, `set_value`, `reset`, `as_preset`) and `UserPrefs` (msgspec: `pinned`, `advanced`, `presets`).

Functions: `validate_values`, `validate_preset`, `flatten` (expands `inherits`), `resolve` (built-in → machine → filament → process → project → object), and in `settings.files`: `decode_preset` / `encode_preset` / `load_preset` / `save_preset` (size-capped and bounded reads, depth-safe, strict, atomic writes; wrong value types are reported as `$.values.<key>`).

### `anticline.machine` (S4, ADR-0008)
`anticline_config.json` lists machine instances; each points at a `machine_configs/<id>.json`. All structs are frozen msgspec Structs that reject unknown fields; named items are JSON lists loaded as tuples (error paths show indices; configs are immutable), and tagged unions carry `type` beside their fields.

```mermaid
classDiagram
    direction LR
    class SystemConfig {
        +int schema_version
        +tuple~MachineEntry~ machines
        +str|None default_machine
        +dict extensions
    }
    class MachineEntry {
        +str id
        +str machine_config
        +str name
        +Connection connection
    }
    class FileExportConnection {
        <<type = file_export>>
        +str|None default_dir
    }
    class MachineConfig {
        +int schema_version
        +str id
        +str name
        +Kinematics kinematics
        +BuildVolume build_volume
        +HeatedBed bed
        +tuple~Axis~ axes
        +tuple~Toolhead~ toolheads
        +LayerHeightLimits layer_height
        +tuple~Plate~ plates
        +tuple~KeepOut~ keepouts
        +tuple~IoPoint~ io
        +PostProcessorSpec post_processor
        +dict extensions
    }
    class ExtruderToolhead {
        <<type = extruder>>
        +str name
        +float nozzle_diameter_mm
        +float nozzle_height_mm
        +float max_nozzle_temp_c
        +Clearance clearance
        +tuple offset_mm
        +tuple~HeadPart~ shape
    }
    class HeadPart {
        +str name
        +tuple points_mm
    }
    class MachineLibrary {
        +Mapping configs
        +Mapping sources
        +tuple errors
    }
    SystemConfig "1" o-- "*" MachineEntry
    MachineEntry --> FileExportConnection
    MachineEntry ..> MachineConfig : machine_config id
    MachineConfig "1" o-- "*" ExtruderToolhead
    ExtruderToolhead "1" o-- "*" HeadPart
    MachineLibrary "1" o-- "*" MachineConfig
```

Functions (`machine.configfile`): `decode_machine_config`, `load_machine_config`, `builtin_machine_configs`, `load_machine_library` (built-ins plus user copies; bad user files reported, not fatal), `decode_system_config`, `load_system_config`, `builtin_system_config`, `default_machine_id`, `entry_for`, `machine_for`. Shared file safety lives in `core.jsonfile` (`JsonFileError`, `decode_json`, `read_bounded`, `write_atomic`, `encode_pretty`).

### `anticline.slicing`, `toolpath`, `post` (S7, S9, S10-lite)
The planar slicing pipeline. `slice_plate` turns a `Plate` into one `Toolpath`; `generate_gcode` turns that into text; `read_gcode` goes back. See the [overview](overview.md#the-pipeline-as-it-runs-today) for the flow and the module docstrings for the rules (row conventions are in `toolpath/ir.py`).

```mermaid
classDiagram
    direction LR

    class Layer {
        <<frozen dataclass>>
        +int index
        +float top_z
        +float thickness
        +bool planar
        +section_z() float
    }
    class LayerField {
        <<Protocol>>
        +layers(z_top) list~Layer~
    }
    class PlanarField {
        <<frozen dataclass>>
        +float layer_height
        +float first_layer_height
        +layers(z_top) list~Layer~
    }
    class Solid {
        <<frozen dataclass>>
        +from_bodies(bodies) Solid
        +volume float
        +is_empty bool
        +bounds() tuple
        +section(z_mm) Region
    }
    class Region {
        <<frozen dataclass>>
        +Any cross_section
        +empty() Region
        +from_polygons(polygons) Region
        +area float
        +is_empty bool
        +offset(delta_mm) Region
        +simplify(tolerance_mm) Region
        +islands() list~Region~
        +polygons() list~ndarray~
    }
    class Loop {
        <<frozen dataclass>>
        +ndarray points  (k,2 float64)
        +int wall
    }
    class IslandPaths {
        <<frozen dataclass>>
        +list~Loop~ loops
        +ndarray fill  (n,2,2 float64)
    }
    class SliceSettings {
        <<frozen dataclass>>
        +float layer_height_mm
        +float line_width_mm
        +int wall_loops
        +float z_hop_mm
        +from_values(values) SliceSettings
    }
    class SliceResult {
        <<frozen dataclass>>
        +Toolpath toolpath
        +int layer_count
        +float part_volume_mm3
    }
    class Feature {
        <<IntEnum, uint8>>
        TRAVEL
        OUTER_WALL
        INNER_WALL
        SOLID_INFILL
        TOP_SURFACE
        BOTTOM_SURFACE
        SPARSE_INFILL
        BRIDGE
    }
    class Toolpath {
        <<frozen dataclass, read-only arrays>>
        +pos  (N,3 float64)
        +tool_axis  (N,3 float32)
        +width, height, feed  (N float32)
        +feature, tool_id  (N uint8)
        +region_id  (N int32)
        +layer  (N float32)
        +extruding bool array
        +segment_lengths() ndarray
        +segment_volumes() ndarray
        +deposited_volume() float
        +empty() Toolpath
        +concat(parts) Toolpath
    }
    class ToolpathBuilder {
        +position ndarray
        +travel_to(points, feed, layer)
        +extrude(points, width, height, feed, feature, layer)
        +build() Toolpath
    }
    class SafetyReport {
        <<frozen dataclass>>
        +tuple~Violation~ violations
        +int total
        +ok bool
        +summary() str
    }
    class Violation {
        <<frozen dataclass>>
        +int row
        +tuple position
        +str reason
    }
    class PostSettings {
        <<frozen dataclass>>
        +float nozzle_temp_c
        +float bed_temp_c
        +float flow_ratio
        +float retraction_length_mm
        +from_values(values) PostSettings
    }
    class GcodeTemplates {
        <<frozen dataclass>>
        +str start
        +str end
        +str layer_change
        +builtin(machine_id) GcodeTemplates
    }
    class GcodeResult {
        <<frozen dataclass>>
        +str text
        +int layer_count
        +float filament_mm
        +float filament_mm3
        +float filament_g
        +float estimated_time_s
        +float max_z_mm
    }
    class ReadResult {
        <<frozen dataclass>>
        +Toolpath toolpath
        +ndarray e_mm
        +int retract_count
        +tuple~str~ warnings
    }

    LayerField <|.. PlanarField
    PlanarField ..> Layer : layers
    Solid ..> Region : section
    IslandPaths "1" o-- "*" Loop
    Region ..> IslandPaths : island_paths
    Solid ..> SliceResult : slice_plate(plate, SliceSettings, LayerField)
    SliceResult --> Toolpath
    ToolpathBuilder ..> Toolpath : build
    Toolpath --> Feature
    SafetyReport "1" o-- "*" Violation
    Toolpath ..> SafetyReport : check_toolpath(toolpath, machine)
    Toolpath ..> GcodeResult : generate_gcode(PostSettings, GcodeTemplates)
    ReadResult --> Toolpath : read_gcode
```

Functions:
- `slicing.paths`: `island_paths`, `scanline_fill`, `order_segments`, `start_loop_near`, `bead_spacing`.
- `slicing.planner`: `slice_plate`, `printable_bodies`. Errors: `SliceError`, `GeometryError` (`slicing.geometry`).
- `toolpath.ir`: `bead_area` (stadium cross-section, mm²). `toolpath.safety`: `check_toolpath`, `capped_feeds`.
- `post.template`: `render`, `evaluate`, `format_value`, `check_variables`; error `TemplateError`.
- `post.bambu`: `generate_gcode` (with `air_print_lift_mm` for the air-print test), `write_gcode_file`; error `PostError`.
- `post.reader`: `read_gcode`, `read_gcode_file`; error `GcodeReadError`.
- `core.session_dir`: `SessionDir` (`close`; per-run scratch folder) and `sweep_stale_sessions`.

### `anticline.io` project file (S5, ADR-0009)
The `.anticline` zip holds `project.json` plus the embedded source files. Frozen msgspec Structs that reject unknown fields.

```mermaid
classDiagram
    direction LR
    class ProjectDoc {
        +int schema_version
        +str machine_id
        +str plate_type  (versions 1 and 2)
        +tuple~PlateDoc~ plates  (version 3)
        +int active_plate  (version 3)
        +tuple~BodyDoc~ bodies
        +tuple~BalanceDoc~ balances  (version 4)
        +tuple~SourceDoc~ sources
        +SettingsDoc settings
        +dict extensions
    }
    class BodyDoc {
        +str id
        +str name
        +kind  solid or surface
        +role  part, anchor, modifier, keepout
        +str source
        +int body_index
        +tuple~float~ matrix
        +bool visible
        +int plate  (version 3)
        +int balance  (version 4)
    }
    class BalanceDoc {
        +tuple~float~ home
        +tuple axis_point, axis_direction
        +str goal
        +float target_g
        +tuple grid_origin, grid_size
        +float grid_cell_mm
        +bytes shares
        +str fingerprint
    }
    class PlateDoc {
        +str name
        +str plate_type
    }
    class SourceDoc {
        +str id
        +str name
        +str member
        +int size
    }
    class SettingsDoc {
        +dict presets
        +dict edits
    }
    class LoadedProject {
        <<frozen dataclass>>
        +ProjectDoc doc
        +Mapping sources
    }
    class OpenedProject {
        <<frozen dataclass>>
        +Project project
        +Mapping sources
        +SettingsDoc settings
        +tuple~str~ warnings
        +Mapping source_names
    }
    ProjectDoc "1" o-- "*" BodyDoc
    ProjectDoc "1" o-- "*" PlateDoc
    ProjectDoc "1" o-- "*" BalanceDoc
    BodyDoc ..> BalanceDoc : by index
    ProjectDoc "1" o-- "*" SourceDoc
    ProjectDoc --> SettingsDoc
    LoadedProject --> ProjectDoc
    OpenedProject --> SettingsDoc
```

Functions: `io.project_file.write_project` / `read_project` / `source_doc` (error `ProjectFileError`); `io.project_codec.save_project_file` / `open_project_file` (opening re-imports each source through the worker).

### `anticline.balance` (ADR-0030)
How a part that spins is measured and balanced. The result is a `model.balance.Balance` on the body; `slicing.planner` prints it.

```mermaid
classDiagram
    direction LR
    class Axis {
        <<frozen dataclass>>
        +ndarray point  (3 float64)
        +ndarray direction  (3 float64)
        +placed(transform) Axis
        +seen_from(transform) Axis
    }
    class Spin {
        <<frozen dataclass>>
        +float volume_mm3
        +ndarray offset_mm
        +ndarray wobble_mm5
        +ndarray center_mm
        +force_n(rpm, density) float
        +couple_n_mm(rpm, density) float
    }
    class Balance {
        <<frozen dataclass>>
        +Transform home
        +ndarray axis_point, axis_direction
        +BalanceGoal goal
        +WidthField widths
        +float target_g
        +str fingerprint
    }
    class WidthField {
        <<frozen dataclass>>
        +ndarray origin
        +float cell_mm
        +ndarray shares  (nx,ny,nz)
        +at(points) ndarray
    }
    class WidthPlan {
        <<frozen dataclass>>
        +WidthField field
        +float corrected
        +float added_mm3, removed_mm3
    }
    class Balanced {
        <<frozen dataclass>>
        +Body body
        +Spin before, after
        +WidthPlan plan
    }
    Balance --> WidthField
    WidthPlan --> WidthField
    Balanced --> Spin
    Balanced --> WidthPlan
    Balanced ..> Balance : on its body
    Axis ..> Balanced : balance_part(plate, part, axis, settings)
```

Functions: `balance.part.balance_part`, `measure_part`, `fingerprint`, `out_of_date`; `balance.widths.infill_effect`, `choose_widths` (errors `BalanceError`, `WeightOutOfReach`); `balance.axis.cylinder_at` (error `AxisError`). In the app, `ui.balance_view.BalanceView` runs them and `BalancePanel` shows the numbers.

## Planned (target model, PLAN §4)
Already implemented, so no longer shown here: `PlanarField`, `Toolpath` (with an extra `layer` column) and the Bambu G-code writer. The Bambu writer exists as the function `generate_gcode`, not yet behind a `PostProcessor` interface. `LayerField` exists with only `layers(z_top)`; `surface(k)` is planned for non-planar fields (S12). `Project`, `Plate`, `Body` and `Transform` live in `anticline.model` (S5), and may differ from this sketch (not re-checked in this update; read the code).

```mermaid
classDiagram
    direction LR

    class Project {
        +list~Plate~ plates
    }
    class Plate {
        +PrinterProfile printer
        +list~Body~ bodies
        +Presets presets
    }
    class Body {
        +str id
        +BodyKind kind
        +Role role
        +Mesh mesh
        +Transform transform
        +BRepRef source
    }
    class Transform {
        +ndarray matrix  (4x4 float64)
        +euler_deg() Rx Ry Rz
    }
    class PrinterProfile {
        +Box build_volume
        +Limits limits
        +list~Toolhead~ toolheads
        +str dialect
        +Templates templates
        +list~KeepOut~ keepouts
    }
    class Toolhead {
        +Mesh mesh
        +ClearanceMap clearance
        +float nozzle_d
    }
    class LayerField {
        <<interface>>
        +layers(z_top) list~Layer~
        +surface(k) HeightField
    }
    class BlendedField {
        +list~Anchor~ anchors
    }
    class PostProcessor {
        <<interface>>
        +emit(Toolpath, PrinterProfile) str
    }
    class BambuPost
    class KlipperPost
    class Simulator {
        +HeightMap deposit
        +step(t)
        +collisions()
    }

    Project "1" o-- "*" Plate
    Plate "1" o-- "*" Body
    Body --> Transform
    Plate --> PrinterProfile
    PrinterProfile "1" o-- "*" Toolhead
    LayerField <|.. BlendedField
    PostProcessor <|.. BambuPost
    PostProcessor <|.. KlipperPost
    Simulator --> Toolpath
    Simulator --> Toolhead
```
