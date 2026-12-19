# ADR-0002: License — AGPL-3.0-or-later, original code first

**Status:** Accepted, 2026-12-05

## Context
- Intended use: personal use, plus sharing the exe with friends and family. Being a real FOSS contribution is a plus.
- The reference slicers (OrcaSlicer, Bambu Studio, PrusaSlicer, CuraEngine) are AGPL-3.0. Using their code or profiles requires a compatible license. S4_Slicer is GPL-3.0, which can be combined with AGPL-3.0 under GPLv3/AGPLv3 §13.
- The owner wants full understanding of, and control over, the codebase, and wants to avoid importing bloat.
- Core libraries (Qt via PySide6, OpenCascade via OCP) are LGPL and compatible.

## Decision
- The project is licensed **AGPL-3.0-or-later** (`LICENSE` holds the official GNU text). "Or later" keeps code able to flow both ways with upstream slicers if they move to a future AGPL version.
- **Original code first.** We write our own implementations by default and reimplement algorithms from papers or descriptions. Code, profiles or G-code are copied or translated from other projects only when it clearly saves effort or improves correctness.
- **Every borrowed piece is logged in [`THIRD_PARTY.md`](../../THIRD_PARTY.md)** with source repo, path, commit/tag, license, and where it lives in our tree. Borrowed files keep their original copyright headers.

## Consequences
- Anyone who receives the exe is entitled to the source. A repo link satisfies this.
- Bambu's A1 mini start/end G-code and printer profiles can be used directly (logged).
- The project cannot later be turned into a closed product while borrowed AGPL/GPL code remains in it.
- **Making the repo public is a public disclosure of every idea in it.** If patent protection for any idea is ever wanted, file before publishing (see the patent note in PLAN §8).
- AGPLv3 §11 includes a patent license from contributors to users, for anything contributed.
