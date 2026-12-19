"""S1 viewport risk-check demo (throwaway). pygfx + PySide6 + OCP.

Run:  uv run python demo.py [--autotest] [--no-vsync] [--segments N] [--sync]
"""

import argparse
import ctypes
import json
import math
import os
import sys
import time
from pathlib import Path

T_IMPORT = time.time()

import numpy as np

# Qt must be selected before rendercanvas.qt is imported.
os.environ.setdefault("RENDERCANVAS_FORCE_QT_LIB", "pyside6")
from PySide6 import QtCore, QtWidgets  # noqa: E402

import wgpu  # noqa: E402
import pygfx as gfx  # noqa: E402
import pylinalg as la  # noqa: E402
from rendercanvas.qt import QRenderWidget, loop as rc_loop  # noqa: E402

HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
STEP_PATH = HERE / "10mm_Orientation_Test_Cube.STEP"
if not STEP_PATH.exists():
    STEP_PATH = Path(__file__).resolve().parents[2] / "3d_models" / "10mm_Orientation_Test_Cube.STEP"

FEATURE_COLORS = np.array(
    [
        [0.90, 0.30, 0.20],  # 0 outer wall
        [0.95, 0.70, 0.20],  # 1 inner wall
        [0.30, 0.75, 0.35],  # 2 infill
        [0.25, 0.55, 0.95],  # 3 top/bottom
        [0.70, 0.40, 0.90],  # 4 bridge
    ],
    dtype=np.float32,
)


def process_start_epoch():
    """Process creation time (epoch seconds) via GetProcessTimes (Windows)."""
    try:
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.c_void_p] * 4
        c, e, kt, ut = (ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong())
        k32.GetProcessTimes(k32.GetCurrentProcess(), ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut))
        return (c.value - 116444736000000000) / 1e7
    except Exception:
        return None


