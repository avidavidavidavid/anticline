"""Overlay-panel spike (throwaway): floating Qt panel as a separate top-level window over a
pygfx screen-present canvas, plus a pygfx-drawn FPS/GPU overlay.

Run from the repo root:  uv run python spikes/overlay_panel/demo.py [--autotest]
"""

import argparse
import ctypes
import json
import math
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

import numpy as np

os.environ.setdefault("RENDERCANVAS_FORCE_QT_LIB", "pyside6")
from PySide6 import QtCore, QtGui, QtWidgets, QtTest  # noqa: E402
from PySide6.QtCore import Qt, QPoint  # noqa: E402

import wgpu  # noqa: E402
import pygfx as gfx  # noqa: E402
from rendercanvas.qt import QRenderWidget, loop as rc_loop  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "viewport"))
from demo import make_toolpath  # noqa: E402  (reuse the viewport spike's synthetic toolpath)

user32 = ctypes.windll.user32
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
user32.GetForegroundWindow.restype = wintypes.HWND
MARGIN = 10  # transparent soft-edge margin inside the panel window (logical px)
OFFSET = 14  # panel window offset from the canvas top-left (logical px)
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x80, 0x40000, 0x80000, 0x08000000


def hwnd_rect(hwnd):
    r = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(int(hwnd)), ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


# --------------------------------------------------------------------------- panel
class Section(QtWidgets.QWidget):
    def __init__(self, title, rows, open_=True):
        super().__init__()
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.title = title
        self.head = QtWidgets.QPushButton()
        self.head.setObjectName("head")
        self.head.setCursor(Qt.PointingHandCursor)
        self.head.clicked.connect(self.toggle)
        v.addWidget(self.head)
        self.body = QtWidgets.QWidget()
        self.body.setObjectName("body")
        f = QtWidgets.QFormLayout(self.body)
        f.setContentsMargins(10, 8, 10, 8)
        self.widgets = []
        for name, kind in rows:
            if kind == "spin":
                w = QtWidgets.QDoubleSpinBox()
                w.setRange(0, 1000)
                w.setValue(0.2)
                w.setDecimals(2)
            else:
                w = QtWidgets.QComboBox()
                w.addItems(["PLA", "PETG", "ABS"])
            self.widgets.append(w)
            f.addRow(name, w)
        v.addWidget(self.body)
        self.set_open(open_)

    def set_open(self, o):
        self.open = o
        self.body.setVisible(o)
        self.head.setText(("\u25be  " if o else "\u25b8  ") + self.title)

    def toggle(self):
        self.set_open(not self.open)
        p = self.window()
        if isinstance(p, FloatingPanel):
            p.relayout()


class FloatingPanel(QtWidgets.QWidget):
    def __init__(self, owner, anchor):
        super().__init__(owner, Qt.Tool | Qt.FramelessWindowHint)
        self.anchor = anchor  # widget (the canvas) we attach to
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet(
            """
            QLabel, QPushButton#head { color: #e8eaf0; }
            QPushButton#head { text-align: left; padding: 7px 10px; border: none;
                background: rgba(255,255,255,18); font-weight: 600; }
            QPushButton#head:hover { background: rgba(255,255,255,34); }
            QWidget#body { background: rgba(0,0,0,40); }
            QDoubleSpinBox, QComboBox { background: #1b1e26; color: #e8eaf0; border: 1px solid #3a3f4d;
                border-radius: 3px; padding: 2px 4px; min-width: 90px; }
            """
        )
        self.sections = [
            Section("Layers", [("Height", "spin"), ("First layer", "spin"), ("Min thickness", "spin")]),
            Section("Walls", [("Count", "spin"), ("Width", "spin")]),
            Section("Material", [("Preset", "combo"), ("Nozzle \u00b0C", "spin")], open_=False),
            Section("Field", [("Anchor", "combo"), ("Blend", "spin"), ("Falloff", "spin")]),
        ]
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(MARGIN + 2, MARGIN + 2, MARGIN + 2, MARGIN + 2)
        root.setSpacing(2)
        root.setSizeConstraint(QtWidgets.QLayout.SetFixedSize)  # window == content size
        for s in self.sections:
            root.addWidget(s)
        self.setFixedWidth(250)
        self.relayout()

    def set_all(self, open_):
        for s in self.sections:
            s.set_open(open_)
        self.relayout()

    def relayout(self):
        self.layout().invalidate()
        self.layout().activate()
        self.adjustSize()
        self.follow()

    def expected_pos(self):
        return self.anchor.mapToGlobal(QPoint(OFFSET - MARGIN, OFFSET - MARGIN))

    def follow(self):
        if self.anchor.isVisible() and self.isVisible():
            p = self.expected_pos()
            if self.pos() != p:
                self.move(p)

    def paintEvent(self, _e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        r = QtCore.QRectF(self.rect()).adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
        # soft translucent edge: a few expanding low-alpha rings
        for i in range(MARGIN, 0, -1):
            a = int(34 * (1 - i / MARGIN) ** 2)
            p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, a), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(-i, -i, i, i), 10 + i, 10 + i)
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 46), 1))
        p.setBrush(QtGui.QColor(14, 16, 22, 205))
        p.drawRoundedRect(r, 10, 10)
        p.end()


