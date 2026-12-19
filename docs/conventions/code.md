# Code conventions

These apply to all Python in `src/` and, where they make sense, in `tests/`. Tooling enforces what it can (ruff, mypy, the pre-commit hook). The rest is checked in review.

## Structure
- **Layers:**
  - `anticline.ui` (Qt shell + viewport) depends on the core.
  - The core (`model`, `io`, `machine`, `settings`, `slicing`, `toolpath`, `sim`, `post`, `core`) never imports UI libraries.
  - Dependencies flow one way: ui → core → numpy/scipy/OCP/trimesh/manifold3d/msgspec.
- **Pure pipeline stages:** each stage is a function from frozen inputs to frozen outputs (PLAN §4.1), with no hidden global state. Caches are explicit objects that get passed in.
- **Data between stages:** frozen dataclasses (`@dataclass(frozen=True, slots=True)`) holding numpy arrays, or `msgspec.Struct` for anything serialized (settings, project files).
- **Files:** one concept per module. A module that grows past ~400 lines is a hint to split it.

## Typing
- Everything in `src/` and `tests/` is fully annotated and passes **mypy strict** (ADR-0007).
- Use `numpy.typing.NDArray[np.float64]` etc. for arrays, and state shapes in the docstring (types can't express them).
- Avoid `Any`. If a third-party API is untyped, wrap it once in a small typed adapter instead of spreading `Any`.
- Every `# type: ignore[error-code]` names its error code and has a one-line reason (mypy's `warn_unused_ignores`, part of strict, flags stale ones).

## Numerics and data types
- Geometry math: `float64`. GPU buffers and bulk per-vertex attributes (width, height, feed): `float32`. Indices: `int32`. Enums: `uint8`.
- Units: mm, s, mm/s, °C. Angles are **radians** inside the code and degrees only at UI and file boundaries. Name any variable that holds degrees with a `_deg` suffix.
- Coordinates follow ADR-0004 (Z up, bed origin at the front-left).
- **Vectorize.** No per-vertex or per-segment Python loops in hot paths. If something can't be vectorized and profiling proves it matters, raise it as a candidate for native code (ADR-0001) rather than optimizing in pure Python.
- Compare floats with explicit tolerances. Name tolerance constants with units (`CHORD_TOL_MM = 0.02`).

## Docstrings (the template)
Every public module, class and function gets a docstring. The extra sections exist so that any method can be understood without the surrounding conversation, which makes context easy to compact and reload.

```python
def blend_surface(base_z: float, anchor: HeightField, k: int, n: int) -> HeightField:
    """Return layer surface S_k of a blend from a flat plane to an anchor.

    Context:
        Used by BlendedField (slicing/field) to build the k-th of n blend layers
        between the last planar layer at base_z and an anchor surface (PLAN §2.1).
        Called once per layer during slicing; results are cached by the field.

    Args:
        base_z: Height of the flat starting plane, mm (on a planar layer boundary).
        anchor: Target surface sampled on the field grid; z values in mm, float64 (ny, nx).
        k: Layer index within the blend, 0..n.
        n: Number of blend layers (n >= 1).

    Returns:
        Height field of S_k on the anchor's grid, mm, float64 (ny, nx).

    Raises:
        ValueError: If k is outside 0..n or n < 1.

    Algorithm:
        Per-column linear interpolation: S_k = base_z + (k/n)(anchor - base_z).

    Invariants:
        S_0 == base_z everywhere; S_n == anchor exactly; S_{k+1} >= S_k.

    Complexity:
        O(nx*ny) time and memory; vectorized.
    """
```

Sections beyond Args/Returns/Raises are optional when they'd be empty or trivial. But **Context** is expected on anything non-trivial.

## Errors and logging
- Raise specific exceptions with actionable messages (what was wrong, the value, what's expected). Never use bare `except:` or `except Exception: pass`. Catch broadly only at process or UI boundaries, and log there.
- Use the `logging` module with a logger per module (`log = logging.getLogger(__name__)`). Never `print` in `src/`.

## Antipatterns to avoid
- God objects (one `Slicer` that does everything), and managers that wrap a single function.
- Flat-layer assumptions (`for layer in layers: z = layer.z`) anywhere after the layer field.
- Magic numbers without units or names.
- Mutable default arguments, and module-level mutable state.
- Stringly-typed enums. Use `enum.IntEnum` (it maps to the `uint8` IR fields).
- Copying code without a `THIRD_PARTY.md` entry.