# --------------------------------------------------------------------------- data
def load_step_mesh(path):
    """STEP -> triangles via OCP. Returns (positions float32 (N,3), indices uint32 (M,3))."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FORWARD, TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise RuntimeError(f"cannot read {path}")
    reader.TransferRoots()
    shape = reader.OneShape()
    BRepMesh_IncrementalMesh(shape, 0.05, False, 0.5, True)

    verts, tris, base = [], [], 0
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face(exp.Current())
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is not None:
            trsf = loc.Transformation()
            n = tri.NbNodes()
            pts = np.empty((n, 3), np.float64)
            for i in range(1, n + 1):
                p = tri.Node(i).Transformed(trsf)
                pts[i - 1] = (p.X(), p.Y(), p.Z())
            flip = face.Orientation() != TopAbs_FORWARD
            t = np.empty((tri.NbTriangles(), 3), np.uint32)
            for i in range(1, tri.NbTriangles() + 1):
                a, b, c = tri.Triangle(i).Get()
                t[i - 1] = (a - 1, c - 1, b - 1) if flip else (a - 1, b - 1, c - 1)
            verts.append(pts)
            tris.append(t + base)
            base += n
        exp.Next()
    return np.concatenate(verts).astype(np.float32), np.concatenate(tris).astype(np.uint32)


def make_toolpath(n_segments, area=100.0, origin=(40.0, 40.0), layer_h=0.2, pass_gap=0.4, seg_len=3.2):
    """Stacked zig-zag passes. Returns (positions (2N,3) f32 as line-segment pairs, colors (2N,3) f32,
    seq (N,) segment sequence index implicit). Sequence order == array order."""
    passes_per_layer = int(area / pass_gap)
    segs_per_pass = max(1, int(round(area / seg_len)))
    segs_per_layer = passes_per_layer * segs_per_pass
    n_layers = math.ceil(n_segments / segs_per_layer)

    # polyline nodes for one layer (zig-zag), nodes = segs+1 per pass, connected passes share nothing
    # -> build per-segment start/end directly, vectorised for all segments.
    k = np.arange(n_segments, dtype=np.int64)
    layer = k // segs_per_layer
    r = k % segs_per_layer
    pas = r // segs_per_pass
    s = r % segs_per_pass
    direction = np.where(pas % 2 == 0, 1.0, -1.0)
    # x runs along the pass, y advances per pass; alternate x direction per layer too (rotate 90 deg every other layer)
    u0 = s / segs_per_pass * area
    u1 = (s + 1) / segs_per_pass * area
    u0 = np.where(direction > 0, u0, area - u0)
    u1 = np.where(direction > 0, u1, area - u1)
    v = pas * pass_gap
    swap = (layer % 2) == 1
    x0 = np.where(swap, v, u0)
    y0 = np.where(swap, u0, v)
    x1 = np.where(swap, v, u1)
    y1 = np.where(swap, u1, v)
    z = (layer + 1) * layer_h

    pos = np.empty((n_segments * 2, 3), np.float32)
    pos[0::2, 0] = x0 + origin[0]
    pos[0::2, 1] = y0 + origin[1]
    pos[1::2, 0] = x1 + origin[0]
    pos[1::2, 1] = y1 + origin[1]
    pos[0::2, 2] = z
    pos[1::2, 2] = z

    # fake feature id: walls on the first/last 2 passes, top/bottom skin on first/last 4 layers, bridge sprinkles
    feat = np.full(n_segments, 2, np.uint8)
    feat[(pas < 2) | (pas >= passes_per_layer - 2)] = 0
    feat[((pas >= 2) & (pas < 4)) | ((pas >= passes_per_layer - 4) & (pas < passes_per_layer - 2))] = 1
    feat[(layer < 4) | (layer >= n_layers - 4)] = 3
    feat[(layer % 50 == 49)] = 4
    col = np.empty((n_segments * 2, 3), np.float32)
    col[0::2] = FEATURE_COLORS[feat]
    col[1::2] = col[0::2]
    return pos, col, n_layers, layer.max() * layer_h + layer_h


# --------------------------------------------------------------------------- app
class Viewport:
    def __init__(self, args):
        self.args = args
        self.t_proc_start = process_start_epoch()
        self.t_main = time.time()

        # request the high-performance adapter explicitly, then log what we actually got
        wgpu.gpu.request_adapter_sync  # noqa: B018 (API existence check)
        adapters = wgpu.gpu.enumerate_adapters_sync()
        hp = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
        gfx.renderers.wgpu.select_adapter(hp)
        self.adapter = hp
        self.adapter_name = f"{hp.info['device']} ({hp.info['adapter_type']}, {hp.info['backend_type']})"
        self.adapter_driver = f"{hp.info['vendor']} / {hp.info['description']}"
        print("Adapters:", [a.summary for a in adapters])
        print("Using   :", hp.summary, "driver:", self.adapter_driver)

        self.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

        # --- window + side panel
        self.win = QtWidgets.QMainWindow()
        self.win.setWindowTitle("Viewport spike (pygfx + PySide6)")
        central = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        self.canvas = QRenderWidget(
            parent=central,
            update_mode="continuous",
            max_fps=1000,
            vsync=not args.no_vsync,
            present_method=args.present,
            size=(1100, 800),
        )
        h.addWidget(self.canvas, 1)
        panel = QtWidgets.QWidget()
        panel.setFixedWidth(260)
        pv = QtWidgets.QVBoxLayout(panel)
        self.lbl_gpu = QtWidgets.QLabel(f"GPU: {self.adapter_name}")
        self.lbl_gpu.setWordWrap(True)
        self.lbl_fps = QtWidgets.QLabel("fps: -")
        self.lbl_ft = QtWidgets.QLabel("frame: - ms")
        self.lbl_play = QtWidgets.QLabel("playhead: -")
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(0, 10000)
        self.slider.setValue(10000)
        self.slider.valueChanged.connect(self.on_slider)
        for w in (self.lbl_gpu, self.lbl_fps, self.lbl_ft, QtWidgets.QLabel("Playhead"), self.slider, self.lbl_play):
            pv.addWidget(w)
        pv.addStretch(1)
        h.addWidget(panel)
        self.win.setCentralWidget(central)

        # show first so the native window exists before the wgpu surface is created
        self.win.resize(1400, 850)
        self.win.show()
        self.app.processEvents()

        # --- scene
        self.renderer = gfx.WgpuRenderer(self.canvas)
        self.scene = gfx.Scene()
        self.scene.add(gfx.AmbientLight(intensity=0.6), gfx.DirectionalLight(intensity=2.5))
        self.renderer.background_color = None  # default

        grid = gfx.Grid(
            None,
            gfx.GridMaterial(
                major_step=(10, 10), minor_step=(0, 0), infinite=False,
                major_thickness=1.0, axis_thickness=0.0, major_color="#667", minor_color="#334",
            ),
            orientation="xy",
        )
        grid.local.scale = (180, 180, 1)
        grid.local.position = (90, 90, 0)
        self.scene.add(grid)
        axes = gfx.AxesHelper(size=30, thickness=3)
        self.scene.add(axes)

        t0 = time.perf_counter()
        pts, idx = load_step_mesh(STEP_PATH)
        self.t_step = time.perf_counter() - t0
        print(f"STEP: {len(pts)} verts, {len(idx)} tris in {self.t_step * 1e3:.0f} ms; bbox {pts.min(0)} {pts.max(0)}")
        mesh = gfx.Mesh(gfx.Geometry(positions=pts, indices=idx), gfx.MeshStandardMaterial(color="#c8ccd2", flat_shading=True))
        mesh.local.position = (150, 20, 0)  # beside the toolpath block
        self.scene.add(mesh)
        self.step_info = {"verts": int(len(pts)), "tris": int(len(idx)), "bbox_min": pts.min(0).tolist(), "bbox_max": pts.max(0).tolist()}

        t0 = time.perf_counter()
        self.n_seg = args.segments
        pos, col, n_layers, zmax = make_toolpath(self.n_seg)
        self.t_gen = time.perf_counter() - t0
        print(f"toolpath: {self.n_seg} segments, {n_layers} layers, z max {zmax:.1f} mm, generated in {self.t_gen:.2f}s")
        self.geom = gfx.Geometry(positions=pos, colors=col)
        mat = gfx.LineSegmentMaterial(thickness=1.5, color_mode="vertex", aa=False)
        self.line = gfx.Line(self.geom, mat)
        self.scene.add(self.line)
        self.pos_buf = self.geom.positions
        self.col_buf = self.geom.colors

        self.camera = gfx.PerspectiveCamera(50, 1.4)
        self.camera.show_pos((90, 90, 15), up=(0, 0, 1))
        self.camera.local.position = (-40, -60, 170)
        self.camera.show_pos((90, 90, 15), up=(0, 0, 1))
        self.controller = gfx.OrbitController(self.camera, register_events=self.renderer)
        self.target = np.array([90.0, 90.0, 15.0])

        # --- timing state
        self.frame_no = 0
        self.t_prev = None
        self.first_frame_epoch = None
        self.recent = []
        self.phase = "warmup"
        self.phase_frame = 0
        self.rec = {"orbit": {"interval": [], "cpu": [], "update": []}, "scrub": {"interval": [], "cpu": [], "update": []}}
        self.sync_calls = None
        self.upload_rev_changed = False

        self.renderer.add_event_handler(lambda e: None, "pointer_down")  # keep events alive
        self.canvas.request_draw(self.draw)
        self.set_playhead(1.0)

        if args.autotest:
            QtCore.QTimer.singleShot(int(args.timeout * 1000), self.timeout)

    # -- playhead: draw_range on the positions buffer, no upload
    def set_playhead(self, frac):
        n = int(round(frac * self.n_seg))
        n = max(0, min(self.n_seg, n))
        # draw_range is (offset, size) in vertices; each segment is 2 vertices
        self.pos_buf.draw_range = (0, 2 * n)
        self.cur_seg = n
        return n

    def on_slider(self, v):
        self.set_playhead(v / 10000.0)
        self.lbl_play.setText(f"segment {self.cur_seg:,} / {self.n_seg:,}")

    def timeout(self):
        print("frames drawn:", self.frame_no, "phase", self.phase, self.phase_frame)
        print("autotest timeout -> closing")
        self.finish(timeout=True)

    # -- per-frame
    def draw(self):
        t_start = time.perf_counter()
        if self.first_frame_epoch is None:
            pass
        if self.t_prev is not None:
            interval = (t_start - self.t_prev) * 1e3
        else:
            interval = None
        self.t_prev = t_start

        a = self.args
        t_u0 = time.perf_counter()
        if a.autotest:
            self.autotest_step()
        t_u1 = time.perf_counter()

        self.renderer.render(self.scene, self.camera)
        if a.sync:
            self.renderer.device.queue.on_submitted_work_done_sync()
        t_end = time.perf_counter()

        if self.first_frame_epoch is None:
            # first rendered frame submitted (present follows right after this callback)
            self.first_frame_epoch = time.time()
            if self.t_proc_start:
                self.cold_start = self.first_frame_epoch - self.t_proc_start
                print(f"cold start (process launch -> first frame): {self.cold_start:.2f}s")
            else:
                self.cold_start = None
            self.t_first_render_ms = (t_end - t_start) * 1e3

        self.frame_no += 1
        cpu_ms = (t_end - t_start) * 1e3
        if interval is not None:
            self.recent.append(interval)
            if len(self.recent) >= 30:
                m = float(np.median(self.recent))
                self.lbl_ft.setText(f"frame: {m:.2f} ms")
                self.lbl_fps.setText(f"fps: {1000 / m:.0f}")
                self.recent = []
        if a.autotest and self.phase in self.rec and interval is not None:
            r = self.rec[self.phase]
            r["interval"].append(interval)
            r["cpu"].append(cpu_ms)
            r["update"].append((t_u1 - t_u0) * 1e3)

    def autotest_step(self):
        n = self.args.frames
        if self.phase == "warmup":
            self.phase_frame += 1
            if self.phase_frame > 40:
                self.phase, self.phase_frame = "orbit", 0
                self.set_playhead(1.0)
            return
        if self.phase == "orbit":
            i = self.phase_frame
            # programmatic orbit via the controller (full 360 deg over n frames)
            self.controller.rotate((6.0, 0.4 * math.sin(i / 20.0)), (0, 0, 1100, 800))
            self.phase_frame += 1
            if self.phase_frame >= n:
                self.phase, self.phase_frame = "scrub", 0
                # count every queue.write_buffer (= buffer upload) from here on
                self.sync_calls = 0
                self.upload_bytes = 0
                q = self.renderer.device.queue
                orig_wb = q.write_buffer
                def counted(buffer, offset, data, *a, _o=orig_wb, **k):
                    self.sync_calls += 1
                    self.upload_bytes += memoryview(data).nbytes
                    return _o(buffer, offset, data, *a, **k)
                q.write_buffer = counted
        elif self.phase == "scrub":
            i = self.phase_frame
            frac = i / (n - 1)
            self.set_playhead(frac)
            self.phase_frame += 1
            if self.phase_frame >= n:
                self.upload_rev_changed = self.sync_calls > 0
                self.phase = "done"
                QtCore.QTimer.singleShot(0, self.finish)

    def finish(self, timeout=False):
        def stats(v):
            if not v:
                return None
            a = np.asarray(v)
            return {"n": len(a), "median_ms": float(np.median(a)), "p95_ms": float(np.percentile(a, 95)),
                    "max_ms": float(a.max()), "mean_ms": float(a.mean())}

        out = {
            "adapter": self.adapter_name,
            "driver": self.adapter_driver,
            "vsync": not self.args.no_vsync,
            "present_method": type(self.canvas._canvas_context).__name__,
            "physical_size": list(self.canvas.get_physical_size()),
            "gpu_sync_each_frame": bool(self.args.sync),
            "segments": self.n_seg,
            "frames_per_phase": self.args.frames,
            "timed_out": timeout,
            "frozen": bool(getattr(sys, "frozen", False)),
            "cold_start_s": getattr(self, "cold_start", None),
            "import_to_first_frame_s": (self.first_frame_epoch - T_IMPORT) if self.first_frame_epoch else None,
            "step_import_ms": self.t_step * 1e3,
            "toolpath_gen_s": self.t_gen,
            "step": self.step_info,
            "queue_write_buffer_calls_during_scrub": getattr(self, "sync_calls", None),
            "queue_write_buffer_bytes_during_scrub": getattr(self, "upload_bytes", None),
            "phases": {},
        }
        for ph, r in self.rec.items():
            out["phases"][ph] = {
                "frame_interval": stats(r["interval"]),  # draw-callback start to next start (includes present/vsync wait)
                "cpu_draw_callback": stats(r["cpu"]),  # update + renderer.render submit (CPU)
                "cpu_update_step": stats(r["update"]),  # camera/playhead update only
            }
        path = Path(self.args.out)
        path.write_text(json.dumps(out, indent=2))
        print("wrote", path)
        print(json.dumps(out["phases"], indent=1))
        if self.args.shot:
            try:
                self.set_playhead(0.6)
                img = np.ascontiguousarray(self.renderer.snapshot())
                from PySide6.QtGui import QImage
                h_, w_ = img.shape[:2]
                qi = QImage(img.data, w_, h_, img.strides[0], QImage.Format_RGBA8888)
                qi.save(str(self.args.shot))
                print("saved", self.args.shot)
            except Exception as e:  # noqa: BLE001
                print("snapshot failed:", e)
        self.win.close()
        rc_loop.stop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--autotest", action="store_true")
    ap.add_argument("--present", choices=["screen", "bitmap"], default="screen", help="override present method (rendercanvas Qt default is bitmap)")
    ap.add_argument("--shot", default=None, help="save a PNG snapshot (60% playhead) at the end of autotest")
    ap.add_argument("--no-vsync", action="store_true")
    ap.add_argument("--sync", action="store_true", help="wait for GPU completion each frame (true GPU cost)")
    ap.add_argument("--segments", type=int, default=2_000_000)
    ap.add_argument("--frames", type=int, default=300)
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--out", default=str(Path(sys.executable).parent / "results.json") if getattr(sys, "frozen", False) else "results.json")
    args = ap.parse_args()
    vp = Viewport(args)
    rc_loop.run()


if __name__ == "__main__":
    main()