class TrackFilter(QtCore.QObject):
    """Keeps the panel glued to the main window / canvas."""

    def __init__(self, panel, win):
        super().__init__(win)
        self.panel, self.win = panel, win
        self.events = 0

    def eventFilter(self, obj, ev):
        t = ev.type()
        E = QtCore.QEvent.Type
        if t in (E.Move, E.Resize):
            self.events += 1
            self.panel.follow()
        elif t == E.WindowStateChange and obj is self.win:
            if self.win.isMinimized():
                self.panel.hide()
            else:
                self.panel.show()
                self.panel.follow()
        elif t == E.Show and obj is self.win:
            self.panel.show()
            self.panel.follow()
        elif t == E.Hide and obj is self.win:
            self.panel.hide()
        return False


# --------------------------------------------------------------------------- app
class App:
    def __init__(self, args):
        self.args = args
        hp = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
        gfx.renderers.wgpu.select_adapter(hp)
        self.adapter_name = f"{hp.info['device']} ({hp.info['backend_type']})"
        print("Using:", hp.summary)

        self.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
        self.win = QtWidgets.QMainWindow()
        self.win.setWindowTitle("Overlay panel spike")
        self.canvas = QRenderWidget(parent=self.win, update_mode="continuous", max_fps=1000,
                                    vsync=not args.no_vsync, present_method="screen", size=(1100, 800))
        self.win.setCentralWidget(self.canvas)
        self.win.resize(900, 560)
        self.win.show()
        self.app.processEvents()

        self.panel = FloatingPanel(self.win, self.canvas)
        self.filter = TrackFilter(self.panel, self.win)
        self.win.installEventFilter(self.filter)
        self.canvas.installEventFilter(self.filter)
        self.panel.show()
        self.panel.follow()

        # shortcut probes (main window keeps shortcuts?)
        self.hits = {"window_shortcut": 0, "app_shortcut": 0}
        sc1 = QtGui.QShortcut(QtGui.QKeySequence("F2"), self.win)
        sc1.setContext(Qt.WindowShortcut)
        sc1.activated.connect(lambda: self.hits.__setitem__("window_shortcut", self.hits["window_shortcut"] + 1))
        sc2 = QtGui.QShortcut(QtGui.QKeySequence("F3"), self.win)
        sc2.setContext(Qt.ApplicationShortcut)
        sc2.activated.connect(lambda: self.hits.__setitem__("app_shortcut", self.hits["app_shortcut"] + 1))
        self._sc = (sc1, sc2)

        self.renderer = gfx.WgpuRenderer(self.canvas)
        self.scene = gfx.Scene()
        self.scene.add(gfx.AmbientLight(intensity=0.6), gfx.DirectionalLight(intensity=2.5))
        grid = gfx.Grid(None, gfx.GridMaterial(major_step=(10, 10), minor_step=(0, 0), infinite=False,
                                               major_thickness=1.0, axis_thickness=0.0,
                                               major_color="#667", minor_color="#334"), orientation="xy")
        grid.local.scale = (180, 180, 1)
        grid.local.position = (90, 90, 0)
        self.scene.add(grid, gfx.AxesHelper(size=30, thickness=3))
        self.n_seg = args.segments
        pos, col, n_layers, zmax = make_toolpath(self.n_seg)
        geom = gfx.Geometry(positions=pos, colors=col)
        self.scene.add(gfx.Line(geom, gfx.LineSegmentMaterial(thickness=1.5, color_mode="vertex", aa=False)))
        self.camera = gfx.PerspectiveCamera(50, 1.4)
        self.camera.local.position = (-40, -60, 170)
        self.camera.show_pos((90, 90, 15), up=(0, 0, 1))
        self.controller = gfx.OrbitController(self.camera, register_events=self.renderer)

        # --- pygfx overlay (screen space, origin bottom-left, y up)
        self.ov_scene = gfx.Scene()
        self.ov_cam = gfx.ScreenCoordsCamera()
        self.ov_text = gfx.Text(
            text=f"{self.adapter_name}\n-- fps\n-- ms",
            font_size=13, anchor="bottom-right", text_align="right",
            material=gfx.TextMaterial(color="#e8eaf0", outline_color="#000000", outline_thickness=0.25),
        )
        self.ov_scene.add(self.ov_text)
        self.show_overlay = True

        self.frame_no = 0
        self.t_prev = None
        self.ivals = []
        self.phase, self.pf = "warmup", 0
        self.rec = {}
        self.results = {}
        self.t_start = time.time()
        self.canvas.request_draw(self.draw)
        if args.autotest:
            QtCore.QTimer.singleShot(int(args.timeout * 1000), self.timeout)

    # ------------------------------------------------------------------ frame
    def draw(self):
        t0 = time.perf_counter()
        interval = None if self.t_prev is None else (t0 - self.t_prev) * 1e3
        self.t_prev = t0
        if self.args.autotest:
            self.step()
        t1 = time.perf_counter()
        self.renderer.render(self.scene, self.camera, flush=not self.show_overlay)
        t2 = time.perf_counter()
        if self.show_overlay:
            w, h = self.canvas.get_logical_size()
            self.ov_text.local.position = (w - 14, 12, 0)
            self.renderer.render(self.ov_scene, self.ov_cam, flush=True)
        t3 = time.perf_counter()
        self.frame_no += 1
        if interval is not None:
            self.ivals.append(interval)
            if len(self.ivals) >= 20:
                m = float(np.median(self.ivals))
                self.ivals = []
                self.ov_text.set_text(f"{self.adapter_name}\n{1000 / m:.0f} fps\n{m:.2f} ms")
            if self.phase in self.rec:
                r = self.rec[self.phase]
                r["interval"].append(interval)
                r["cpu_scene"].append((t2 - t1) * 1e3)
                r["cpu_overlay"].append((t3 - t2) * 1e3)

    # ------------------------------------------------------------------ autotest
    PHASES = [  # name, panel state, overlay
        ("panel_expanded", "expanded", True),
        ("panel_collapsed", "collapsed", True),
        ("panel_hidden", "hidden", True),
        ("collapsed_no_fps_overlay", "collapsed", False),
    ]

    def enter_phase(self, i):
        name, st, ov = self.PHASES[i]
        self.phase, self.pf, self.pi = name, 0, i
        self.rec[name] = {"interval": [], "cpu_scene": [], "cpu_overlay": []}
        if st == "hidden":
            self.panel.hide()
        else:
            self.panel.show()
            self.panel.set_all(st == "expanded")
            self.panel.follow()
        self.show_overlay = ov

    def step(self):
        n = self.args.frames
        if self.phase == "warmup":
            self.pf += 1
            if self.pf > 40:
                self.enter_phase(0)
            return
        if self.phase == "done":
            return
        self.controller.rotate((3.0, 0.4 * math.sin(self.pf / 20.0)), (1100, 800))
        self.pf += 1
        if self.pf == n // 2 and self.phase in ("panel_expanded", "panel_collapsed"):
            self.shot(self.phase)
        if self.pf >= n:
            if self.pi + 1 < len(self.PHASES):
                self.enter_phase(self.pi + 1)
            else:
                self.phase = "done"
                self.panel.show()
                self.panel.set_all(True)
                self.show_overlay = True
                QtCore.QTimer.singleShot(50, self.geometry_tests)

    def shot(self, name):
        try:
            g = self.win.frameGeometry()
            scr = self.win.screen()
            dpr = scr.devicePixelRatio()
            pm = scr.grabWindow(0, g.x(), g.y(), g.width(), g.height())
            pm.save(str(HERE / f"shot_{name}.png"))
        except Exception as e:  # noqa: BLE001
            print("shot failed", e)

    def wait(self, ms=60):
        QtTest.QTest.qWait(ms)

    def panel_ok(self, tol=1):
        """Panel window sits at canvas top-left + (OFFSET-MARGIN), checked both in Qt and via Win32 rects."""
        qe = self.panel.expected_pos()
        qd = (self.panel.pos() - qe)
        cr = hwnd_rect(int(self.canvas.winId()))
        pr = hwnd_rect(int(self.panel.winId()))
        dpr = self.panel.devicePixelRatioF()
        want = round((OFFSET - MARGIN) * dpr)
        w32 = (pr[0] - cr[0] - want, pr[1] - cr[1] - want)
        ok = max(abs(qd.x()), abs(qd.y())) <= tol and max(abs(w32[0]), abs(w32[1])) <= tol
        return {"ok": bool(ok), "qt_delta": [qd.x(), qd.y()], "win32_delta_px": list(w32),
                "panel_visible": bool(self.panel.isVisible())}

    def geometry_tests(self):
        R = self.results["geometry"] = {}
        w = self.win
        screens = QtGui.QGuiApplication.screens()
        R["screens"] = [{"name": s.name(), "dpr": s.devicePixelRatio(), "geom": [s.geometry().x(), s.geometry().y(), s.geometry().width(), s.geometry().height()]} for s in screens]
        self.wait(100)
        R["initial"] = self.panel_ok()

        # style / taskbar / alt-tab
        ph = int(self.panel.winId())
        ex = user32.GetWindowLongW(wintypes.HWND(ph), GWL_EXSTYLE) & 0xFFFFFFFF
        mx = user32.GetWindowLongW(wintypes.HWND(int(self.win.winId())), GWL_EXSTYLE) & 0xFFFFFFFF
        R["styles"] = {"panel_exstyle": hex(ex), "panel_toolwindow": bool(ex & WS_EX_TOOLWINDOW),
                       "panel_appwindow": bool(ex & WS_EX_APPWINDOW), "panel_layered": bool(ex & WS_EX_LAYERED),
                       "main_exstyle": hex(mx), "main_toolwindow": bool(mx & WS_EX_TOOLWINDOW)}
        owner = user32.GetWindow(wintypes.HWND(ph), 4)  # GW_OWNER
        R["styles"]["panel_owner_is_main"] = bool(owner) and int(owner) == int(self.win.winId())
        taskbar_windows = []
        def cb(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == os.getpid():
                    e = user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
                    if not (e & WS_EX_TOOLWINDOW) and not user32.GetWindow(hwnd, 4):
                        buf = ctypes.create_unicode_buffer(128)
                        user32.GetWindowTextW(hwnd, buf, 128)
                        taskbar_windows.append(buf.value)
            return True
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(cb), 0)
        R["alt_tab_candidates_in_process"] = taskbar_windows

        # hit-testing (WindowFromPoint is the real WM hit-test)
        def hit(gx, gy):
            h = user32.WindowFromPoint(wintypes.POINT(int(gx), int(gy)))
            return int(h) if h else 0
        dpr = self.panel.devicePixelRatioF()
        pg = self.panel.geometry()
        ptl = hwnd_rect(ph)
        ch = int(self.canvas.winId())
        def name(h):
            return "panel" if h == ph else "canvas" if h == ch else "main" if h == int(self.win.winId()) else f"other:{h}"
        cx, cy = (ptl[0] + ptl[2]) // 2, (ptl[1] + ptl[3]) // 2
        corner = (ptl[0] + 1, ptl[1] + 1)  # fully transparent corner px of panel window
        edge = (ptl[0] + round((MARGIN + 3) * dpr), (ptl[1] + ptl[3]) // 2)  # just inside the soft edge ring
        below = (cx, ptl[3] + round(40 * dpr))
        right = (ptl[2] + round(40 * dpr), cy)
        R["hit_test"] = {"panel_center": name(hit(cx, cy)), "panel_transparent_corner_px": name(hit(*corner)),
                         "panel_inside_edge": name(hit(*edge)), "below_panel": name(hit(*below)),
                         "right_of_panel": name(hit(*right))}
        self.panel.set_all(False)
        self.wait(100)
        ptl = hwnd_rect(ph)
        cx, cy = (ptl[0] + ptl[2]) // 2, (ptl[1] + ptl[3]) // 2
        R["hit_test"]["collapsed_panel_height_px"] = ptl[3] - ptl[1]
        R["hit_test"]["collapsed_area_below_old_content"] = name(hit(cx, ptl[3] + round(150 * dpr)))
        self.panel.set_all(True)
        self.wait(100)

        # keyboard focus
        sp = self.panel.sections[0].widgets[0]
        self.panel.activateWindow()
        self.panel.raise_()
        sp.setFocus()
        sp.selectAll()
        self.wait(200)
        QtTest.QTest.keyClicks(sp, "7")
        self.wait(30)
        R["keyboard"] = {"active_window_is_panel": QtWidgets.QApplication.activeWindow() is self.panel,
                         "focus_widget_is_spin": QtWidgets.QApplication.focusWidget() is sp,
                         "spin_text_after_typing_7": sp.text(),
                         "foreground_hwnd_is_panel_or_main": int(user32.GetForegroundWindow()) in (ph, int(self.win.winId()))}
        self.hits = {"window_shortcut": 0, "app_shortcut": 0}
        QtTest.QTest.keyClick(sp, Qt.Key_F2)  # key while panel's spinbox focused
        QtTest.QTest.keyClick(sp, Qt.Key_F3)
        R["keyboard"]["F2_WindowShortcut_fired_with_panel_focus"] = self.hits["window_shortcut"] > 0
        R["keyboard"]["F3_ApplicationShortcut_fired_with_panel_focus"] = self.hits["app_shortcut"] > 0
        self.win.activateWindow()
        self.wait(100)
        QtTest.QTest.keyClick(self.canvas, Qt.Key_F2)
        R["keyboard"]["F2_fired_with_main_focus"] = self.hits["window_shortcut"] > 0

        # move / resize / state changes
        seq = {}
        g0 = w.geometry()
        moves = []
        t = time.perf_counter()
        for i in range(30):
            w.move(g0.x() + i * 6, g0.y() + i * 3)
            self.app.processEvents()
            moves.append(self.panel_ok()["ok"])
        seq["move_30_steps_all_tracked_after_processEvents"] = all(moves)
        seq["move_loop_ms"] = (time.perf_counter() - t) * 1e3
        # lag: set pos then probe with NO processEvents -> what the panel says right after the call
        w.move(g0.x(), g0.y())
        self.app.processEvents()
        w.move(g0.x() + 100, g0.y() + 60)
        seq["immediately_after_move_no_events_panel_ok"] = self.panel_ok()["ok"]
        self.app.processEvents()
        seq["after_one_processEvents_panel_ok"] = self.panel_ok()["ok"]
        res = []
        for i in range(20):
            w.resize(900 - i * 10, 560 - i * 5)
            self.app.processEvents()
            res.append(self.panel_ok()["ok"])
        seq["resize_20_steps_all_tracked"] = all(res)
        w.resize(900, 560); w.move(g0.topLeft())
        self.wait(150)
        # maximise / restore
        w.showMaximized(); self.wait(400)
        seq["maximised"] = self.panel_ok()
        seq["maximised_canvas_size"] = list(self.canvas.get_physical_size())
        w.showNormal(); self.wait(400)
        seq["restored"] = self.panel_ok()
        # minimise / restore
        w.showMinimized(); self.wait(400)
        seq["minimised_panel_visible"] = bool(self.panel.isVisible()) or bool(user32.IsWindowVisible(wintypes.HWND(ph)))
        w.showNormal(); self.wait(400)
        seq["after_restore_from_minimise"] = self.panel_ok()
        # other monitor
        if len(screens) > 1:
            other = [s for s in screens if s is not w.screen()][0]
            og = other.availableGeometry()
            w.move(og.x() + 60, og.y() + 60); self.wait(500)
            seq["moved_to_other_screen"] = {"screen": other.name(), "dpr": other.devicePixelRatio(), **self.panel_ok(),
                                            "panel_screen": self.panel.screen().name()}
            w.move(g0.topLeft()); self.wait(400)
            seq["moved_back"] = self.panel_ok()
        else:
            seq["moved_to_other_screen"] = "only one screen: not testable (manual)"
        seq["filter_events_seen"] = self.filter.events
        R["tracking"] = seq
        self.finish()

    def timeout(self):
        print("autotest timeout")
        self.finish(timeout=True)

    def finish(self, timeout=False):
        if getattr(self, "_finished", False):
            return
        self._finished = True

        def stats(v):
            if not v:
                return None
            a = np.asarray(v)
            return {"n": len(a), "median_ms": float(np.median(a)), "p95_ms": float(np.percentile(a, 95)),
                    "max_ms": float(a.max()), "mean_ms": float(a.mean())}
        out = {"adapter": self.adapter_name, "vsync": not self.args.no_vsync, "segments": self.n_seg,
               "frames_per_phase": self.args.frames, "timed_out": timeout, "elapsed_s": time.time() - self.t_start,
               "canvas_physical_size": list(self.canvas.get_physical_size()),
               "frame_stats": {k: {m: stats(v) for m, v in r.items()} for k, r in self.rec.items()}}
        out.update(self.results)
        (HERE / "results.json").write_text(json.dumps(out, indent=2, default=str))
        print(json.dumps(out, indent=1, default=str)[:6000])
        self.win.close()
        rc_loop.stop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--autotest", action="store_true")
    ap.add_argument("--no-vsync", action="store_true")
    ap.add_argument("--segments", type=int, default=2_000_000)
    ap.add_argument("--frames", type=int, default=300)
    ap.add_argument("--timeout", type=float, default=38.0)
    args = ap.parse_args()
    App(args)
    rc_loop.run()


if __name__ == "__main__":
    main()
