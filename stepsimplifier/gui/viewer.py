"""Interactive 3D viewer based on the Open CASCADE visualisation (V3d / AIS)
embedded in a native Qt widget.

Mouse: left = rotate, middle (or Shift+left) = pan, wheel = zoom,
right-drag = zoom, click = select (Ctrl / Shift = add / toggle).
"""
from __future__ import annotations

import ctypes
import sys
from typing import Optional

from PySide6.QtCore import Qt, Signal, QPoint
from PySide6.QtWidgets import QWidget

from OCP.AIS import (AIS_InteractiveContext, AIS_Shape, AIS_Shaded, AIS_WireFrame,
                     AIS_SelectionScheme_Replace, AIS_SelectionScheme_XOR)
from OCP.Aspect import (Aspect_DisplayConnection, Aspect_TOTP_LEFT_LOWER,
                        Aspect_GradientFillMethod_Vertical, Aspect_TOL_SOLID)
from OCP.Graphic3d import Graphic3d_ClipPlane, Graphic3d_NOM_SATIN
from OCP.OpenGl import OpenGl_GraphicDriver
from OCP.Prs3d import Prs3d_LineAspect, Prs3d_TypeOfHighlight_Selected, Prs3d_TypeOfHighlight_Dynamic
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB, Quantity_NOC_WHITE
from OCP.TopAbs import TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX, TopAbs_SOLID, TopAbs_WIRE
from OCP.TopLoc import TopLoc_Location
from OCP.V3d import (V3d_Viewer, V3d_ZBUFFER, V3d_XposYnegZpos, V3d_Zpos, V3d_Zneg, V3d_Yneg,
                     V3d_Ypos, V3d_Xpos, V3d_Xneg)
from OCP.gp import gp_Pln, gp_Pnt, gp_Dir, gp_Trsf, gp_Vec

from ..core import occ

SEL_MODES = {"component": 0, "body": TopAbs_SOLID, "face": TopAbs_FACE, "hole": TopAbs_FACE,
             "wire": TopAbs_WIRE,
             "edge": TopAbs_EDGE, "vertex": TopAbs_VERTEX}

C_CANDIDATE = (1.0, 0.55, 0.0)
C_MODIFIED = (0.2, 0.55, 1.0)
C_PROTECTED = (0.15, 0.75, 0.3)
C_REPLACED = (0.65, 0.35, 0.9)
C_PREVIEW = (1.0, 0.1, 0.1)
C_DEFAULT = (0.72, 0.74, 0.78)


def qcolor(c) -> Quantity_Color:
    return Quantity_Color(float(c[0]), float(c[1]), float(c[2]), Quantity_TOC_RGB)


def _as_capsule(wid: int):
    """Wrap a native handle into a PyCapsule (needed by WNT/Cocoa windows)."""
    ctypes.pythonapi.PyCapsule_New.restype = ctypes.py_object
    ctypes.pythonapi.PyCapsule_New.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
    return ctypes.pythonapi.PyCapsule_New(int(wid), None, None)


