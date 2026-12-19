# Overlay panel spike: floating Qt panel over the pygfx viewport

Throwaway spike, 2026-12-05. Code is in `spikes/overlay_panel/` (`demo.py`, `results.json`, `results_novsync.json`, two screenshots). Not committed. Installed versions: pygfx 0.18.0, wgpu 0.33.0, rendercanvas 3.0.1, PySide6 6.12.0. Machine: RTX 3070 (Vulkan), one 120 Hz display at 250 % scale, Windows 11.

## What was built
- `QMainWindow` with a `QRenderWidget` (`present_method="screen"`, high-performance adapter, rendercanvas Qt loop), the 180x180 grid and the 2 M-segment toolpath from the viewport spike.
- `FloatingPanel`: a separate top-level `QWidget` (`Qt.Tool | Qt.FramelessWindowHint`, owned by the main window, `WA_TranslucentBackground`). It is painted by hand: a rounded rect, alpha 205, a faint border and a soft ring of translucent edge. It holds four collapsible sections (flat title bar plus body of spinboxes and combos). The root layout uses `SetFixedSize`, so the window always equals its content, and collapsing shrinks the window itself.
- Tracking is an event filter on the main window and the canvas (Move, Resize, Show, Hide, WindowStateChange). It calls `panel.move(canvas.mapToGlobal(...))` synchronously, with no timer polling.
- FPS and GPU overlay: a `gfx.Text` in a second scene with `gfx.ScreenCoordsCamera` (origin bottom-left, y up). It is rendered after the main scene with `render(..., flush=False)` followed by `render(overlay, flush=True)`. It is repositioned each frame from the canvas logical size; the text is updated every 20 frames from the median interval.
- `--autotest` (about 15-22 s total): 300 orbit frames each for panel expanded, collapsed, hidden, and collapsed with no overlay. It then runs the geometry, hit-test, style and keyboard checks, and writes `results.json`.

## Results (automated, on this machine)

| Check | Result | Evidence |
|---|---|---|
| Translucency and rounded corners over the live viewport (DWM) | PASS | Screenshots show grid and toolpath through the panel. The panel is a layered window (`WS_EX_LAYERED`). |
| Click on panel goes to panel | PASS | `WindowFromPoint` at the panel centre and inside the soft edge returns the panel HWND. |
| Click on the transparent corner or around or below the panel goes to the viewport | PASS | The fully transparent corner pixel, the area to the right and the area below the collapsed panel all return the canvas HWND (click-through works without `setMask`). |
| Collapsed panel leaves the viewport clickable | PASS | The window is only the title bars tall (375 px at 2.5x), and the area below it hit-tests to the canvas. |
| Spinbox typing | PASS | After `activateWindow()` the panel was the active window, the spinbox had focus, and typing "7" gave "7". |
| Main-window shortcuts while the panel has focus | PASS | A `WindowShortcut` (F2) and an `ApplicationShortcut` (F3) both fired with the panel's spinbox focused. Qt treats an owned window as part of its owner's shortcut scope. |
| Taskbar and Alt-Tab show one entry | PASS (style check) | The panel has `WS_EX_TOOLWINDOW`, no `WS_EX_APPWINDOW`, and the owner is the main HWND. The only taskbar-eligible window in the process is the main one. |
| Tracking during move (30 steps) and resize (20 steps) | PASS | After each step's `processEvents()` the panel was within 1 px of the target, checked in Qt and with Win32 rects. |
| Lag | PASS (zero frames) | The panel position is already correct immediately after `win.move()` returns, because the Move event is delivered synchronously. The residual lag is DWM presenting the owner and the owned window in separate compositions, which is at most one frame. This is not visible in an automated test (see manual checklist). |
| Maximise, restore | PASS | Panel follows to the canvas top-left (within 1 px). The canvas grew to 3840x1985 px. |
| Minimise, restore | PASS | The panel hides on minimise (Qt hides owned windows with the owner, and the filter also hides it) and returns at the right place. |
| Snap, other monitor, mixed DPI | NOT TESTED | Only one screen was present. Snap needs real input. See the checklist. |
| pygfx text overlay works | PASS | Adapter name, fps and ms render bottom-right (screenshots). |
| Overlay cost | PASS, immeasurable | See the table below. |

### Frame time (2 M segments, 3250x2108 px canvas, 300 frames per phase)

Interval median / p95 in ms (draw-callback start to next start):

| Phase | vsync on (120 Hz) | vsync off |
|---|---|---|
| Panel expanded + overlay | 8.53 / 10.06 | 8.31 / 9.63 |
| Panel collapsed + overlay | 8.54 / 10.02 | 8.44 / 9.68 |
| Panel hidden + overlay | 8.52 / 9.81 | 8.52 / 9.65 |
| Collapsed, no overlay | 8.53 / 9.86 | 8.50 / 9.63 |

