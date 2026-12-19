"""The settings the user is editing: selected presets plus unsaved changes.

Context:
    The settings panel's model (S4 step 4). For each preset kind it holds the selected
    preset and a dict of unsaved edits on top of it. The panel reads values, the
    "modified" marker (``is_modified``), and the per-setting reset target
    (``preset_value``) from here; the slicer will read ``resolved()``.

    An edit equal to the preset's value is dropped, so the orange dot means "differs
    from the preset", as ui-spec "Setting rows" requires. Saving turns the edits into
    a user preset that ``inherits`` the selected one and holds only the changes.

Invariants:
    ``resolved()`` always covers the whole catalog; ``is_modified(k)`` iff
    ``resolved()[k] != preset_value(k)``.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from anticline.settings.catalog import Catalog
from anticline.settings.library import PRESET_KINDS, PresetLibrary
from anticline.settings.presets import (
    PRESET_SCHEMA_VERSION,
    LayerKind,
    Preset,
    ResolvedSettings,
    resolve,
)
from anticline.settings.schema import Scope, SettingValue

KIND_FOR_SCOPE: Final[Mapping[Scope, LayerKind]] = MappingProxyType(
    {
        Scope.MACHINE: LayerKind.MACHINE,
        Scope.FILAMENT: LayerKind.FILAMENT,
        Scope.PROCESS: LayerKind.PROCESS,
    }
)
"""The preset kind that owns each setting scope."""

DEFAULT_PRESETS: Final[Mapping[LayerKind, str]] = MappingProxyType(
    {
        LayerKind.MACHINE: "Bambu Lab A1 mini 0.4 nozzle",
        LayerKind.FILAMENT: "Generic PLA",
        LayerKind.PROCESS: "0.20mm Standard",
    }
)
"""The built-in preset a fresh session selects per kind (A1 mini / Generic PLA).

Explicit, not "the first name": presets list alphabetically, so adding Generic ASA
(Qidi Plus 4, 2026-12-11) made a fresh install default to ASA, which the A1 mini's
80 degC bed limit then refused at export (found by the test-writer, 2026-12-12).
"""


def default_preset(library: PresetLibrary, kind: LayerKind) -> str:
    """The preset a session falls back to for ``kind``.

    Returns:
        ``DEFAULT_PRESETS[kind]`` if the library has it, else the kind's first name.
    """
    names = library.names(kind)
    preferred = DEFAULT_PRESETS.get(kind)
    return preferred if preferred in names else names[0]


class SettingsSession:
    """Selected presets and unsaved edits.

    Args:
        catalog: The settings that exist.
        library: Available presets.
        selected: Preset name per kind; missing or unknown names fall back to
            ``default_preset`` (the built-in A1 mini / Generic PLA defaults).
    """

    def __init__(
        self, catalog: Catalog, library: PresetLibrary, selected: Mapping[str, str] | None = None
    ) -> None:
        self.catalog = catalog
        self.library = library
        wanted = selected or {}
        self._selected: dict[LayerKind, str] = {}
        for kind in PRESET_KINDS:
            names = library.names(kind)
            name = wanted.get(kind.value)
            self._selected[kind] = name if name in names else default_preset(library, kind)
        self._edits: dict[LayerKind, dict[str, SettingValue]] = {kind: {} for kind in PRESET_KINDS}
        self._base_cache: ResolvedSettings | None = None
        self._cache: ResolvedSettings | None = None

    # ------------------------------------------------------------------ presets
    def selected(self, kind: LayerKind) -> str:
        """Name of the selected preset of ``kind``."""
        return self._selected[kind]

    def selected_names(self) -> dict[str, str]:
        """Selected preset per kind, keyed by kind value (for ``UserPrefs.presets``)."""
        return {kind.value: name for kind, name in self._selected.items()}

    def select(self, kind: LayerKind, name: str) -> None:
        """Switch to another preset; unsaved edits of that kind are discarded.

        Raises:
            KeyError: If the library has no such preset.
        """
        self.library.entry(kind, name)
        self._selected[kind] = name
        self._edits[kind].clear()
        self._invalidate()

    def set_library(self, library: PresetLibrary) -> None:
        """Replace the library (after saving); keeps selections that still exist."""
        self.library = library
        for kind in PRESET_KINDS:
            if self._selected[kind] not in library.names(kind):
                self._selected[kind] = default_preset(library, kind)
        self._invalidate()

    # ------------------------------------------------------------------ values
    def _layers(self, *, with_edits: bool) -> list[Preset]:
        layers = []
        for kind in PRESET_KINDS:
            base = self.library.flattened(kind, self._selected[kind])
            if with_edits and self._edits[kind]:
                values = dict(base.values)
                values.update(self._edits[kind])
                base = Preset(
                    schema_version=PRESET_SCHEMA_VERSION, name=base.name, kind=kind, values=values
                )
            layers.append(base)
        return layers

    def resolved(self) -> ResolvedSettings:
        """Effective value of every setting, edits included."""
        if self._cache is None:
            self._cache = resolve(self.catalog, self._layers(with_edits=True))
        return self._cache

    def preset_resolved(self) -> ResolvedSettings:
        """Effective values from the selected presets alone (the reset targets)."""
        if self._base_cache is None:
            self._base_cache = resolve(self.catalog, self._layers(with_edits=False))
        return self._base_cache

    def value(self, key: str) -> SettingValue:
        """Current value of ``key``."""
        return self.resolved()[key]

    def preset_value(self, key: str) -> SettingValue:
        """Value of ``key`` in the selected presets, i.e. where reset returns it."""
        return self.preset_resolved()[key]

    def is_modified(self, key: str) -> bool:
        """True if ``key`` has an unsaved edit (it differs from the preset)."""
        return key in self._edits[KIND_FOR_SCOPE[self.catalog[key].scope]]

    def edits(self, kind: LayerKind) -> Mapping[str, SettingValue]:
        """Unsaved edits of one kind (read-only view)."""
        return MappingProxyType(self._edits[kind])

    def set_value(self, key: str, raw: object) -> SettingValue:
        """Validate and apply an edit.

        Args:
            key: A catalog setting key.
            raw: The new value (``SettingDef.coerce`` rules).

        Returns:
            The canonical value now in effect.

        Raises:
            KeyError: If ``key`` is unknown.
            SettingError: If ``raw`` is invalid (nothing changes).
        """
        definition = self.catalog[key]
        value = definition.coerce(raw, json_path=f"$.values.{key}")
        edits = self._edits[KIND_FOR_SCOPE[definition.scope]]
        if value == self.preset_value(key):
            edits.pop(key, None)
        else:
            edits[key] = value
        self._cache = None
        return value

    def reset(self, key: str) -> SettingValue:
        """Drop the edit of ``key``; returns the preset value now in effect."""
        self._edits[KIND_FOR_SCOPE[self.catalog[key].scope]].pop(key, None)
        self._cache = None
        return self.preset_value(key)

    def as_preset(self, kind: LayerKind, name: str) -> Preset:
        """A user preset holding the edits of ``kind`` on top of the selected preset.

        Args:
            kind: Which preset kind to save.
            name: The new preset's name.

        Returns:
            ``Preset(inherits=selected(kind), values=edits(kind))``.
        """
        return Preset(
            schema_version=PRESET_SCHEMA_VERSION,
            name=name,
            kind=kind,
            inherits=self._selected[kind],
            values=dict(self._edits[kind]),
        )

    def _invalidate(self) -> None:
        self._cache = None
        self._base_cache = None
