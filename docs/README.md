# Anticline documentation map

Start here, then follow the links in order.

1. **[Quick start](quickstart.md)**: install the Windows build and slice a first part.
2. **[Glossary](glossary.md)**: what *layer field*, *anchor*, *blend* and the other terms mean.
3. **[Architecture overview](architecture/overview.md)**: the packages, what exists today, and known gaps.
4. **[Slicing pipeline](architecture/slicing-pipeline.md)**: how a plate becomes G-code, step by step.
5. **[Class diagram](architecture/class-diagram.md)**: the types in the code (implemented and planned).
6. **[Decision records (ADRs)](adr/README.md)**: why things are the way they are. Accepted ADRs are not edited; they are superseded.
7. **[Conventions](conventions/)**: [code](conventions/code.md), [testing](conventions/testing.md), [workflow](conventions/workflow.md), [documentation](conventions/documentation.md), [security](conventions/security.md).
8. **[FEATURES](FEATURES.md)**: every feature and its status. A ✅ means built and tested.
9. **[PLAN](PLAN.md)**: the stages, progress and open items.
10. **[Test-print logs](test-prints/)**: procedures and results of physical prints.
11. **[Research notes](research/)**: background reading and spikes.
12. **[Machine notes](machine/a1-mini-clearance.md)** and the [UI spec](design/ui-spec.md).

New contributors: read [CONTRIBUTING.md](../CONTRIBUTING.md) first.

## Notes

- **Research notes are point-in-time.** They record what was known on the date they were written and may be stale. The ADRs and the architecture pages are the current record. Where they disagree with a research note, trust the ADR or the code.
- **Test-print photos are not included in the repository.** The print logs in `test-prints/` are text only, so a link to a photo may be broken.
