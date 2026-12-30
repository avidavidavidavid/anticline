"""Design tokens from the signed-off mockup (ui-spec, canvas v21) and the Qt stylesheet.

Context:
    PLAN S4: "carry the mockup's design tokens (colours, radii, spacing, type) into a
    Qt stylesheet". Anticline is dark only (owner decision). Every colour the UI uses
    comes from ``Tokens`` so a later tweak happens in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources


@dataclass(frozen=True, slots=True)
class Tokens:
    """Colours (hex or rgba strings), radii and sizes in logical pixels."""

    bg: str = "#0F1113"
    """Top bar and window background, the darkest surface."""
    surface: str = "#1E2126"
    """Inputs and buttons."""
    surface_hover: str = "#262A30"
    border: str = "#2C3138"
    divider: str = "#1B1E22"
    panel_fill_rgba: tuple[int, int, int, int] = (30, 30, 30, 240)
    """Floating panel fill, painted translucent over the viewport. Matches the colour of
    the panel's contents (#1E1E1E) so the inside reads as one flat surface (owner review)."""
    panel_edge: str = "rgba(255, 255, 255, 18)"
    text: str = "#E6E8EB"
    text_muted: str = "#9AA3AD"
    text_dim: str = "#8A929B"
    heading: str = "#C9CED4"
    accent: str = "#2FB67C"
    accent_text: str = "#0F1113"
    modified: str = "#F0A030"
    modified_value: str = "#F0C27A"
    """Text colour of a value that differs from its preset."""
    axis_x: str = "#E5534B"
    axis_y: str = "#3FB950"
    axis_z: str = "#4C8DFF"
    viewport_top: str = "#16191D"
    viewport_bottom: str = "#0C0E10"
    plate: str = "#1D2125"
    grid: str = "#2B3139"
    radius: int = 6
    panel_radius: int = 12
    panel_width: int = 374
    top_bar_height: int = 44
    font_family: str = "Segoe UI Variable, Segoe UI, Inter, sans-serif"
    font_size_px: int = 13


TOKENS = Tokens()


def chevron_path() -> str:
    """Forward-slash path of the dropdown chevron asset, for use in a QSS ``url()``."""
    path = resources.files("anticline.ui") / "assets" / "chevron_down.svg"
    return str(path).replace("\\", "/")


