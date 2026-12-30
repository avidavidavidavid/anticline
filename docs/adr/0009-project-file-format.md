# ADR-0009: Project file: `.anticline` zip with embedded sources

**Status:** Accepted, 2026-12-05 (owner agreed the `.anticline` name and embedding the source CAD files at the start of S5).

## Context
- S5 needs project save/load: the plate, its bodies, their placements and roles, and the settings in use (PLAN §S5, FEATURES "Project save / load").
- Bodies come from STEP/IGES/BREP/STL/OBJ files. Lay flat on STEP parts uses the exact CAD faces, so a project should keep the CAD, not only a mesh.
- A project that refers to files by path breaks when it is moved or shared. 3MF solves this by embedding geometry in a zip.
- Project files are untrusted input: people share them ([security conventions](../conventions/security.md)). There is already one checked path for geometry: the contained import worker (SEC-013 to SEC-016).
- ADR-0008 sets the rules for our JSON files: msgspec structs, strict validation, `schema_version`.

## Decision
A project is a zip file with the `.anticline` suffix:

- `project.json`: a strict msgspec document (ADR-0008 rules, `schema_version` 1). It holds:
  - the machine id and plate type;
  - every body: id, name, kind, role, source id, body index within that source, up axis, 4 × 4 placement matrix, visibility;
  - every source: id, display name, archive member, size, SHA-256;
  - the selected presets and unsaved setting edits;
  - an `extensions` object for later additions.
- `sources/<n><suffix>`: the original bytes of each source file, as imported.

**Opening re-imports each embedded source through the contained import worker** and re-applies the saved placements. No meshes are stored, so there is one geometry parsing path, and CAD face ids stay exact.

**Reading is defensive** (`anticline.io.project_file`):
- only `project.json` and the members it lists are read, by exact name; members must match `sources/<digits>.<known suffix>`;
- caps on file size, entry count, manifest size, source size, total size and compression ratio, enforced again while streaming;
- no duplicate entries, no encryption, only stored or deflated entries;
- each source's size and SHA-256 must match;
- sources are written to a folder we own, under names we choose; names from the file are display-only and sanitized;
- ids, machine ids and plate types must be short plain identifiers;
- nothing in a project names a path or triggers a command.

Saving renumbers the sources `src-0`, `src-1`... and writes atomically (temporary file, then replace).

## Alternatives considered
- **JSON with paths to the source files:** breaks when moved or shared; a shared project could point at UNC paths (the SEC-008 class).
- **Embed tessellated meshes instead of CAD:** loses exact B-rep faces, and adds a second geometry parser for untrusted data.
- **3MF as the native format:** made for meshes, not CAD; Anticline's layer-field data doesn't fit it. 3MF stays an import/export format.

## Consequences
- Projects travel intact, and opening one is as contained as importing.
- Opening costs a re-import per source (seconds for large STEP files); it runs in the background.
- Files grow by the size of their sources (deflated).
- New fields need a `schema_version` bump with a migration, or go under `extensions`.
- Anchor assignments (S12) and blend settings (S14 onwards) will extend the body records.
- Revisit if re-import time becomes a problem (a cached mesh could be added later, verified against the source hash), or if OCCT output changes between versions in a way that moves face ids.
- **Later:** `schema_version` 3 adds a list of plates and a plate number on each body ([ADR-0027](0027-several-build-plates.md)). A project with one unnamed plate is still written as version 2. Version 4 adds a list of balances, which bodies refer to by number ([ADR-0030](0030-balancing-parts-that-spin.md)); only a project with a balanced part is written as version 4.