class OccViewer(QWidget):
    selectionChanged = Signal()
    initFailed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NativeWindow)
        self.setAttribute(Qt.WA_PaintOnScreen)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(200, 200)
        self._inited = False
        self.failed: Optional[str] = None
        self.view = None
        self.ctx = None
        self.viewer = None
        self._ais: dict[str, AIS_Shape] = {}       # uid -> AIS
        self._ais_key: dict[str, tuple] = {}       # uid -> (shape id, trsf)
        self._uid_of: dict[int, str] = {}          # id(ais) -> uid
        self._overlays: list = []
        self._ghost: list = []
        self._press: Optional[QPoint] = None
        self._last: Optional[QPoint] = None
        self._button = None
        self._moved = False
        self.sel_mode = "component"
        self.display_mode = "shaded_edges"
        self.transparency = 0.0
        self.status_colors = True
        self.explode = 0.0
        self.clip: Optional[Graphic3d_ClipPlane] = None
        self.dark = True
        self._model = None
        self._candidates: set[str] = set()

    # ------------------------------------------------------------- set-up
    def paintEngine(self):
        return None

    def _init_occ(self):
        if self._inited or self.failed:
            return
        try:
            self._display = Aspect_DisplayConnection()
            driver = OpenGl_GraphicDriver(self._display, False)
            self.viewer = V3d_Viewer(driver)
            self.viewer.SetDefaultLights()
            self.viewer.SetLightOn()
            self.view = self.viewer.CreateView()
            wid = int(self.winId())
            if sys.platform == "win32":
                from OCP.WNT import WNT_Window
                win = WNT_Window(_as_capsule(wid))
            elif sys.platform == "darwin":
                from OCP.Cocoa import Cocoa_Window
                win = Cocoa_Window(_as_capsule(wid))
            else:
                from OCP.Xw import Xw_Window
                win = Xw_Window(self._display, wid)
            self.view.SetWindow(win)
            if not win.IsMapped():
                win.Map()
            self._win = win
            self.ctx = AIS_InteractiveContext(self.viewer)
            self.ctx.SetDisplayMode(AIS_Shaded, True)
            self.ctx.SetAutomaticHilight(True)
            self._style_highlight()
            self.view.TriedronDisplay(Aspect_TOTP_LEFT_LOWER, Quantity_Color(Quantity_NOC_WHITE),
                                      0.08, V3d_ZBUFFER)
            drawer = self.ctx.DefaultDrawer()
            drawer.SetFaceBoundaryDraw(True)
            drawer.SetFaceBoundaryAspect(Prs3d_LineAspect(qcolor((0.1, 0.1, 0.1)), Aspect_TOL_SOLID, 1.0))
            self._inited = True
            self.set_dark(self.dark)
            self.view.MustBeResized()
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self._late_resize)
            if self._model is not None:
                self.set_model(self._model)
        except Exception as exc:  # pragma: no cover - depends on the GPU
            self.failed = str(exc)
            self.initFailed.emit(self.failed)

    def _style_highlight(self):
        try:
            for kind, col in ((Prs3d_TypeOfHighlight_Selected, (0.1, 0.9, 1.0)),
                              (Prs3d_TypeOfHighlight_Dynamic, (1.0, 1.0, 0.3))):
                st = self.ctx.HighlightStyle(kind)
                st.SetColor(qcolor(col))
        except Exception:
            pass

    def _late_resize(self):
        if self._inited:
            self.view.MustBeResized()
            self.view.Redraw()

    def showEvent(self, e):
        super().showEvent(e)
        self._init_occ()

    def paintEvent(self, e):
        if self._inited:
            sz = (self.width(), self.height())
            if getattr(self, "_last_size", None) != sz:
                self._last_size = sz
                self.view.MustBeResized()
            self.view.Redraw()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._inited:
            self.view.MustBeResized()

    @property
    def ready(self) -> bool:
        return self._inited

    def set_dark(self, dark: bool):
        self.dark = dark
        if not self._inited:
            return
        if dark:
            c1, c2 = (0.16, 0.18, 0.22), (0.32, 0.35, 0.40)
        else:
            c1, c2 = (0.75, 0.80, 0.88), (0.97, 0.98, 1.0)
        self.view.SetBgGradientColors(qcolor(c2), qcolor(c1), Aspect_GradientFillMethod_Vertical, True)

    # ------------------------------------------------------------- model
    def set_model(self, model, fit: bool = False):
        """(Re)display all parts of the model, reusing unchanged presentations."""
        self._model = model
        if not self._inited:
            return
        alive = set()
        for p in model.parts():
            alive.add(p.uid)
            key = (id(p.shape), tuple(round(x, 9) for x in occ.trsf_to_list(p.world_trsf())))
            ais = self._ais.get(p.uid)
            if ais is None or self._ais_key.get(p.uid) != key:
                if ais is not None:
                    self.ctx.Remove(ais, False)
                    self._uid_of.pop(id(ais), None)
                ais = AIS_Shape(p.world_shape())
                self._ais[p.uid] = ais
                self._ais_key[p.uid] = key
                self._uid_of[id(ais)] = p.uid
            self._style(p, ais)
            if p.is_effectively_hidden():
                if self.ctx.IsDisplayed(ais):
                    self.ctx.Erase(ais, False)
            elif not self.ctx.IsDisplayed(ais):
                self.ctx.Display(ais, False)
                self._activate(ais)
        for uid in list(self._ais):
            if uid not in alive:
                ais = self._ais.pop(uid)
                self._ais_key.pop(uid, None)
                self._uid_of.pop(id(ais), None)
                self.ctx.Remove(ais, False)
        self._apply_explode()
        if fit:
            self.fit()
        self.view.Redraw()

    def _style(self, node, ais):
        col = node.color or C_DEFAULT
        if self.status_colors:
            if node.uid in self._candidates:
                col = C_CANDIDATE
            elif node.is_effectively_protected():
                col = C_PROTECTED
            elif node.status == "replaced":
                col = C_REPLACED
            elif node.status == "modified":
                col = C_MODIFIED
        elif node.uid in self._candidates:
            col = C_CANDIDATE
        ais.SetColor(qcolor(col))
        try:
            ais.SetMaterial(Graphic3d_NOM_SATIN)
        except Exception:
            pass
        ais.SetTransparency(self.transparency)
        mode = AIS_WireFrame if self.display_mode == "wireframe" else AIS_Shaded
        ais.SetDisplayMode(mode)
        try:
            ais.Attributes().SetFaceBoundaryDraw(self.display_mode == "shaded_edges")
        except Exception:
            pass
        if self.ctx.IsDisplayed(ais):
            self.ctx.Redisplay(ais, False)

    def restyle(self):
        if not self._inited or self._model is None:
            return
        for p in self._model.parts():
            ais = self._ais.get(p.uid)
            if ais is not None:
                self._style(p, ais)
        self.view.Redraw()

    def set_candidates(self, uids):
        self._candidates = set(uids)
        self.restyle()

    # --------------------------------------------------------- appearance
    def set_display_mode(self, mode: str):
        self.display_mode = mode
        self.restyle()

    def set_transparency(self, t: float):
        self.transparency = max(0.0, min(0.95, t))
        self.restyle()

    def set_status_colors(self, on: bool):
        self.status_colors = on
        self.restyle()

    def set_axes(self, on: bool):
        if not self._inited:
            return
        if on:
            self.view.TriedronDisplay(Aspect_TOTP_LEFT_LOWER, Quantity_Color(Quantity_NOC_WHITE),
                                      0.08, V3d_ZBUFFER)
        else:
            self.view.TriedronErase()
        self.view.Redraw()

    def set_view(self, name: str):
        if not self._inited:
            return
        proj = {"iso": V3d_XposYnegZpos, "top": V3d_Zpos, "bottom": V3d_Zneg, "front": V3d_Yneg,
                "back": V3d_Ypos, "right": V3d_Xpos, "left": V3d_Xneg}[name]
        self.view.SetProj(proj)
        self.fit()

    def fit(self):
        if self._inited:
            self.view.FitAll(0.05, True)
            self.view.ZFitAll()
            self.view.Redraw()

    def set_section(self, enabled: bool, axis: str = "x", position: float = 0.5, flip: bool = False):
        """Section plane through the model bounding box at relative position."""
        if not self._inited:
            return
        if self.clip is not None:
            self.view.RemoveClipPlane(self.clip)
            self.clip = None
        if enabled and self._model is not None:
            bb = occ.bbox(self._model.world_compound(include_hidden=False))
            if bb is None:
                return
            k = "xyz".index(axis)
            val = bb[k] + position * (bb[k + 3] - bb[k])
            p = [0.0, 0.0, 0.0]
            p[k] = val
            d = [0.0, 0.0, 0.0]
            d[k] = 1.0 if flip else -1.0
            cp = Graphic3d_ClipPlane(gp_Pln(gp_Pnt(*p), gp_Dir(*d)))
            cp.SetCapping(True)
            try:
                cp.SetCappingColor(qcolor((0.85, 0.3, 0.3)))
            except Exception:
                pass
            cp.SetOn(True)
            self.view.AddClipPlane(cp)
            self.clip = cp
        self.view.Redraw()

    def set_explode(self, factor: float):
        self.explode = factor
        self._apply_explode()
        if self._inited:
            self.view.Redraw()

    def _apply_explode(self):
        if not self._inited or self._model is None:
            return
        bb = occ.bbox(self._model.world_compound())
        if bb is None:
            return
        c0 = ((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, (bb[2] + bb[5]) / 2)
        for p in self._model.parts():
            ais = self._ais.get(p.uid)
            if ais is None:
                continue
            t = gp_Trsf()
            if self.explode > 0:
                pb = occ.bbox(p.world_shape())
                if pb:
                    c = ((pb[0] + pb[3]) / 2, (pb[1] + pb[4]) / 2, (pb[2] + pb[5]) / 2)
                    v = occ.vmul(occ.vsub(c, c0), self.explode)
                    t.SetTranslation(gp_Vec(*v))
            self.ctx.SetLocation(ais, TopLoc_Location(t))

    # ------------------------------------------------------- overlays
    def show_faces(self, shapes, color=C_PREVIEW):
        """Highlight sub-shapes (faces of holes / features) as an overlay."""
        self.clear_overlays(redraw=False)
        if not self._inited or not shapes:
            if self._inited:
                self.view.Redraw()
            return
        comp = occ.make_compound(shapes)
        ais = AIS_Shape(comp)
        ais.SetColor(qcolor(color))
        ais.SetDisplayMode(AIS_Shaded)
        try:
            ais.SetZLayer(-3)   # Graphic3d_ZLayerId_Topmost
        except Exception:
            pass
        self.ctx.Display(ais, False)
        self.ctx.Deactivate(ais)
        self._overlays.append(ais)
        self.view.Redraw()

    def clear_overlays(self, redraw: bool = True):
        if not self._inited:
            return
        for a in self._overlays:
            self.ctx.Remove(a, False)
        self._overlays = []
        if redraw:
            self.view.Redraw()

    def show_ghost(self, shape):
        """Overlay of the original model (comparison)."""
        self.clear_ghost(False)
        if not self._inited or shape is None:
            return
        ais = AIS_Shape(shape)
        ais.SetColor(qcolor((1.0, 0.2, 0.2)))
        ais.SetDisplayMode(AIS_WireFrame)
        self.ctx.Display(ais, False)
        self.ctx.Deactivate(ais)
        self._ghost.append(ais)
        self.view.Redraw()

    def clear_ghost(self, redraw: bool = True):
        if not self._inited:
            return
        for a in self._ghost:
            self.ctx.Remove(a, False)
        self._ghost = []
        if redraw:
            self.view.Redraw()

    # ----------------------------------------------------------- selection
    def set_selection_mode(self, mode: str):
        self.sel_mode = mode
        if not self._inited:
            return
        self.ctx.ClearSelected(False)
        for ais in self._ais.values():
            if self.ctx.IsDisplayed(ais):
                self._activate(ais)
        self.view.Redraw()
        self.selectionChanged.emit()

    def _activate(self, ais):
        self.ctx.Deactivate(ais)
        m = SEL_MODES[self.sel_mode]
        self.ctx.Activate(ais, 0 if m == 0 else AIS_Shape.SelectionMode_s(m))

    def selected(self) -> list[tuple[str, object]]:
        """List of (uid, sub-shape or None) currently selected."""
        out = []
        if not self._inited:
            return out
        self.ctx.InitSelected()
        while self.ctx.MoreSelected():
            obj = self.ctx.SelectedInteractive()
            uid = self._uid_of.get(id(obj))
            if uid is not None:
                sub = self.ctx.SelectedShape() if (self.sel_mode != "component"
                                                   and self.ctx.HasSelectedShape()) else None
                out.append((uid, sub))
            self.ctx.NextSelected()
        return out

    def selected_uids(self) -> list[str]:
        seen, out = set(), []
        for u, _ in self.selected():
            if u not in seen:
                seen.add(u)
                out.append(u)
        return out

    def select_uids(self, uids):
        if not self._inited:
            return
        if self.sel_mode != "component":
            self.set_selection_mode("component")
        self.ctx.ClearSelected(False)
        for u in uids:
            ais = self._ais.get(u)
            if ais is not None and self.ctx.IsDisplayed(ais):
                self.ctx.AddOrRemoveSelected(ais, False)
        self.ctx.UpdateCurrentViewer()

    def clear_selection(self):
        if self._inited:
            self.ctx.ClearSelected(True)
            self.selectionChanged.emit()

    # -------------------------------------------------------------- mouse
    def _xy(self, e):
        r = self.devicePixelRatioF()
        p = e.position() if hasattr(e, "position") else e.pos()
        return int(p.x() * r), int(p.y() * r)

    def mousePressEvent(self, e):
        if not self._inited:
            return
        self.setFocus()
        x, y = self._xy(e)
        self._press = QPoint(x, y)
        self._last = QPoint(x, y)
        self._button = e.button()
        self._moved = False
        self._pan = e.button() == Qt.MiddleButton or (
            e.button() == Qt.LeftButton and bool(e.modifiers() & Qt.ShiftModifier))
        if e.button() == Qt.LeftButton and not self._pan:
            self.view.StartRotation(x, y)

    def mouseMoveEvent(self, e):
        if not self._inited:
            return
        x, y = self._xy(e)
        if self._press is None:
            self.ctx.MoveTo(x, y, self.view, True)
            return
        if abs(x - self._press.x()) + abs(y - self._press.y()) > 3:
            self._moved = True
        if not self._moved:
            return
        b = e.buttons()
        if self._pan:
            self.view.Pan(x - self._last.x(), self._last.y() - y)
        elif b & Qt.LeftButton:
            self.view.Rotation(x, y)
        elif b & Qt.RightButton:
            self.view.Zoom(self._last.x(), self._last.y(), x, y)
        self._last = QPoint(x, y)

    def mouseReleaseEvent(self, e):
        if not self._inited:
            return
        x, y = self._xy(e)
        if e.button() == Qt.LeftButton and not self._moved:
            self.ctx.MoveTo(x, y, self.view, False)
            if e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
                self.ctx.SelectDetected(AIS_SelectionScheme_XOR)
            else:
                self.ctx.SelectDetected(AIS_SelectionScheme_Replace)
            self.ctx.UpdateCurrentViewer()
            self.selectionChanged.emit()
        self._press = None

    def wheelEvent(self, e):
        if not self._inited:
            return
        x, y = self._xy(e)
        d = e.angleDelta().y()
        step = 15 if d > 0 else -15
        self.view.StartZoomAtPoint(x, y)
        self.view.ZoomAtPoint(x, y, x + step, y + step)

    def dump(self, path: str) -> bool:
        if not self._inited:
            return False
        return bool(self.view.Dump(path))
