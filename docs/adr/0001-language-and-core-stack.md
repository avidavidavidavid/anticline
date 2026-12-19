# ADR-0001: Language and core stack

**Status:** Accepted, 2026-12-05

## Context
- The owner is most comfortable reading, editing and reviewing Python.
- STEP/IGES/BREP import needs OpenCascade. Its Python bindings (`cadquery-ocp`) are mature; Rust has no equivalent open-source B-rep kernel.
- The app has to be responsive. Geometry and toolpath work is array-heavy.
- The machine's default `python` is 3.15, which is too new for key binary wheels. `cadquery-ocp` ships cp313 Windows wheels.

## Decision
- **Python 3.13**, managed with **`uv`**, using a per-project **`.venv`** and a hash-pinned `uv.lock`.
- Numerics in **numpy/scipy**, vectorized. No per-vertex Python loops in hot paths.
- **Native code only when strictly necessary.** If profiling proves a hotspot can't be vectorized, the default escape hatch is Rust via PyO3/maturin. Hand-written C++ is not planned. `ctypes` is fine for calling vendors' C APIs (e.g. toolhead manufacturer SDKs) when that integration work arrives. It is an integration tool, not a performance strategy. Numba is avoided because of JIT warm-up at startup and freezing issues.
- Before committing to any native path, the owner reviews whether it is truly required.

## Consequences
- All code stays in a language the owner can review.
- Performance relies on vectorization and GPU rendering first. Benchmarks live in the test suite to catch regressions (PLAN §6.3).
- Rust or Visual Studio Build Tools would only be needed if a native kernel is ever approved. Nothing native is required now.
