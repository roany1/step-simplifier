"""Dialogs: export, comparison, validation, preferences, measurement."""
from __future__ import annotations

import math
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QRadioButton, QSpinBox, QTableWidget, QTableWidgetItem,
                               QTextEdit, QVBoxLayout, QHeaderView)

from ..core import occ
from ..core.io_cad import EXPORT_FORMATS
from ..i18n import tr, LANGUAGES

EXT = {"STEP AP242": ".step", "STEP AP214": ".step", "STEP AP203": ".step", "BREP": ".brep",
       "IGES": ".igs", "STL": ".stl", "OBJ": ".obj"}


class ExportDialog(QDialog):
    def __init__(self, parent, default_dir: str, base_name: str, has_selection: bool,
                 has_fluid: bool):
        super().__init__(parent)
        self.setWindowTitle(tr("x_title"))
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.cb_fmt = QComboBox()
        self.cb_fmt.addItems(EXPORT_FORMATS)
        f.addRow(tr("x_format"), self.cb_fmt)
        self.rb = {}
        box = QVBoxLayout()
        for k, en in (("full", True), ("selected", has_selection), ("each", True),
                      ("original", True), ("fluid", has_fluid)):
            r = QRadioButton(tr(f"x_{k}"))
            r.setEnabled(en)
            self.rb[k] = r
            box.addWidget(r)
        self.rb["full"].setChecked(True)
        f.addRow(tr("x_content"), box)
        h = QHBoxLayout()
        self.ed = QLineEdit(os.path.join(default_dir, base_name + "_simplified.step"))
        b = QPushButton("…")
        b.clicked.connect(self.browse)
        h.addWidget(self.ed)
        h.addWidget(b)
        f.addRow("File", h)
        lay.addLayout(f)
        self.cb_fmt.currentTextChanged.connect(self._fix_ext)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(560, 300)

    def _fix_ext(self, fmt):
        p = os.path.splitext(self.ed.text())[0] + EXT[fmt]
        self.ed.setText(p)

    def browse(self):
        fmt = self.cb_fmt.currentText()
        p, _ = QFileDialog.getSaveFileName(self, tr("x_title"), self.ed.text(), f"{fmt} (*{EXT[fmt]})")
        if p:
            self.ed.setText(p)

    def values(self):
        content = next(k for k, r in self.rb.items() if r.isChecked())
        return self.cb_fmt.currentText(), self.ed.text(), content


class CompareDialog(QDialog):
    def __init__(self, parent, rep: dict, on_overlay, on_estimate):
        super().__init__(parent)
        self.setWindowTitle(tr("cmp_title"))
        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["", tr("initial"), tr("final")])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        lay.addWidget(self.table)
        self.fill(rep)
        h = QHBoxLayout()
        self.cb_overlay = QCheckBox(tr("cmp_overlay"))
        self.cb_overlay.toggled.connect(on_overlay)
        h.addWidget(self.cb_overlay)
        b = QPushButton(tr("cmp_estimate"))
        b.clicked.connect(lambda: self.fill(on_estimate()))
        h.addWidget(b)
        lay.addLayout(h)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(620, 560)

    def fill(self, rep):
        rows = [("components", rep["components_initial"], rep["components_final"]),
                ("faces", rep["faces_initial"], rep["faces_final"]),
                ("edges", rep["edges_initial"], rep["edges_final"]),
                ("volume", rep["volume_initial"], rep["volume_final"]),
                ("area", rep["area_initial"], rep["area_final"]),
                ("file_size", rep["file_size_initial"], rep["file_size_final"])]
        singles = ["components_removed", "holes_closed", "holes_failed", "features_removed",
                   "primitives_replaced", "faces_removed", "edges_removed", "simplification_percent",
                   "processing_time_s", "rollbacks"]
        self.table.setRowCount(len(rows) + len(singles) + 1)
        r = 0

        def fmt(v):
            if v is None:
                return "-"
            if isinstance(v, float):
                return f"{v:,.3f}"
            return f"{v:,}" if isinstance(v, int) else str(v)
        for k, a, b in rows:
            self.table.setItem(r, 0, QTableWidgetItem(tr(k)))
            self.table.setItem(r, 1, QTableWidgetItem(fmt(a)))
            self.table.setItem(r, 2, QTableWidgetItem(fmt(b)))
            r += 1
        for k in singles:
            self.table.setItem(r, 0, QTableWidgetItem(tr(k)))
            self.table.setItem(r, 2, QTableWidgetItem(fmt(rep[k])))
            r += 1
        self.table.setItem(r, 0, QTableWidgetItem(tr("residual_errors")))
        self.table.setItem(r, 2, QTableWidgetItem(str(len(rep["residual_errors"]))))


class ValidationDialog(QDialog):
    def __init__(self, parent, reports):
        super().__init__(parent)
        self.setWindowTitle(tr("v_title"))
        lay = QVBoxLayout(self)
        bad = [r for r in reports if not r.ok]
        lay.addWidget(QLabel(tr("v_ok", n=len(reports)) if not bad else
                             tr("v_bad", k=len(bad), n=len(reports))))
        t = QTableWidget(len(reports), 8)
        t.setHorizontalHeaderLabels([tr("col_name"), "BRepCheck", tr("p_solids"), "open edges",
                                     "non-manifold", "self-int.", "max tol", tr("v_issues")])
        for i, r in enumerate(sorted(reports, key=lambda x: x.ok)):
            vals = [r.name, "OK" if r.valid else "KO", r.solids, r.free_edges, r.non_manifold_edges,
                    "-" if r.self_intersections < 0 else r.self_intersections, f"{r.max_tolerance:.2e}",
                    ", ".join(r.issues)]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if not r.ok:
                    it.setForeground(Qt.red)
                t.setItem(i, c, it)
        t.resizeColumnsToContents()
        lay.addWidget(t)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(820, 480)


