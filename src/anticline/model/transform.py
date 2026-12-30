"""Body placement as a 4x4 matrix (ADR-0004).

Context:
    Every body on the plate has a ``Transform``. ADR-0004 fixes the conventions:

    - right-handed, Z up, mm; bed origin at the front-left corner;
    - rotations Rx, Ry, Rz about the **fixed bed axes**, applied X then Y then Z,
      so ``R = Rz · Ry · Rx`` (column vectors);
    - scale in the body's own frame, before rotation: ``M = T · R · S``;
    - the matrix is the stored truth; angles are derived for display and editing an
      angle rebuilds the matrix from parts, so nothing drifts;
    - degrees at the UI and in files, radians inside the math.

Invariants:
    ``Transform.matrix`` is float64 (4, 4), finite, last row (0, 0, 0, 1), with a
    positive determinant (no mirroring) and strictly positive scale factors.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

GIMBAL_EPS: Final = 1e-9
"""|cos(Ry)| below this is treated as gimbal lock (Ry = ±90°)."""

LEVEL_TOLERANCE: Final = 1e-9
"""Most a placement may differ from a pure turn about Z, per matrix entry."""
LIFT_TOLERANCE_MM: Final = 1e-6
"""Most a part may have moved up or down and still have the same layers."""

type Vec3 = tuple[float, float, float]


def rotation_matrix(rx_deg: float, ry_deg: float, rz_deg: float) -> NDArray[np.float64]:
    """Return ``Rz · Ry · Rx`` for angles in degrees (extrinsic X, then Y, then Z).

    Args:
        rx_deg: Rotation about the bed X axis, degrees (applied first).
        ry_deg: Rotation about the bed Y axis, degrees (applied second).
        rz_deg: Rotation about the bed Z axis, degrees (applied last).

    Returns:
        A proper rotation matrix, float64 (3, 3).
    """
    a, b, c = (math.radians(v) for v in (rx_deg, ry_deg, rz_deg))
    ca, sa, cb, sb, cc, sc = (
        math.cos(a),
        math.sin(a),
        math.cos(b),
        math.sin(b),
        math.cos(c),
        math.sin(c),
    )
    rx = np.array([[1, 0, 0], [0, ca, -sa], [0, sa, ca]], dtype=np.float64)
    ry = np.array([[cb, 0, sb], [0, 1, 0], [-sb, 0, cb]], dtype=np.float64)
    rz = np.array([[cc, -sc, 0], [sc, cc, 0], [0, 0, 1]], dtype=np.float64)
    out: NDArray[np.float64] = rz @ ry @ rx
    return out


def euler_deg(rotation: NDArray[np.float64]) -> Vec3:
    """Decompose a rotation matrix into (Rx, Ry, Rz) degrees with ``R = Rz · Ry · Rx``.

    Args:
        rotation: A proper rotation matrix, float64 (3, 3).

    Returns:
        Angles in degrees; Rx and Rz in (-180, 180], Ry in [-90, 90].

    Algorithm:
        ``Ry = atan2(-R[2,0], hypot(R[0,0], R[1,0]))``. In gimbal lock
        (``cos(Ry) ≈ 0``) only Rx - Rz (or Rx + Rz) is defined; Rz is set to 0 and
        Rx absorbs the rest.

    Invariants:
        ``rotation_matrix(*euler_deg(R)) ≈ R`` for every proper rotation R.
    """
    r = rotation
    # atan2 against the hypotenuse keeps precision near Ry = ±90° (asin does not).
    cb = math.hypot(float(r[0, 0]), float(r[1, 0]))
    b = math.atan2(-float(r[2, 0]), cb)
    if cb > GIMBAL_EPS:
        a = math.atan2(float(r[2, 1]), float(r[2, 2]))
        c = math.atan2(float(r[1, 0]), float(r[0, 0]))
    else:
        c = 0.0
        a = math.atan2(math.copysign(1.0, -float(r[2, 0])) * float(r[0, 1]), float(r[1, 1]))
    return _clean_deg(math.degrees(a)), _clean_deg(math.degrees(b)), _clean_deg(math.degrees(c))


def _clean_deg(value: float) -> float:
    """Map to (-180, 180] and snap float noise (e.g. 89.99999999) to round values."""
    v = (value + 180.0) % 360.0 - 180.0
    if v <= -180.0:
        v += 360.0
    snapped = round(v, 9)
    if snapped <= -180.0:  # rounding can land exactly on -180, outside (-180, 180]
        snapped += 360.0
    return 0.0 if snapped == 0.0 else snapped


@dataclass(frozen=True, slots=True, eq=False)
class Transform:
    """A body's placement: ``M = T · R · S`` as one 4x4 matrix.

    Attributes:
        matrix: float64 (4, 4), read-only (see the module invariants).

    Raises:
        ValueError: From ``__post_init__`` if the matrix breaks an invariant.
    """

    matrix: NDArray[np.float64]

    def __post_init__(self) -> None:
        m = np.array(self.matrix, dtype=np.float64, copy=True)
        if m.shape != (4, 4) or not np.all(np.isfinite(m)):
            raise ValueError("a transform is a finite 4x4 matrix")
        if not np.allclose(m[3], (0.0, 0.0, 0.0, 1.0)):
            raise ValueError("the last row of a transform must be (0, 0, 0, 1)")
        if np.linalg.det(m[:3, :3]) <= 0.0:
            raise ValueError("a transform must not mirror or collapse a body (determinant <= 0)")
        m.setflags(write=False)
        object.__setattr__(self, "matrix", m)

    def __eq__(self, other: object) -> bool:
        """Equal if the matrices are identical (content, not identity)."""
        if not isinstance(other, Transform):
            return NotImplemented
        return self is other or bool(np.array_equal(self.matrix, other.matrix))

    __hash__ = None  # type: ignore[assignment]  # mutable-looking numpy content: unhashable

    # ------------------------------------------------------------------ build
    @classmethod
    def identity(cls) -> Transform:
        """The transform that leaves a body where its file put it."""
        return cls(np.eye(4))

    @classmethod
    def from_parts(
        cls,
        translation_mm: Sequence[float] = (0.0, 0.0, 0.0),
        rotation_deg: Sequence[float] = (0.0, 0.0, 0.0),
        scale: Sequence[float] = (1.0, 1.0, 1.0),
    ) -> Transform:
        """Build ``T · R · S`` from parts.

        Args:
            translation_mm: (x, y, z) mm.
            rotation_deg: (Rx, Ry, Rz) degrees, ADR-0004 order.
            scale: (sx, sy, sz) factors in the body's own frame, each > 0.

        Raises:
            ValueError: If a scale factor is not strictly positive.
        """
        if any(not (s > 0.0) for s in scale):
            raise ValueError(f"scale factors must be > 0, got {tuple(scale)}")
        m = np.eye(4)
        m[:3, :3] = rotation_matrix(*rotation_deg) @ np.diag(np.asarray(scale, dtype=np.float64))
        m[:3, 3] = np.asarray(translation_mm, dtype=np.float64)
        return cls(m)

    # ------------------------------------------------------------------ read
    @property
    def translation(self) -> Vec3:
        """(x, y, z) mm."""
        t = self.matrix[:3, 3]
        return float(t[0]), float(t[1]), float(t[2])

    @property
    def scale(self) -> Vec3:
        """(sx, sy, sz): lengths of the linear part's columns (``R`` is orthonormal)."""
        s = np.linalg.norm(self.matrix[:3, :3], axis=0)
        return float(s[0]), float(s[1]), float(s[2])

    @property
    def rotation(self) -> NDArray[np.float64]:
        """The rotation part ``R``, float64 (3, 3)."""
        r: NDArray[np.float64] = self.matrix[:3, :3] / np.asarray(self.scale)
        return r

    @property
    def rotation_deg(self) -> Vec3:
        """(Rx, Ry, Rz) degrees for display (``euler_deg``)."""
        return euler_deg(self.rotation)

    # ------------------------------------------------------------------ use
    def apply(self, points: NDArray[np.float64]) -> NDArray[np.float64]:
        """Transform points.

        Args:
            points: float64 (n, 3), mm, in the body's own frame.

        Returns:
            float64 (n, 3), mm, in the bed frame.

        Complexity:
            O(n), vectorized.
        """
        m = self.matrix
        out: NDArray[np.float64] = points @ m[:3, :3].T + m[:3, 3]
        return out

    def apply_direction(self, vectors: NDArray[np.float64]) -> NDArray[np.float64]:
        """Rotate direction vectors (e.g. normals); returns unit vectors float64 (n, 3)."""
        out = vectors @ self.rotation.T
        length = np.linalg.norm(out, axis=1, keepdims=True)
        result: NDArray[np.float64] = np.divide(
            out, length, out=np.zeros_like(out), where=length > 0
        )
        return result

    def then(self, other: Transform) -> Transform:
        """``other ∘ self``: first this transform, then ``other`` (``other.M @ self.M``)."""
        return Transform(other.matrix @ self.matrix)

    def with_translation(self, translation_mm: Sequence[float]) -> Transform:
        """Same rotation and scale, new position."""
        return Transform.from_parts(translation_mm, self.rotation_deg, self.scale)

    def with_rotation_deg(self, rotation_deg: Sequence[float]) -> Transform:
        """Same position and scale, rotation rebuilt from angles (no drift)."""
        return Transform.from_parts(self.translation, rotation_deg, self.scale)

    def with_scale(self, scale: Sequence[float]) -> Transform:
        """Same position and rotation, new scale factors."""
        return Transform.from_parts(self.translation, self.rotation_deg, scale)

    def translated(self, delta_mm: Sequence[float]) -> Transform:
        """Moved by ``delta_mm`` in the bed frame."""
        m = np.array(self.matrix)
        m[:3, 3] += np.asarray(delta_mm, dtype=np.float64)
        return Transform(m)


