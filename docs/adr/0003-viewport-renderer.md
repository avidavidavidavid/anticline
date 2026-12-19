# ADR-0003: Viewport renderer — pygfx

**Status:** Accepted, 2026-12-05. **Confirmed by the S1 risk check** the same day: all four criteria pass ([report](../research/viewport-risk-check.md)). The conditions are listed at the end of this ADR.

## Context
- The viewport has to show B-rep-derived meshes, millions of toolpath segments, a moving toolhead, and collision markers, and must scrub through the toolpath by sequence or time at interactive rates.
- Prior art:
  - OrcaSlicer, PrusaSlicer and Bambu Studio render G-code previews with their own OpenGL shaders.
  - Cura (Python + Qt) renders its layer and simulation views with custom OpenGL shaders.
  - CQ-editor uses OpenCascade's own viewer, which is good for B-rep but has no route to large toolpaths.
- So the toolpath view needs custom shaders or GPU-side range control, whatever the library.

## Decision
- **`pygfx`** (wgpu: D3D12/Vulkan on Windows), embedded in PySide6, pinned to an exact version because it is pre-1.0.
- On this dual-GPU machine (RTX 3070 + integrated Radeon), request the **high-performance adapter** explicitly.
- **Fallback:** `QOpenGLWidget` + `moderngl` (the Cura route).
- **Rejected:** VTK/pyvista, which is heavy to customize for shader-driven toolpath views; OpenCascade's AIS viewer, which doesn't scale to toolpaths.

## S1 risk check (pass criteria)
1. Clean embedding in a PySide6 main window.
2. A 2-million-segment synthetic toolpath: orbit at ≥ 60 fps; playhead scrub ≤ 16 ms per frame **without re-uploading buffers** (via draw range or a shader cutoff).
3. A STEP part imported through OCP renders alongside the toolpath.
4. A PyInstaller onedir build launches and renders. Record the cold-start time.

If any of these fails, write a superseding ADR choosing the fallback before UI work starts.

## Consequences
- Custom WGSL shaders are available for later visual features (FEATURES.md → Visualization).
- The wgpu/pygfx API may change before 1.0, so pinning and an upgrade note per version bump are required.

## S1 risk-check result and conditions (2026-12-05)
Measured on the RTX 3070 (Vulkan), at a 2835×2108 canvas with 2 M segments: orbit median 9.6 ms (p95 12.6). Scrub median 8.4 ms (max 12.7), costing 0.01 ms of CPU per step, with no geometry re-upload. STEP import via OCP works. The PyInstaller onedir build needs no custom hooks and cold-starts in about 2.7 s.

Conditions for all viewport code:
1. **Always construct the canvas with `present_method="screen"`.** The rendercanvas Qt default (`bitmap`, a CPU readback) measured 21 ms per frame and fails the budget. Keep a frame-time regression benchmark in UI work.
2. **Don't overlay child QWidgets on the canvas** (the screen path gives it a native window). Draw HUD and view-cube elements in pygfx. Re-test resize, docking and multi-monitor.
3. Run the app with `rendercanvas.qt.loop.run()`, not `QApplication.exec()`, which silently draws zero frames. Show the window and process events before creating the renderer.
4. **Playhead = `Buffer.draw_range`** (a contiguous prefix; no shader needed). Per-feature/layer filtering and a partial last segment need a small WGSL material or a one-vertex update. Spike that when the Visualization features start.
5. Pin pygfx, wgpu and rendercanvas together (pre-1.0, tightly coupled). The spike ran rendercanvas 3.1.0 and PySide6-Essentials 6.12.1. The project pins follow the 14-day quarantine (dependency survey), so the S1 setup re-runs `--autotest` on the pinned set.