class PreferencesDialog(QDialog):
    def __init__(self, parent, prefs: dict):
        super().__init__(parent)
        self.setWindowTitle(tr("pref_title"))
        f = QFormLayout(self)
        self.cb_lang = QComboBox()
        for k, v in LANGUAGES.items():
            self.cb_lang.addItem(v, k)
        self.cb_lang.setCurrentIndex(max(0, self.cb_lang.findData(prefs.get("language", "en"))))
        f.addRow(tr("language"), self.cb_lang)
        self.cb_dark = QCheckBox(tr("pref_theme"))
        self.cb_dark.setChecked(prefs.get("dark", True))
        f.addRow(self.cb_dark)
        self.cb_split = QCheckBox(tr("pref_split"))
        self.cb_split.setChecked(prefs.get("split_bodies", True))
        f.addRow(self.cb_split)
        self.cb_rb = QCheckBox(tr("pref_rollback"))
        self.cb_rb.setChecked(prefs.get("auto_rollback", True))
        f.addRow(self.cb_rb)
        self.sp_undo = QSpinBox()
        self.sp_undo.setRange(1, 500)
        self.sp_undo.setValue(prefs.get("undo_levels", 50))
        f.addRow(tr("pref_undo"), self.sp_undo)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def values(self) -> dict:
        return {"language": self.cb_lang.currentData(), "dark": self.cb_dark.isChecked(),
                "split_bodies": self.cb_split.isChecked(), "auto_rollback": self.cb_rb.isChecked(),
                "undo_levels": self.sp_undo.value()}


def measure_text(picks) -> str:
    """Measurement of one or two selected entities (world coordinates)."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.TopAbs import TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX
    from OCP.BRep import BRep_Tool
    lines = []

    def describe(s):
        t = s.ShapeType()
        if t == TopAbs_FACE:
            f = occ.cast(s)
            fi = occ.face_info(f)
            lines.append(f"{tr('m_area')}: {occ.area(f):.4f} mm²  ({fi['type']})")
            if fi["type"] == "cylinder":
                lines.append(f"{tr('m_diameter')}: {2 * fi['radius']:.4f} mm")
            if fi["type"] in ("sphere", "torus"):
                lines.append(f"{tr('m_radius')}: {fi['radius']:.4f} mm")
        elif t == TopAbs_EDGE:
            e = occ.cast(s)
            lines.append(f"{tr('m_length')}: {occ.length(e):.4f} mm")
            if occ.edge_curve_type(e) == "circle":
                from OCP.BRepAdaptor import BRepAdaptor_Curve
                lines.append(f"{tr('m_diameter')}: {2 * BRepAdaptor_Curve(e).Circle().Radius():.4f} mm")
        elif t == TopAbs_VERTEX:
            p = occ.static(BRep_Tool, "Pnt")(occ.cast(s))
            lines.append(f"P = ({p.X():.4f}, {p.Y():.4f}, {p.Z():.4f})")
        else:
            if occ.solids(s):
                lines.append(f"{tr('m_volume')}: {abs(occ.volume(s)):.4f} mm³")
            lines.append(f"{tr('m_area')}: {occ.area(s):.4f} mm²")
            bb = occ.bbox(s)
            if bb:
                d = occ.bbox_dims(bb)
                lines.append(f"bbox: {d[0]:.3f} × {d[1]:.3f} × {d[2]:.3f} mm")

    shapes = [s for s in picks]
    for s in shapes[:2]:
        describe(s)
    if len(shapes) >= 2:
        a, b = shapes[0], shapes[1]
        d = BRepExtrema_DistShapeShape(a, b)
        if d.IsDone():
            lines.append(f"{tr('m_distance')}: {d.Value():.4f} mm")
        dirs = []
        for s in (a, b):
            if s.ShapeType() == TopAbs_FACE and occ.surface_type(occ.cast(s)) == "plane":
                dirs.append(occ.face_info(occ.cast(s))["normal"])
            elif s.ShapeType() == TopAbs_EDGE and occ.edge_curve_type(occ.cast(s)) == "line":
                from OCP.BRepAdaptor import BRepAdaptor_Curve
                ln = BRepAdaptor_Curve(occ.cast(s)).Line().Direction()
                dirs.append((ln.X(), ln.Y(), ln.Z()))
        if len(dirs) == 2:
            c = max(-1.0, min(1.0, occ.vdot(occ.vunit(dirs[0]), occ.vunit(dirs[1]))))
            lines.append(f"{tr('m_angle')}: {math.degrees(math.acos(c)):.3f}°")
    return "\n".join(lines) if lines else tr("m_hint")


class TextDialog(QDialog):
    def __init__(self, parent, title, text):
        super().__init__(parent)
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        t = QTextEdit()
        t.setReadOnly(True)
        t.setPlainText(text)
        lay.addWidget(t)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(640, 420)
