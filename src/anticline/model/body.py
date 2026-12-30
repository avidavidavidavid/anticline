"""Bodies on the plate: a mesh in its own frame plus a placement.

Context:
    S5 imports CAD and mesh files into ``Body`` objects. A body keeps its triangles
    in the frame the file defined (after the up-axis conversion) and a ``Transform``
    that places it on the bed (ADR-0004). Each triangle remembers which B-rep face it
    came from (``face_ids``), so lay-flat can use the exact CAD face; meshes from
    STL/3MF/OBJ have no faces (-1) and fall back to the coplanar region.

Invariants:
    Bodies are immutable; edits return new bodies (``dataclasses.replace``), which is
    what makes undo/redo a simple history of project states.
"""

from __future__ import annotations

import dataclasses
import enum
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import numpy as np
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.model.balance import Balance
from anticline.model.transform import Transform

if TYPE_CHECKING:
    from anticline.model.primitives import SurfaceSpec

NO_FACE = -1
"""``face_ids`` value for triangles without a CAD face (mesh files)."""


class BodyKind(enum.StrEnum):
    """What the geometry is."""

    SOLID = "solid"
    SURFACE = "surface"
    """An open surface body; candidates for anchor surfaces (S12)."""


class Role(enum.StrEnum):
    """What the body is for (ui-spec Objects list)."""

    PART = "part"
    ANCHOR = "anchor"
    MODIFIER = "modifier"
    KEEPOUT = "keepout"


class AnchorMode(enum.StrEnum):
    """What the layers do above an anchor (S16, ADR-0010 §4); chosen per anchor.

    ``BLEND_TO_FLAT`` is ADR-0010's ``blend_to_neutral``: back to flat layers,
    fading into the part's top instead when there's no room below it.
    """

    BLEND_TO_FLAT = "blend_to_flat"
    FADE_TO_TOP = "fade_to_top"
    NEXT_ANCHOR = "blend_to_next_anchor"
    CONTINUE_TO_TOP = "continue_to_top"
    """Keep the anchor's shape above it, one layer height at a time, past the part's
    top (owner, 2026-12-06; ADR-0013)."""


class AnchorBeforeMode(enum.StrEnum):
    """What the layers do below an anchor (owner, 2026-12-06; ADR-0013); per anchor.

    The mirror of ``AnchorMode``:
    - ``BLEND_FROM_FLAT``: the shortest blend up from flat layers (ADR-0010's
      zone, and the default);
    - ``FADE_FROM_BOTTOM``: the blend starts at the first layer, so the whole part
      below bends gradually into the anchor;
    - ``FROM_LAST_ANCHOR``: straight from the anchor below (the same as *blend to
      next anchor* on that anchor).
    """

    BLEND_FROM_FLAT = "blend_from_flat"
    FADE_FROM_BOTTOM = "fade_from_bottom"
    FROM_LAST_ANCHOR = "blend_from_last_anchor"
    CONTINUE_FROM_BOTTOM = "continue_from_bottom"
    """Keep the anchor's shape below it, one layer height at a time, and blend from
    flat into it as low as the part allows (owner, 2026-12-06; ADR-0013)."""


@dataclass(frozen=True, slots=True)
class SourceRef:
    """Where a body came from.

    Attributes:
        file: Source file name (as stored inside the project file).
        body_index: Which body of that file (0-based, file order).
        up_axis: The up axis chosen at import; already applied to the mesh.
    """

    file: str
    body_index: int = 0
    up_axis: Literal["Z", "Y"] = "Z"