- The vsync-off run is the real signal (the 2 M segments are GPU-bound at about 8.4 ms, in line with the ADR-0003 orbit median of 9.6 ms at a similar canvas size). Panel shown, collapsed and hidden are the same within noise, and the text overlay adds nothing measurable (+/- 0.1 ms).
- The 99 ms maxima in the expanded and collapsed phases are the screenshot `grabWindow` call, not the panel. The hidden-phase max is 10.8 ms.
- `cpu_overlay` in `results.json` (7-9 ms) is not overlay cost: the second `render(flush=True)` is where the present waits. The scene CPU time with an overlay is 0.7 ms, versus 10 ms when the first render presents.
- The Windows compositor treats the layered panel as a normal overlay surface, so the swapchain presents as before. ADR-0003 condition 1 (screen present, about 8-10 ms) holds with the panel up.

## Problems and workarounds
1. **`WindowFromPoint` needs argtypes** (a ctypes issue, not a Qt one): without `argtypes` it returned garbage. Fixed in the test code only.
2. **The window can exceed the screen at 250 % DPI.** The first run used a 1300x850 logical window on a 1536x864 logical screen, which pushed the bottom-right overlay behind the taskbar. Not a bug; the demo now opens at 900x560.
3. **Tall panel versus short window:** the panel is not clipped to the canvas. If the window is shorter than the expanded panel, the panel overhangs the window. The real UI needs a max height (canvas height minus margins) and an inner `QScrollArea`. Not built here.
4. **Hard-edged mask not needed.** Fully transparent pixels were click-through on this machine without `setMask`. If a future Qt or driver changes that, add `setMask` of the rounded region.
5. **Soft shadow edge is hand-painted** (rings of alpha); `Qt.NoDropShadowWindowHint`-style system shadows are not used.

## Not automatable (owner's hands-on checks)
- Real mouse drag of the title bar and resize edges (perceived lag, tearing of the panel versus canvas).
- Win+Left/Right snap, Win+Up/Down, snap layouts from the maximise button.
- Dragging between monitors of different DPI (only one screen here).
- Real Alt-Tab and taskbar preview thumbnail; the panel staying above the main window but not above other apps' windows.
- Clicking the panel and then pressing a shortcut key: whether the main window's title bar looks inactive while the panel is active.
- Mouse wheel and orbit exactly at the panel edge.

## Recommendation
**Use the overlay window.** Every automated criterion passed, the frame-time impact is zero within noise, and it honours ADR-0003 condition 2 (no child widget over the canvas) because the panel is a separate top-level window, not a child. The fallback (a docked panel beside the canvas with animated collapse) is needed only if the owner's hands-on check finds visible lag or DPI problems during drag or monitor changes. Production work: a max height with a scroll area, an animated collapse (resize the window in steps), and a re-test of snap and mixed-DPI.

## 5-minute hands-on checklist
From the repo root:

```
uv run python spikes/overlay_panel/demo.py
```
(`uv` is also at `C:\Users\<user>\AppData\Local\Microsoft\WinGet\Packages\astral-sh.uv_Microsoft.Winget.Source_8wekyb3d8bbwe\uv.exe`.)

1. Orbit (left-drag) and zoom (wheel) the viewport. Confirm the toolpath shows through the panel and the corners are rounded.
2. Click each section title bar: they should collapse to flat bars and the panel should shrink. Collapse all, then click and orbit in the space below the bars.
3. Click into a spinbox and type a number; use the arrow keys. Check that the main window title bar still looks active while you type.
4. Drag the main window by its title bar quickly, then drag a resize edge. Watch whether the panel trails by a frame or flickers.
5. Win+Left, Win+Right, Win+Up, then restore; minimise and restore from the taskbar.
6. If you have a second monitor with a different scale, drag the window across it and check the panel size and position afterwards.
7. Alt-Tab: only one entry should appear. Switch to another app: the panel should not float above it.
8. Check the bottom-right text (GPU name, fps, ms) updates and stays in the corner when you resize.

## Owner hands-on result (2026-12-05)

**Pass, with two fixes for S4:**
- Orbit/zoom through the panel, collapse and click-through, spinbox typing, Alt-Tab: all fine.
- **FPS/GPU overlay:** looks good. It never dropped below **90 fps** with SolidWorks open and Fusion starting at the same time.
- **Fix 1: snap/maximise.** The panel briefly jumps outside the window bounds before settling, because it follows the window's intermediate geometry during the OS animation. Fix: on a window-state change, hide the panel, re-place it once the geometry has been stable for one event-loop pass (a short single-shot timer after the last resize), then show it.
- **Fix 2: short window.** When the window is shorter than the expanded panel, the panel hangs below the window. Fix (already planned): max height = viewport height minus margins, with an inner scroll area.
- **Not tested:** mixed-DPI and second-monitor behaviour (single-display machine). The owner will test it with a projector.