@dataclass(frozen=True, slots=True, eq=False)
class BedMove:
    """A turn about the vertical and a shift along the bed.

    Attributes:
        cos: Cosine of the turn.
        sin: Sine of the turn, positive counter-clockwise seen from above.
        shift: Where the bed's origin goes, mm, float64 (2,).
    """

    cos: float
    sin: float
    shift: NDArray[np.float64]

    @classmethod
    def between(cls, before: Transform, after: Transform) -> BedMove | None:
        """The move that takes one placement to another; None if it isn't such a move.

        A part that was tilted, scaled or lifted has other layers, so its lines can't
        just be moved along.
        """
        m = after.matrix @ np.linalg.inv(before.matrix)
        c, s = float(m[0, 0]), float(m[1, 0])
        size = math.hypot(c, s)
        if size == 0.0:
            return None
        c, s = c / size, s / size
        flat = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
        if np.abs(m[:3, :3] - flat).max() > LEVEL_TOLERANCE or abs(m[2, 3]) > LIFT_TOLERANCE_MM:
            return None
        return cls(c, s, np.array(m[:2, 3]))

    @property
    def angle_rad(self) -> float:
        """The turn, radians."""
        return math.atan2(self.sin, self.cos)

    def apply(self, points: NDArray[np.float64]) -> NDArray[np.float64]:
        """Points (n, 2) or (n, 3) after the move; heights don't change."""
        out = np.array(points, dtype=np.float64)
        x, y = points[:, 0], points[:, 1]
        out[:, 0] = self.cos * x - self.sin * y + self.shift[0]
        out[:, 1] = self.sin * x + self.cos * y + self.shift[1]
        return out

    def undo(self, points: NDArray[np.float64]) -> NDArray[np.float64]:
        """Where points (n, 2) or (n, 3) were before the move."""
        out = np.array(points, dtype=np.float64)
        x, y = points[:, 0] - self.shift[0], points[:, 1] - self.shift[1]
        out[:, 0] = self.cos * x + self.sin * y
        out[:, 1] = self.cos * y - self.sin * x
        return out

    def undo_placement(self, placement: Transform) -> Transform:
        """A placement seen from the part's old place, such as a modifier's in the part."""
        m = np.eye(4)
        m[:2, :2] = [[self.cos, -self.sin], [self.sin, self.cos]]
        m[:2, 3] = self.shift
        return Transform(np.linalg.inv(m) @ placement.matrix)
