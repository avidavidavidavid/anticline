"""Presets and layering: built-in -> machine -> filament -> process -> project -> object.

Context:
    A ``Preset`` is a named set of setting values for one layer of the stack
    (ADR-0008, PLAN S4). ``resolve`` folds a stack of presets over the catalog's
    built-in defaults and records which layer supplied each value, which the UI uses
    for the "modified" marker and per-setting reset.

    A user preset may ``inherits`` another preset of the same kind by name (for
    example a user process preset based on "0.20mm Standard"). ``flatten`` expands
    that chain before resolving.

Invariants:
    - Machine, filament and process presets only set settings of their own scope.
      Project and object layers may only override process settings.
    - ``resolve`` returns a value for every catalog key.
"""

from __future__ import annotations

import enum
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

import msgspec

from anticline.settings.catalog import Catalog
from anticline.settings.schema import Scope, SettingError, SettingValue, render_value

RETIRED_KEYS: Final = frozenset({"after_anchor"})
"""Settings that were removed; presets that still name them load without them.

``after_anchor`` became a per-anchor choice in S16 (ADR-0010 §4).
"""
PRESET_SCHEMA_VERSION: Final = 1
"""Current version of the preset file format. Bump it and add a migration on any change."""

MAX_INHERIT_DEPTH: Final = 16
"""Longest ``inherits`` chain ``flatten`` follows before assuming a mistake."""


class LayerKind(enum.StrEnum):
    """Kind of a preset layer, in stacking order (later layers win)."""

    MACHINE = "machine"
    FILAMENT = "filament"
    PROCESS = "process"
    PROJECT = "project"
    OBJECT = "object"


ALLOWED_SCOPES: Final[Mapping[LayerKind, frozenset[Scope]]] = MappingProxyType(
    {
        LayerKind.MACHINE: frozenset({Scope.MACHINE}),
        LayerKind.FILAMENT: frozenset({Scope.FILAMENT}),
        LayerKind.PROCESS: frozenset({Scope.PROCESS}),
        LayerKind.PROJECT: frozenset({Scope.PROCESS}),
        LayerKind.OBJECT: frozenset({Scope.PROCESS}),
    }
)
"""Which setting scopes each layer kind may set."""

_LAYER_RANK: Final[Mapping[LayerKind, int]] = MappingProxyType(
    {k: i for i, k in enumerate(LayerKind)}
)