def stylesheet(t: Tokens = TOKENS) -> str:
    """Return the application-wide Qt stylesheet for the dark theme.

    Args:
        t: Design tokens.

    Returns:
        A QSS string. Widgets opt into special looks with ``objectName`` (``TopBar``,
        ``Tab``, ``CompactTabs``, ``SliceButton``, ``OutputButton``, ``PanelHeader``,
        ``PanelBody``). Top-bar file buttons paint themselves from the tokens.
    """
    chevron = chevron_path()
    return f"""
* {{ font-family: {t.font_family}; font-size: {t.font_size_px}px; color: {t.text}; }}
QMainWindow, QWidget#Central {{ background: {t.bg}; }}
QWidget#TopBar {{ background: {t.bg}; border-bottom: 1px solid {t.divider}; }}
QFrame#NoticeBar {{ background: {t.surface}; border: 0; border-left: 4px solid {t.modified};
    border-bottom: 1px solid {t.divider}; }}
QFrame#NoticeBar QLabel {{ color: {t.modified_value}; }}
QFrame#UpdateNotice {{ background: {t.surface}; border: 0; border-left: 4px solid {t.accent};
    border-bottom: 1px solid {t.divider}; }}
QFrame#UpdateNotice QLabel {{ color: {t.text}; }}
QToolButton#NoticeAction {{ background: transparent; border: 1px solid {t.border};
    border-radius: 6px; color: {t.text}; padding: 0 10px; min-height: 22px; }}
QToolButton#NoticeAction:hover {{ background: {t.surface_hover}; }}
QToolButton#NoticeClose {{ background: transparent; border: 0; border-radius: 4px;
    color: {t.text_muted}; font-size: 16px; min-width: 22px; min-height: 22px; }}
QToolButton#NoticeClose:hover {{ background: {t.surface_hover}; color: {t.text}; }}
QFrame#PrinterStrip {{ background: {t.surface}; border: 0;
    border-bottom: 1px solid {t.divider}; }}
QFrame#PrinterCard {{ background: {t.surface}; border: 1px solid {t.border};
    border-radius: {t.panel_radius}px; }}
QFrame#PrinterCard QLineEdit {{ background: {t.bg}; }}
QPushButton#CardButton {{ background: {t.accent}; color: {t.accent_text}; border: 0;
    border-radius: {t.radius}px; padding: 0 16px; min-height: 30px; font-weight: 600; }}
QPushButton#CardButton:disabled {{ background: {t.border}; color: {t.text_dim}; }}
QLabel#AppName {{ font-weight: 600; font-size: 14px; }}
QToolButton#CompactTabs {{ background: transparent; border: 0; border-bottom: 2px solid {t.accent};
    color: {t.text}; font-weight: 600; padding: 0 26px 0 14px; min-height: 42px; }}
QToolButton#CompactTabs::menu-indicator {{ subcontrol-origin: padding;
    subcontrol-position: center right; right: 8px; }}
QPushButton#Tab {{ background: transparent; border: 0; border-bottom: 2px solid transparent;
    color: {t.text_muted}; padding: 0 16px; min-height: 42px; }}
QPushButton#Tab:checked {{ color: {t.text}; font-weight: 600;
    border-bottom: 2px solid {t.accent}; }}
QPushButton#Tab:hover:!checked {{ color: {t.text}; }}
QToolButton#SliceButton {{ background: {t.accent}; color: {t.accent_text}; border: 0;
    border-radius: {t.radius}px; padding: 0 38px 0 14px; min-height: 30px; font-weight: 600; }}
QToolButton#SliceButton:disabled {{ background: {t.border}; color: {t.text_dim}; }}
QToolButton#SliceButton::menu-button {{ border: 0; border-left: 1px solid {t.accent_text};
    width: 24px; }}
QToolButton#OutputButton {{ background: transparent; border: 1px solid {t.border};
    border-radius: {t.radius}px; color: {t.text_dim}; padding: 0 36px 0 12px; min-height: 28px; }}
QToolButton#OutputButton:enabled {{ color: {t.text}; }}
QToolButton#OutputButton::menu-button {{ border: 0; border-left: 1px solid {t.border};
    width: 26px; }}
QMenu {{ background: {t.surface_hover}; border: 1px solid {t.border}; padding: 6px; }}
QMenu::item {{ padding: 6px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {t.surface}; }}
QMenu::item:disabled {{ color: {t.text_dim}; }}
QToolTip {{ background: {t.surface_hover}; color: {t.heading}; border: 1px solid {t.border};
    padding: 6px 8px; }}
QPushButton#PanelHeader {{ background: transparent; border: 0; text-align: left;
    padding: 0 12px; min-height: 38px; font-weight: 600; color: {t.text}; }}
QPushButton#PanelHeader:hover {{ background: rgba(255, 255, 255, 10); }}
QWidget#PanelBody {{ background: transparent; }}
QLabel#Caption {{ color: {t.text_dim}; font-size: 12px; }}
QLabel#FieldLabel {{ color: {t.text_muted}; font-size: 11px; }}
QComboBox, QLineEdit, QAbstractSpinBox {{ background: {t.surface}; color: {t.text};
    border: 1px solid {t.border}; border-radius: {t.radius}px; padding: 2px 8px; }}
QAbstractSpinBox QLineEdit {{ background: transparent; border: 0; padding: 0; margin: 0; }}
/* Hidden step buttons must still be laid out at the border, or Qt squeezes the
   number field to 1 px once the spin box is styled (owner: "inputs are broken"). */
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 0px; height: 0px;
    border: 0; subcontrol-origin: border; }}
QAbstractSpinBox[modified="true"], QComboBox[modified="true"] {{ color: {t.modified_value};
    border-color: #5A4A2E; }}
QAbstractSpinBox[error="true"], QComboBox[error="true"] {{ border: 1px solid {t.axis_x}; }}
QComboBox {{ padding-right: 24px; }}
/* The arrow zone is transparent and borderless, so nothing square pokes past the
   rounded corner (owner review); the chevron is our own icon. */
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right;
    width: 20px; border: 0; background: transparent; }}
QComboBox::down-arrow {{ image: url("{chevron}"); width: 10px; height: 10px; }}
QComboBox QAbstractItemView {{ background: {t.surface}; color: {t.text};
    selection-background-color: {t.surface_hover}; border: 1px solid {t.border}; }}
QListWidget {{ background: transparent; border: 0; }}
QListWidget#ObjectList {{ background: rgba(0, 0, 0, 40); border: 1px solid {t.border};
    border-radius: {t.radius}px; padding: 2px; }}
QListWidget::item {{ padding: 4px 6px; border-radius: 4px; }}
QListWidget::item:selected {{ background: {t.surface}; color: {t.text}; }}
QScrollArea {{ background: transparent; border: 0; }}
/* The viewport and content widget inside a scroll area paint nothing, so the panel's
   rounded fill is the only surface (no inner rectangle in the corners). */
QScrollArea > QWidget, QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar::handle:vertical {{ background: rgba(154, 163, 173, 90); border-radius: 4px;
    min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: rgba(154, 163, 173, 140); }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
"""
