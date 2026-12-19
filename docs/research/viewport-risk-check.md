# S1 viewport risk check: pygfx + PySide6

Date: 2026-12-05. Throwaway spike code: `spikes/viewport/` (`demo.py`, `pyproject.toml`, `uv.lock`, `results*.json`, `shot*.png`). Decision under test: ADR-0003.

**Verdict: PASS on all four criteria. Confirm pygfx.** One must-know caveat: rendercanvas's Qt backend defaults to a CPU-readback "bitmap" present that fails the 60 fps criterion. The app has to request `present_method="screen"` (see Findings).

## Environment

| Item | Value |
|---|---|
| OS | Windows 11 Home 10.0.26300 |
| CPU / RAM | Ryzen 9 7950X, 64 GB |
| Display | 3840x2160 @ 120 Hz (vsync period 8.3 ms); the canvas rendered at 2835x2108 physical px (about 6 Mpx, HiDPI scaling) |
| GPU used | **NVIDIA GeForce RTX 3070**, wgpu backend **Vulkan**, driver 610.60 (Windows driver 32.0.16.1060). The AMD Radeon iGPU and the Microsoft Basic Render Driver (CPU) were enumerated but not used |
| Python | 3.13 (uv-managed venv in `spikes/viewport/.venv`) |
| Packages (exact) | pygfx 0.18.0, wgpu 0.33.0, rendercanvas 3.1.0, pylinalg 0.6.8, PySide6-Essentials 6.12.1 (shiboken6 6.12.1), numpy 2.5.5, cadquery-ocp-novtk 8.0.1.1.0 (cp313 win wheel exists), pyinstaller 6.22.3 (hooks-contrib 2026.10), uv 0.13.13 |

Adapter selection: `wgpu.gpu.request_adapter_sync(power_preference="high-performance")` returned the RTX 3070/Vulkan. The demo then pins it with `pygfx.renderers.wgpu.select_adapter(adapter)` and logs `adapter.info`. Without an explicit choice, the default would probably also have been the 3070 on this machine (adapter list is ordered Vulkan first, and the 3070 is first). The explicit call is cheap insurance on laptops and other dual-GPU boxes. `PYGFX_WGPU_ADAPTER_NAME` can also override it.

## ADR-0003 pass criteria

Workload: 2,000,000 line segments (4M vertices, float32 positions plus per-vertex RGB, about 96 MB of vertex data) in 259 layers of 0.2 mm, a 100x100 mm zig-zag block. It is dense: every layer is 250 passes of 0.4 mm gap, so there is heavy overdraw. Lines are 1.5 px screen-space. Window canvas is about 6 Mpx. 300 frames per phase, 40 warm-up frames discarded. Times are the interval between consecutive draw callbacks, which includes the present and vsync wait.

| # | Criterion | Result | Numbers |
|---|---|---|---|
| 1 | Clean embedding in a PySide6 main window | **PASS** | `QRenderWidget` from `rendercanvas.qt` is an ordinary QWidget placed in a `QHBoxLayout` next to a side panel (QSlider and labels), inside a `QMainWindow`. The labels update live. No hacks needed beyond the event-loop and present-method notes below |
| 2a | Orbit at >= 60 fps (screen present, vsync on) | **PASS** | median 9.6 ms (about 104 fps), p95 12.6 ms, max 13.1 ms (`results.json`) |
| 2b | Playhead scrub <= 16 ms per frame, no buffer re-upload | **PASS** | frame median 8.4 ms, p95 11.5, max 12.7 ms. The CPU cost of one scrub step (setting `draw_range`) is **0.01 ms median, 0.02 ms p95**. During the 300 scrub frames `queue.write_buffer` was called 903 times totalling **95 KB** (small uniform buffers, about 317 B/frame) against 96 MB of geometry, so there was no geometry re-upload |
| 3 | STEP part via OCP renders next to the toolpath | **PASS** | `STEPControl_Reader` -> `BRepMesh_IncrementalMesh` -> 42 verts / 24 tris, bbox (-5,-5,0)..(5,5,10) = the 10 mm cube, z 0-10 as expected. Rendered as `gfx.Mesh` with flat-shaded standard material (see `shot.png`). STEP import took about 420 ms (mostly first-use OCP load) |
| 4 | PyInstaller onedir launches and renders | **PASS** | `dist/demo/demo.exe --autotest` renders and finishes. Orbit median 9.2 ms, p95 12.4 ms; scrub median 8.4 ms, p95 11.5 ms. **Cold start (process creation -> first frame submitted): 2.4-3.7 s** across 6 runs (typically about 2.7 s; the first run after a fresh build was slowest). Dist size 315 MB (informational) |