@dataclass(frozen=True, slots=True, eq=False)
class Body:
    """One object on the plate.

    Attributes:
        id: Unique within the project.
        name: Display name.
        kind: Solid or surface.
        role: Part, anchor, modifier or keep-out.
        mesh: Triangles in the body's own frame, mm.
        face_ids: Source B-rep face per triangle, int32 (m,); ``NO_FACE`` if none.
        transform: Placement on the bed (ADR-0004).
        source: Origin file, or None for generated bodies.
        visible: Shown in the viewport.
        anchor_faces: B-rep face ids of this body that are **anchors** (S12):
            surfaces the layer field will follow (e.g. the roof face of the roof
            test piece). Owner decision (2026-12-05): they stay attached to the
            body, so they move, rotate and scale with it, and are saved by id.
        anchor_triangles: Triangle indices that are anchors, for meshes without
            B-rep faces (STL), where a picked flat region is stored instead.
        anchor_mode: What the layers do above this body's anchor (S16): blend back
            to flat (the default), fade into the part's top, or blend straight to
            the next anchor above.
        anchor_before_mode: What the layers do below it (ADR-0013): blend up from
            flat (the default), fade up from the part's bottom, or blend straight
            from the anchor below.
        infill_density_pct: For a modifier (S19): the sparse infill density inside
            it, percent, or None to keep the plate's setting.
        infill_pattern: For a modifier: the sparse infill pattern inside it
            ("cubic", "grid", "rectilinear", "gyroid"), or None to keep the plate's setting.
        wall_loops: For a modifier: the wall count inside it, or None to keep the
            plate's. Extra (or missing) inner walls run only inside it, with no wall
            along its edge (owner, 2026-12-06: seamless, unlike Orca/Bambu).
        generated: For a generated surface (ADR-0021): its shape and parameters,
            from which ``mesh`` was built; None for bodies from a file.
        balance: How the part was balanced about an axis (ADR-0030), or None. It moves
            and turns with the part on the bed.

    Raises:
        ValueError: From ``__post_init__`` if ``face_ids`` doesn't match the mesh.
    """

    id: str
    name: str
    kind: BodyKind
    role: Role
    mesh: TriMesh
    face_ids: NDArray[np.int32]
    transform: Transform = dataclasses.field(default_factory=Transform.identity)
    source: SourceRef | None = None
    visible: bool = True
    anchor_faces: frozenset[int] = frozenset()
    anchor_triangles: frozenset[int] = frozenset()
    anchor_mode: AnchorMode = AnchorMode.BLEND_TO_FLAT
    anchor_before_mode: AnchorBeforeMode = AnchorBeforeMode.BLEND_FROM_FLAT
    infill_density_pct: float | None = None
    infill_pattern: str | None = None
    wall_loops: int | None = None
    generated: SurfaceSpec | None = None
    balance: Balance | None = None

    def __post_init__(self) -> None:
        if self.face_ids.shape != (len(self.mesh.faces),):
            raise ValueError(
                f"face_ids has shape {self.face_ids.shape}; expected ({len(self.mesh.faces)},)"
            )
        if any(f < 0 for f in self.anchor_faces):
            raise ValueError("anchor face ids must be >= 0")
        count = len(self.mesh.faces)
        if any(not 0 <= i < count for i in self.anchor_triangles):
            raise ValueError(f"anchor triangles must be in 0..{count - 1}")

    def anchor_mask(self) -> NDArray[np.bool_]:
        """Per triangle (m,): True where the body is an anchor.

        A body whose role is ``ANCHOR`` is an anchor everywhere (an imported
        surface); otherwise only its anchor faces and anchor triangles are.
        """
        count = len(self.mesh.faces)
        if self.role is Role.ANCHOR:
            return np.ones(count, dtype=bool)
        mask = np.zeros(count, dtype=bool)
        if self.anchor_faces:
            mask |= np.isin(self.face_ids, np.fromiter(self.anchor_faces, dtype=np.int32))
        if self.anchor_triangles:
            mask[np.fromiter(self.anchor_triangles, dtype=np.intp)] = True
        return mask

    @property
    def has_anchors(self) -> bool:
        """True if any part of the body is an anchor."""
        return self.role is Role.ANCHOR or bool(self.anchor_faces or self.anchor_triangles)

    def __eq__(self, other: object) -> bool:
        """Content equality; numpy fields are compared with ``np.array_equal``.

        Cheap fields and the transform are compared first; meshes shared between
        states (the usual case after an edit) short-circuit on identity.
        """
        if not isinstance(other, Body):
            return NotImplemented
        if self is other:
            return True
        return (
            (self.id, self.name, self.kind, self.role, self.source, self.visible)
            == (other.id, other.name, other.kind, other.role, other.source, other.visible)
            and self.anchor_faces == other.anchor_faces
            and self.anchor_triangles == other.anchor_triangles
            and self.anchor_mode == other.anchor_mode
            and self.anchor_before_mode == other.anchor_before_mode
            and self.infill_density_pct == other.infill_density_pct
            and self.infill_pattern == other.infill_pattern
            and self.wall_loops == other.wall_loops
            and self.generated == other.generated
            and self.balance == other.balance
            and self.transform == other.transform
            and self.mesh == other.mesh
            and (
                self.face_ids is other.face_ids
                or bool(np.array_equal(self.face_ids, other.face_ids))
            )
        )

    __hash__ = None  # type: ignore[assignment]  # numpy content: unhashable

    def world_vertices(self) -> NDArray[np.float64]:
        """Vertices placed on the bed, mm, float64 (n, 3)."""
        return self.transform.apply(self.mesh.vertices)

    def world_bounds(self) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Axis-aligned box of the placed body: (min, max), each float64 (3,)."""
        v = self.world_vertices()
        return v.min(axis=0), v.max(axis=0)

    def volume_mm3(self) -> float:
        """Enclosed volume of the placed body, mm³ (0 for open surfaces).

        Algorithm:
            Signed tetrahedron sum over the triangles (divergence theorem), scaled by
            the determinant of the placement's linear part.
        """
        if self.kind is not BodyKind.SOLID:
            return 0.0
        tri = self.mesh.vertices[self.mesh.faces]
        signed = float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum()) / 6.0
        return abs(signed * float(np.linalg.det(self.transform.matrix[:3, :3])))

    def with_transform(self, transform: Transform) -> Body:
        """The same body at a new placement."""
        return dataclasses.replace(self, transform=transform)


def body_from_mesh(
    body_id: str,
    name: str,
    mesh: TriMesh,
    *,
    kind: BodyKind = BodyKind.SOLID,
    role: Role = Role.PART,
    face_ids: NDArray[np.int32] | None = None,
    source: SourceRef | None = None,
) -> Body:
    """Create a body with identity placement (``face_ids`` default to ``NO_FACE``)."""
    ids = np.full(len(mesh.faces), NO_FACE, dtype=np.int32) if face_ids is None else face_ids
    return Body(body_id, name, kind, role, mesh, ids, Transform.identity(), source)