class Preset(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """One layer of setting values, as stored in a preset JSON file.

    Context:
        Decoded and encoded by ``settings.files``. Treat ``values`` and ``extensions``
        as read-only: ``Preset`` is frozen, but msgspec cannot freeze the dicts.

    Attributes:
        schema_version: File format version (``PRESET_SCHEMA_VERSION`` when written).
        name: Display name and the identifier other presets use in ``inherits``.
        kind: Which layer of the stack this preset is.
        inherits: Name of a parent preset of the same kind, or None.
        values: Setting values by setting key; only the settings this preset changes.
        extensions: Free-form data that Anticline preserves but ignores (ADR-0008).
    """

    schema_version: int
    name: str
    kind: LayerKind
    inherits: str | None = None
    values: dict[str, SettingValue] = msgspec.field(default_factory=dict)
    extensions: dict[str, object] = msgspec.field(default_factory=dict)


MAX_KEY_CHARS: Final = 64
"""Longest setting key accepted in a file; longer keys are rejected before lookup."""


def validate_values(
    kind: LayerKind, values: Mapping[str, object], catalog: Catalog
) -> dict[str, SettingValue]:
    """Check raw setting values for one layer kind and return them canonicalized.

    Context:
        Shared by ``validate_preset`` and ``settings.files``. Files decode ``values``
        loosely (any JSON value) so that a wrong type is reported here, with the key
        in its JSON path, instead of by msgspec as ``$.values[...]``.

    Args:
        kind: The layer the values belong to; decides which scopes may be set.
        values: Setting key -> raw value (e.g. straight from JSON).
        catalog: The settings that exist.

    Returns:
        A new dict of canonical values (``SettingDef.coerce``).

    Raises:
        SettingError: If a key is too long or unknown, belongs to a scope ``kind`` may
            not set, or its value fails its definition. ``json_path`` is
            ``$.values.<key>`` (``$.values`` for an over-long key).
    """
    allowed = ALLOWED_SCOPES[kind]
    clean: dict[str, SettingValue] = {}
    for key, raw in values.items():
        if key in RETIRED_KEYS:
            continue  # a setting that no longer exists; older presets still load
        if len(key) > MAX_KEY_CHARS:
            raise SettingError(
                "$.values",
                f"setting key {render_value(key)} is longer than {MAX_KEY_CHARS} characters",
            )
        path = f"$.values.{key}"
        definition = catalog.get(key)
        if definition is None:
            raise SettingError(path, f"unknown setting {key!r}")
        if definition.scope not in allowed:
            raise SettingError(
                path,
                f"{definition.label} is a {definition.scope} setting and cannot be set "
                f"in a {kind} preset",
            )
        clean[key] = definition.coerce(raw, json_path=path)
    return clean


MAX_NAME_CHARS: Final = 100
"""Longest preset name (and ``inherits`` reference)."""

_BIDI_CONTROLS: Final = frozenset(
    "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
)


def _check_name(name: str, json_path: str) -> None:
    """Enforce the preset-name policy (SEC-011).

    Names come from shared files and are shown in the UI, so they must be short,
    non-blank, without control or bidirectional-override characters, and without
    surrounding whitespace.
    """
    if not name.strip():
        raise SettingError(json_path, "a preset name must not be blank")
    if name != name.strip():
        raise SettingError(json_path, "a preset name must not start or end with spaces")
    if len(name) > MAX_NAME_CHARS:
        raise SettingError(json_path, f"a preset name is limited to {MAX_NAME_CHARS} characters")
    if any(unicodedata.category(ch) == "Cc" or ch in _BIDI_CONTROLS for ch in name):
        raise SettingError(json_path, "a preset name must not contain control characters")


def validate_preset(preset: Preset, catalog: Catalog) -> Preset:
    """Check a preset against the catalog and return it with canonical values.

    Context:
        Run on every preset read from disk (``settings.files``) and by ``resolve``,
        so a bad value is reported with its JSON path before it reaches the slicer.

    Args:
        preset: The preset to check.
        catalog: The settings that exist.

    Returns:
        A preset equal to the input except that values are canonical (``SettingDef.coerce``:
        integers given for float settings become floats). ``values`` is a new dict;
        ``extensions`` is the same (read-only) dict object as the input's.

    Raises:
        SettingError: If the name or ``inherits`` breaks the name policy (``_check_name``),
            or ``validate_values`` fails.
            ``json_path`` points at the offending field, e.g. ``$.values.wall_loops``.
    """
    _check_name(preset.name, "$.name")
    if preset.inherits is not None:
        _check_name(preset.inherits, "$.inherits")
    clean = validate_values(preset.kind, preset.values, catalog)
    return msgspec.structs.replace(preset, values=clean)


def flatten(preset: Preset, library: Mapping[str, Preset]) -> Preset:
    """Expand a preset's ``inherits`` chain into one self-contained preset.

    Args:
        preset: The preset to expand.
        library: Available presets by name (built-in and user presets).

    Returns:
        A preset with the same name, kind and extensions, ``inherits=None``, and the
        values of every ancestor overlaid root-first, so the child's own values win.
        Values are merged, not validated; ``resolve`` validates the result.

    Raises:
        SettingError: If a parent is missing, has a different kind, the chain loops,
            or it is longer than ``MAX_INHERIT_DEPTH``.

    Complexity:
        O(depth x values).
    """
    chain = [preset]
    seen = {preset.name}
    current = preset
    while current.inherits is not None:
        parent = library.get(current.inherits)
        if parent is None:
            raise SettingError(
                "$.inherits", f"{current.name!r} inherits unknown preset {current.inherits!r}"
            )
        if parent.kind is not preset.kind:
            raise SettingError(
                "$.inherits",
                f"{current.name!r} ({current.kind}) cannot inherit {parent.name!r} ({parent.kind})",
            )
        if parent.name in seen:
            raise SettingError("$.inherits", f"inheritance loop through {parent.name!r}")
        if len(chain) >= MAX_INHERIT_DEPTH:
            raise SettingError(
                "$.inherits",
                f"inheritance chain of {preset.name!r} is deeper than {MAX_INHERIT_DEPTH}",
            )
        seen.add(parent.name)
        chain.append(parent)
        current = parent
    merged: dict[str, SettingValue] = {}
    for layer in reversed(chain):
        merged.update(layer.values)
    return msgspec.structs.replace(preset, inherits=None, values=merged)


@dataclass(frozen=True, slots=True)
class ResolvedSettings:
    """The effective value of every setting, and which layer supplied it.

    Context:
        The settings panel uses ``sources`` for the "modified" marker and
        ``value_below`` for per-setting reset and the help card's preset value
        (ui-spec "Setting rows"). Provenance is keyed by ``LayerKind``, not preset
        name: ``resolve`` allows one layer per kind, so the kind is unique, while
        display names can collide.

    Attributes:
        values: Effective value per setting key (read-only, covers the whole catalog).
        sources: The layer kind that set each key, or None for the built-in default.
        history: Per key, every value it took from the bottom of the stack up:
            ``(None, default)`` first, then ``(kind, value)`` for each layer that set it.
    """

    values: Mapping[str, SettingValue]
    sources: Mapping[str, LayerKind | None]
    history: Mapping[str, tuple[tuple[LayerKind | None, SettingValue], ...]]

    def __getitem__(self, key: str) -> SettingValue:
        return self.values[key]

    def is_overridden(self, key: str) -> bool:
        """True if any layer, not the built-in default, supplied this setting's value."""
        return self.sources[key] is not None

    def value_below(self, key: str, kind: LayerKind) -> SettingValue:
        """Return the value ``key`` would have without layer ``kind`` and everything above it.

        Context:
            Per-setting reset in the panel: removing the user's override in, say, the
            process layer returns the setting to this value.

        Args:
            key: A catalog setting key.
            kind: The layer to look beneath.

        Returns:
            The value from the highest layer strictly below ``kind`` that sets ``key``,
            or the built-in default.

        Raises:
            KeyError: If ``key`` is not in the catalog.
        """
        rank = _LAYER_RANK[kind]
        steps = self.history[key]
        result = steps[0][1]
        for layer_kind, value in steps[1:]:
            if layer_kind is None or _LAYER_RANK[layer_kind] >= rank:
                break
            result = value
        return result


def resolve(catalog: Catalog, layers: Sequence[Preset]) -> ResolvedSettings:
    """Fold a stack of presets over the built-in defaults.

    Context:
        The UI calls this whenever a preset is switched or a value edited; the slicer
        calls it once per object (with that object's override layer last).

    Args:
        catalog: The settings that exist, with their defaults.
        layers: Flattened presets (``inherits`` is None) in stacking order. At most one
            per ``LayerKind``, ordered machine, filament, process, project, object; any
            kind may be absent.

    Returns:
        The effective value, source kind and history of every catalog setting.

    Raises:
        ValueError: If a layer still has ``inherits`` set, or the layers are out of
            order or repeat a kind.
        SettingError: If a layer fails ``validate_preset``.

    Algorithm:
        Start from ``catalog.defaults()``; for each validated layer, overwrite its keys,
        record the layer's kind as their source and append to their history.

    Complexity:
        O(len(catalog) + total layer values).
    """
    values = dict(catalog.defaults())
    sources: dict[str, LayerKind | None] = dict.fromkeys(values)
    history: dict[str, list[tuple[LayerKind | None, SettingValue]]] = {
        k: [(None, v)] for k, v in values.items()
    }
    last_rank = -1
    for layer in layers:
        if layer.inherits is not None:
            raise ValueError(f"preset {layer.name!r} must be flattened before resolving")
        rank = _LAYER_RANK[layer.kind]
        if rank <= last_rank:
            raise ValueError(
                f"preset {layer.name!r} ({layer.kind}) is out of order; layers go "
                + " -> ".join(k.value for k in LayerKind)
                + ", at most one of each"
            )
        last_rank = rank
        for key, value in validate_preset(layer, catalog).values.items():
            values[key] = value
            sources[key] = layer.kind
            history[key].append((layer.kind, value))
    return ResolvedSettings(
        values=MappingProxyType(values),
        sources=MappingProxyType(sources),
        history=MappingProxyType({k: tuple(v) for k, v in history.items()}),
    )