Source-run cold start was 2.5-2.8 s, about the same as the exe, so the time is dominated by imports plus wgpu device and pipeline creation, not by PyInstaller unpacking.

### Is the number honest?

- **Continuous redraws** were forced (`update_mode="continuous"`, `max_fps=1000`).
- **Vsync did not cap the result.** The panel is 120 Hz (8.3 ms) and the measured medians (9.6 orbit, 8.4 scrub) are not at a vsync multiple. They were repeated with `--no-vsync`: orbit 10.1 ms, scrub 6.0 ms (median). The orbit phase is GPU-bound (full 2M segments at 6 Mpx).
- **With `--sync`** (wait for `queue.on_submitted_work_done` each frame, vsync off), true GPU-completed frame time: orbit **11.1 ms** median (p95 13.1, max 13.7), scrub **6.6 ms** median (p95 12.3, max 13.3). So orbit at about 90 fps even when measured end-to-end through GPU completion. The scrub phase gets cheaper as the playhead moves left, since fewer segments are drawn, and its worst frames (full range) are about the same as the orbit frames.
- **CPU vs total**: in screen-present mode the draw callback itself blocks about 8-11 ms (it waits for the swapchain), so "CPU cost" has to be read from the isolated update step: camera update 0.2 ms, scrub (draw_range) 0.01 ms.
- **Caveats**: single machine, one GPU, a 4K panel at about 1.5x scaling. The 2M-segment block is synthetic. The measurements are not a stress test for travel moves, transparency, or the moving toolhead mesh. There was one 32 ms outlier in one orbit run (first frames after warm-up) and none in the final runs.

### The present-method trap (important)

rendercanvas 3.1.0's Qt backend **defaults to `bitmap` present**: the frame is rendered on the GPU, read back to the CPU and handed to Qt as an image. In `qt.py::_rc_get_present_info` this is deliberate ("to avoid problems ... defaults to 'bitmap'"). Measured on this workload:

| Present | Orbit median / p95 | Scrub median / p95 | CPU in draw callback |
|---|---|---|---|
| `screen` (wgpu swapchain on the widget's HWND) | 9.6 / 12.6 ms | 8.4 / 11.5 ms | 8-9 ms (waits on GPU) |
| `bitmap` (default) | **21.0 / 23.6 ms (about 47 fps, FAILS)** | 16.9 / 22.4 ms (FAILS) | 1.6 ms |

So with the default the criteria would have failed, and the failure would have been blamed on pygfx. Passing `present_method="screen"` to `QRenderWidget(...)` fixes it. The widget then sets `WA_PaintOnScreen` and gets its own native window. On Windows that worked with no visible problem here, but the upstream comment says Qt compositing can misbehave in some cases (overlapping widgets, transparency, Linux/Wayland). **Watch item**: do not overlay Qt widgets on top of the canvas (HUD/ViewCube must be drawn in pygfx, not as child QWidgets), and re-test the screen path on resize, dock/undock, and multi-monitor.

## Scrubbing approach

**`Buffer.draw_range` works in pygfx 0.18.0. No custom shader was needed.** With `LineSegmentMaterial` the line shader reads `geometry.positions.draw_range = (offset, size)` in vertices and turns it into the draw call's vertex count (`lineshader.py: _get_n` -> `get_render_info` -> `"indices": (size, ...)`, where each segment is 6 vertices of a triangle strip quad). Changing it only changes the draw-call arguments; nothing is re-uploaded. The per-vertex colour buffer shares the same index range, so it follows automatically.

```python
geom = gfx.Geometry(positions=pos, colors=col)      # pos, col: float32 (2N,3), segment pairs in sequence order
mat  = gfx.LineSegmentMaterial(thickness=1.5, color_mode="vertex", aa=False)
line = gfx.Line(geom, mat)

def set_playhead(n_segments):                       # sequence order == array order
    geom.positions.draw_range = (0, 2 * n_segments) # offset, size in VERTICES (2 per segment)
```

Notes:
- `draw_range` is `(origin, size)` in items, validated (`origin + size <= nitems`). The setter bumps the buffer's `rev` (so a render-info refresh happens) but does not call `update_range`, so no upload is scheduled. Verified by counting `queue.write_buffer` (95 KB over 300 scrub frames, all uniforms).
- Segment mode requires an even size; always pass `2*n`.
- Limitation: `draw_range` is a **contiguous prefix/window** only. It cannot express "hide everything past time T while also showing only layer k", per-feature filtering, or a fractional last segment (partial extrusion near the toolhead). Those still need the shader-uniform route from PLAN 4.4 (a custom WGSL material, or pygfx's line shader extension hooks). `draw_range=(offset, size)` also gives "show only layers a..b" for free. Interpolating the last segment can be done by overwriting one vertex (a 12-byte `update_range`).
- Line mode `LineMaterial` (continuous polyline) also honours `draw_range`, but NaN-gap handling for travels means segment mode is the more natural fit for the toolpath IR.
- Caveat for the future toolhead/"current position" marker: draw it as a separate small object positioned from CPU-side data.

## Other API findings

- `QRenderWidget` (not `QRenderCanvas`, which is a top-level window) is the class to embed. Pass `update_mode="continuous"`, `vsync=...`, `present_method="screen"`.
- **The event loop must be `rendercanvas.qt.loop.run()`**, not `QApplication.exec()`. With plain `app.exec()` the rendercanvas scheduler never ran and zero frames were drawn, with no error. Stop with `loop.stop()`.
- **Show the window and `app.processEvents()` before creating `gfx.WgpuRenderer(canvas)`.** Otherwise the canvas has zero physical width and the surface may be created before the native window exists.
- `gfx.Grid(None, gfx.GridMaterial(...), orientation="xy")`: the `orientation` argument is required, the geometry must be `None`, and the grid is 1x1 so scale it to 180 for the plate. `infinite=False` is needed for a finite plate.
- `gfx.OrbitController(camera, register_events=renderer)` works for mouse use, and `controller.rotate((dx, dy), rect)` is usable for scripted orbits (used by the autotest).
- OCP: `TopoDS.Face(shape)` is the cast (not `Face_s` as in older bindings). `BRep_Tool.Triangulation_s(face, loc)` and `tri.Node(i)` / `tri.Triangle(i).Get()` work with 1-based indexing; flip triangle winding when `face.Orientation() != TopAbs_FORWARD`.
- `renderer.snapshot()` returns an RGBA array (used for `shot.png`).
- Harmless noise: at startup, `Exception ignored in WorldObject.__del__ ... 'Grid' object has no attribute '_global_id'` is printed when the Grid constructor raises (only when constructed incorrectly). Not seen in the working configuration after the fix.

## PyInstaller

Command (from `spikes/viewport/`):

```
uv run pyinstaller --noconfirm --onedir --name demo --add-data "../../3d_models/10mm_Orientation_Test_Cube.STEP;." demo.py
```

Build time about 45 s. **No custom hooks, `--hidden-import`s or `--collect-*` flags were needed**: pyinstaller-hooks-contrib 2026.10 covered everything.
- wgpu native library (`wgpu_native-release.dll`) and pygfx WGSL shader files and pylinalg were collected automatically (shader rendering works in the exe).
- OCP's DLLs (cadquery-ocp-novtk) were collected automatically. The STEP import worked in the exe.
- PySide6 platform plugins (`qwindows.dll`) were collected by the built-in Qt hook, and the window opens.
- The only manual item is the data file (the test STEP), supplied via `--add-data` and found via `sys._MEIPASS` (demo.py falls back to `3d_models/` when run from source).
- Dist is 315 MB (OCP and Qt dominate). Not optimised, informational only.
- A stale `dist/` and `build/` are gitignored. The exe writes `results.json` next to itself by default (override with `--out`).

## Problems encountered

1. `uv add pyside6` pulled the full PySide6 including WebEngine (huge). Switched to `pyside6-essentials`. Removing the full wheel clobbered shared Qt files, causing `ImportError: DLL load failed while importing QtCore`; fixed with `uv sync --reinstall-package pyside6-essentials --reinstall-package shiboken6`. A fresh `uv sync` from `uv.lock` is unaffected.
2. Zero frames drawn (silent) with `QApplication.exec()`; needed `rendercanvas.qt.loop.run()`.
3. Zero-width canvas / bitmap present when the renderer was created before the window was shown.
4. Default Qt present method is bitmap, which fails criterion 2 (see above).
5. OCP API name differences (`TopoDS.Face`), `Grid` requiring `orientation`.
6. The `GetProcessTimes` ctypes call needed explicit `argtypes`/`restype` to give a valid process start time for the cold-start figure.
7. Unrelated: git shows pre-existing changes under `3d_models/` (wave_surface, collision_surface_test). Not touched by this spike.

## Recommendation

**Confirm pygfx (ADR-0003 stands); no superseding ADR needed.** Reasons:
- 2M segments orbit at about 104 fps (p95 12.6 ms) and scrub at 8.4 ms median / 12.7 ms max, about 25-45 % under the budgets, with no buffer re-upload and 0.01 ms of CPU per scrub step.
- Embedding is plain QWidget composition and the frozen build works without any hooks.
- Cold start is about 2.7 s, to be revisited when the real app exists (lazy-import OCP and the toolpath code).

Conditions and follow-ups to record in the ADR/plan:
1. Always construct the canvas with `present_method="screen"`; keep a regression benchmark in S-phase UI work (the default silently halves performance). Recheck resize, docking and multi-monitor on that path, and avoid overlapping child QWidgets on the canvas.
2. `draw_range` covers the playhead prefix only. Per-feature/layer filtering and a partial last segment need either a small WGSL material or CPU-side vertex tweaks. This is the real extra risk; spike it when Visualization features start.
3. Headroom is about 6-7 ms at 6 Mpx with a deliberately dense, overdraw-heavy block. A real toolpath with thicker lines, tube geometry or transparency will cost more. Budget for LOD or a ribbon/quad shader later.
4. Pin pygfx 0.18.0, wgpu 0.33.0 and rendercanvas 3.1.0 together (pre-1.0, tightly coupled).

## 10-minute hands-on checklist (owner)

Run from a terminal. uv is not yet on PATH in older shells, so use the full path or prepend it:

```powershell
cd "c:\Users\<user>\Documents\Local Projects\Volumetric slicing\spikes\viewport"
$env:PATH = "C:\Users\<user>\AppData\Local\Microsoft\WinGet\Packages\astral-sh.uv_Microsoft.Winget.Source_8wekyb3d8bbwe;$env:PATH"
uv sync
uv run python demo.py
```

(Or the packaged build: `dist\demo\demo.exe`. If `dist` is missing, rebuild with the PyInstaller command above.)

What to try:
1. **Startup**: window should appear in about 3 s. The right panel should say GPU: NVIDIA GeForce RTX 3070 (DiscreteGPU, Vulkan), **not** AMD Radeon.
2. **Scene**: a 180 mm grid, RGB axes at the origin (red X, green Y, blue Z), a small grey cube out beside the grid at about (150, 20), and a big coloured block (100x100x52 mm) of toolpath. You should see walls (red/orange), infill (green), blue top/bottom skins and purple bridge bands.
3. **Orbit** with the left mouse button (drag around quickly), **pan** with the right button (or per pygfx defaults), **zoom** with the wheel. Look for smoothness: the panel fps should read roughly 90-120 and stay steady while you drag. Any visible stutter, tearing, or fps below 60 is a fail to report.
4. **Scrub**: drag the Playhead slider from right to left and back, quickly and slowly. The block should grow and shrink layer by layer instantly, following the slider with no lag, and the fps should not drop. Release at the middle and check the cut edge looks clean.
5. **Window behaviour**: resize and maximise the window while orbiting, drag it to another monitor if you have one, minimise and restore. Check nothing goes black or stretched, and that the Qt panel stays responsive.
6. **Zoom right in** on the cube and the nearest corner of the block to check line quality, and zoom out far to see nothing disappears early (clipping).
7. Close the window normally. The process should exit; check Task Manager for no stray `demo.exe`/`python.exe`.
8. Optional re-measure: `uv run python demo.py --autotest` (about 15 s, closes itself, writes `results.json`). Add `--present bitmap` to see the slow default for comparison.

## Owner hands-on result (2026-12-05)

**Pass.**
- **Frame rate:** never dropped below 60 fps, even with aggressive orbiting.
- **GPU:** the panel showed the RTX 3070.
- **Window handling:** smooth and stable across multiple window positions, including Windows snapping.

**One cosmetic issue:** resizing the window vertically *quickly* briefly flashes the side-panel contents into the viewport. This is consistent with the `present_method="screen"` path: the canvas is a native child window, and it lags Qt's repaint during a resize. It is tracked as a fix in PLAN S5. Things to try there: keep the canvas inside its own container widget; suppress redraw or use a solid background fill during live resize; or resize the native surface synchronously on `resizeEvent`.
