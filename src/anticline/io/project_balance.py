"""How a balanced part is written in a project file (ADR-0030, schema 4).

Context:
    ``project_codec`` writes one entry for every different balance, and a body refers to
    it by number, so copies of a part share it. Only projects with a balanced part need
    schema 4; all others stay readable by older versions.

    The entry comes from an untrusted file. The structure is checked while decoding, and
    ``read_balance`` checks the numbers before anything is built from them. A line can't
    get wider or narrower than ``SHARE_RANGE`` allows, whatever the file says.
"""

from __future__ import annotations

import math
from typing import Annotated, Final, Literal

import msgspec
import numpy as np
from numpy.typing import NDArray

from anticline.model.balance import (
    MAX_NODES,
    SHARE_DIGITS,
    SHARE_RANGE,
    Balance,
    BalanceGoal,
    WidthField,
)
from anticline.model.transform import Transform

MAX_MM: Final = 1e6
"""Largest coordinate accepted, mm; the same as for placements (SEC-023)."""
_STEPS: Final = 10**SHARE_DIGITS
_SHARE_TYPE: Final = np.dtype("<u2")

type _Point = tuple[float, float, float]
type _Count = Annotated[int, msgspec.Meta(ge=2, le=MAX_NODES)]


class BalanceDoc(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """One ``model.balance.Balance``."""

    home: tuple[float, ...]
    """The part's 4x4 placement when it was balanced, row-major (16 numbers)."""
    axis_point: _Point
    axis_direction: _Point
    goal: Literal["either", "add", "remove", "weight"]
    target_g: Annotated[float, msgspec.Meta(gt=0.0, le=1e6)] | None = None
    grid_origin: _Point
    grid_cell_mm: Annotated[float, msgspec.Meta(ge=0.1, le=10_000.0)]
    grid_size: tuple[_Count, _Count, _Count]
    shares: bytes
    """The line widths at the grid's points, base64 of little-endian uint16 in units of
    1/10000 of the usual width, the last axis running fastest."""
    fingerprint: Annotated[str, msgspec.Meta(pattern=r"^[0-9a-f]{0,64}\Z")] = ""


def write_balance(balance: Balance) -> BalanceDoc:
    """The file entry for a part's balance."""
    field = balance.widths
    steps = np.clip(np.rint(field.shares * _STEPS), 0, np.iinfo(_SHARE_TYPE).max)
    nx, ny, nz = field.shares.shape
    return BalanceDoc(
        home=tuple(float(v) for v in balance.home.matrix.ravel()),
        axis_point=_point(balance.axis_point),
        axis_direction=_point(balance.axis_direction),
        goal=balance.goal.value,
        target_g=balance.target_g,
        grid_origin=_point(field.origin),
        grid_cell_mm=field.cell_mm,
        grid_size=(nx, ny, nz),
        shares=steps.astype(_SHARE_TYPE).tobytes(),
        fingerprint=balance.fingerprint,
    )


def read_balance(doc: BalanceDoc, home: Transform) -> Balance:
    """A balance from its file entry.

    Args:
        doc: The entry, decoded but otherwise unchecked.
        home: ``doc.home``, checked like every other placement in the file.

    Raises:
        ValueError: If its numbers don't fit together or are out of range.
    """
    for point in (doc.axis_point, doc.axis_direction, doc.grid_origin):
        if not all(math.isfinite(v) and abs(v) <= MAX_MM for v in point):
            raise ValueError("its numbers are out of range")
    count = math.prod(doc.grid_size)
    if count > MAX_NODES or len(doc.shares) != count * _SHARE_TYPE.itemsize:
        raise ValueError("its line widths are incomplete")
    shares = np.frombuffer(doc.shares, dtype=_SHARE_TYPE).astype(np.float64) / _STEPS
    if shares.min() < SHARE_RANGE[0] or shares.max() > SHARE_RANGE[1]:
        raise ValueError("its line widths are out of range")
    direction = np.array(doc.axis_direction)
    length = float(np.linalg.norm(direction))
    if abs(length - 1.0) > 1e-6:
        raise ValueError("its axis has no direction")
    if (doc.goal == "weight") != (doc.target_g is not None):
        raise ValueError("its wanted weight is missing or doesn't belong there")
    return Balance(
        home=home,
        axis_point=np.array(doc.axis_point),
        axis_direction=direction,
        goal=BalanceGoal(doc.goal),
        widths=WidthField(
            np.array(doc.grid_origin), doc.grid_cell_mm, shares.reshape(doc.grid_size)
        ),
        target_g=doc.target_g,
        fingerprint=doc.fingerprint,
    )


def _point(values: NDArray[np.float64]) -> _Point:
    """Three plain numbers from an array (3,)."""
    x, y, z = (float(v) for v in values)
    return x, y, z
