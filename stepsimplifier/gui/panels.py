"""Operation panels of the 'Simplification' dock.

Every panel follows the same consent workflow: *Analyze / Preview* lists the
candidates (highlighted in 3D), the user un-ticks what must be kept, then
*Apply to checked* asks for confirmation and runs the operation in background.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox,
                               QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
                               QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import occ
from ..core import fasteners as F
from ..core import holes as H
from ..core import defeaturing as D
from ..core import size_filter as SF
from ..core import primitives as P
from ..core import simulation as SIM
from ..core import session as S
from ..i18n import tr

PROFILE_TYPES = ["rectangular", "square", "elliptical", "slot", "single_d", "double_d", "dsub",
                 "anti_rotation", "mixed"]


# ================================================================ helpers

def dspin(value=0.0, lo=0.0, hi=1e9, dec=3, step=0.1, suffix="") -> QDoubleSpinBox:
    w = QDoubleSpinBox()
    w.setDecimals(dec)
    w.setRange(lo, hi)
    w.setSingleStep(step)
    w.setValue(value)
    w.setKeyboardTracking(False)
    if suffix:
        w.setSuffix(suffix)
    w.setMinimumWidth(90)
    return w


def scroll(widget: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setWidget(widget)
    sa.setFrameShape(QScrollArea.NoFrame)
    return sa


class CandidateTable(QTableWidget):
    """Table whose first column is a check box; each row carries a payload."""
    rowActivated = Signal(object)

    def __init__(self, headers: list[str], parent=None):
        super().__init__(0, len(headers) + 1, parent)
        self.setHorizontalHeaderLabels(["✓"] + headers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.horizontalHeader().setStretchLastSection(True)
        self.setColumnWidth(0, 28)
        self.setSortingEnabled(False)
        self.setMinimumHeight(160)
        self._payload: list = []
        self.itemSelectionChanged.connect(self._sel)

    def set_rows(self, rows: list[tuple[bool, list, object]]):
        self.setSortingEnabled(False)
        self.setRowCount(0)
        self._payload = []
        self.setRowCount(len(rows))
        for r, (checked, values, payload) in enumerate(rows):
            it = QTableWidgetItem()
            it.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            it.setCheckState(Qt.Checked if checked else Qt.Unchecked)
            it.setData(Qt.UserRole, r)
            self.setItem(r, 0, it)
            for c, v in enumerate(values, 1):
                txt = f"{v:.3f}" if isinstance(v, float) else str(v)
                vi = QTableWidgetItem(txt)
                if isinstance(v, (int, float)):
                    vi.setData(Qt.EditRole, v)
                    vi.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.setItem(r, c, vi)
            self._payload.append(payload)
        self.resizeColumnsToContents()
        self.setColumnWidth(0, 28)
        self.setSortingEnabled(True)

    def _row_payload(self, r):
        it = self.item(r, 0)
        if it is None:
            return None
        return self._payload[it.data(Qt.UserRole)]

    def checked(self) -> list:
        return [self._row_payload(r) for r in range(self.rowCount())
                if self.item(r, 0).checkState() == Qt.Checked]

    def all(self) -> list:
        return [self._row_payload(r) for r in range(self.rowCount())]

    def set_all(self, on: bool):
        for r in range(self.rowCount()):
            self.item(r, 0).setCheckState(Qt.Checked if on else Qt.Unchecked)

    def selected_payloads(self) -> list:
        rows = sorted({i.row() for i in self.selectedIndexes()})
        return [self._row_payload(r) for r in rows]

    def _sel(self):
        p = self.selected_payloads()
        if p:
            self.rowActivated.emit(p)


def check_buttons(table: CandidateTable) -> QHBoxLayout:
    h = QHBoxLayout()
    a = QPushButton(tr("check_all"))
    n = QPushButton(tr("check_none"))
    a.clicked.connect(lambda: table.set_all(True))
    n.clicked.connect(lambda: table.set_all(False))
    h.addWidget(a)
    h.addWidget(n)
    h.addStretch(1)
    return h


class BasePanel(QWidget):
    def __init__(self, mw, parent=None):
        super().__init__(parent)
        self.mw = mw
        self._analyzed_model = None

    @property
    def session(self):
        return self.mw.session

    def scope_combo(self) -> QComboBox:
        c = QComboBox()
        c.addItem(tr("scope_all"), "all")
        c.addItem(tr("scope_sel"), "sel")
        return c

    def scope_parts(self, combo: QComboBox):
        if self.session is None:
            return []
        if combo.currentData() == "sel":
            uids = self.mw.selected_part_uids()
            return [p for p in (self.session.model.find(u) for u in uids) if p is not None]
        return self.session.model.parts()

    def need_model(self) -> bool:
        if self.session is None:
            QMessageBox.information(self, tr("info"), tr("no_model"))
            return False
        return True

    def stale(self) -> bool:
        """True if the model changed since the last analysis (indices invalid)."""
        if self._analyzed_model is not self.session.model:
            QMessageBox.information(self, tr("info"), tr("analyze") + " ↻")
            return True
        return False

    def settings(self) -> dict:
        return {}

    def apply_settings(self, d: dict):
        pass


# =========================================================== fasteners

class FastenersPanel(BasePanel):
    def __init__(self, mw, parent=None):
        super().__init__(mw, parent)
        lay = QVBoxLayout(self)
        g = QGroupBox(tr("tab_fasteners"))
        grid = QGridLayout(g)
        self.cat_boxes: dict[str, QCheckBox] = {}
        for i, c in enumerate(F.CATEGORIES):
            cb = QCheckBox(tr(f"fc_{c}"))
            cb.setChecked(True)
            self.cat_boxes[c] = cb
            grid.addWidget(cb, i // 2, i % 2)
        self.cb_threads = QCheckBox(tr("fc_threads"))
        grid.addWidget(self.cb_threads, len(F.CATEGORIES) // 2 + 1, 0)
        lay.addWidget(g)
        f = QFormLayout()
        self.cb_names = QCheckBox(tr("use_names"))
        self.cb_names.setChecked(True)
        self.cb_geom = QCheckBox(tr("use_geometry"))
        self.cb_geom.setChecked(True)
        f.addRow(self.cb_names)
        f.addRow(self.cb_geom)
        self.ed_kw = QLineEdit()
        self.ed_kw.setPlaceholderText("PEM, M3, standoff …")
        f.addRow(tr("keywords"), self.ed_kw)
        self.sp_size = dspin(80, 0.1, 1e5, 2, 1)
        f.addRow(tr("max_size"), self.sp_size)
        self.sp_frac = dspin(2.0, 0.001, 100, 3, 0.5)
        f.addRow(tr("max_vol_frac"), self.sp_frac)
        self.sp_conf = QSpinBox()
        self.sp_conf.setRange(0, 100)
        self.sp_conf.setValue(60)
        f.addRow(tr("min_conf"), self.sp_conf)
        self.cb_heal = QCheckBox(tr("heal_after"))
        self.cb_heal.setChecked(True)
        f.addRow(self.cb_heal)
        self.scope = self.scope_combo()
        f.addRow(tr("scope"), self.scope)
        lay.addLayout(f)
        b = QPushButton(tr("analyze"))
        b.clicked.connect(self.analyze)
        lay.addWidget(b)
        self.table = CandidateTable([tr("col_name"), tr("c_category"), tr("c_conf"), tr("c_std"),
                                     tr("c_pos"), tr("c_reasons")])
        self.table.rowActivated.connect(self._show)
        lay.addWidget(self.table, 1)
        lay.addLayout(check_buttons(self.table))
        ap = QPushButton(tr("apply"))
        ap.clicked.connect(self.apply)
        lay.addWidget(ap)

    def fsettings(self) -> F.FastenerSettings:
        kws = [k.strip() for k in self.ed_kw.text().split(",") if k.strip()]
        return F.FastenerSettings(
            categories={c for c, cb in self.cat_boxes.items() if cb.isChecked()},
            use_names=self.cb_names.isChecked(), use_geometry=self.cb_geom.isChecked(),
            user_keywords=kws, max_size=self.sp_size.value(),
            max_volume_fraction=self.sp_frac.value() / 100.0,
            min_confidence=self.sp_conf.value() / 100.0)

    def analyze(self):
        if not self.need_model():
            return
        st = self.fsettings()
        scope = {p.uid for p in self.scope_parts(self.scope)}
        threads = self.cb_threads.isChecked()
        model = self.session.model

        def job(progress=None):
            c = [x for x in F.recognize(model, st, progress) if x.uid in scope]
            th = []
            if threads:
                ds = D.DefeatureSettings()
                for p in model.parts():
                    if p.uid in scope and not p.is_effectively_protected() and \
                            p.uid not in {x.uid for x in c}:
                        th += D.find_threads(p, ds)
            return c, th
        self.mw.run_bg(tr("tab_fasteners"), job, progress=True,
                       on_done=lambda r: self._fill(model, *r))

    def _fill(self, model, cands, threads):
        self._analyzed_model = model
        rows = []
        for c in cands:
            pos = "(" + ", ".join(f"{v:.1f}" for v in c.position) + ")"
            rows.append((True, [c.name, tr(f"fc_{c.category}"), round(c.confidence * 100, 1),
                                c.standard or c.nominal, pos, "; ".join(c.reasons)], ("fastener", c)))
        for t in threads:
            n = model.find(t.part_uid)
            rows.append((True, [n.name if n else t.part_uid, tr("fc_threads"), 0.0, "",
                                "(" + ", ".join(f"{v:.1f}" for v in t.center) + ")",
                                f"{len(t.face_ids)} faces"], ("thread", t)))
        self.table.set_rows(rows)
        self.mw.viewer.set_candidates([c.uid for c in cands])
        self.mw.log(f"{tr('tab_fasteners')}: {len(cands)} {tr('candidates').lower()}"
                    + (f", {len(threads)} thread groups" if threads else ""))
        if not rows:
            self.mw.log(tr("nothing_found"))

    def _show(self, payloads):
        uids = [p[1].uid if p[0] == "fastener" else p[1].part_uid for p in payloads]
        self.mw.select_uids(uids)

    def apply(self):
        if not self.need_model() or self.stale():
            return
        items = self.table.checked()
        fas = [p[1] for p in items if p[0] == "fastener"]
        thr = [p[1] for p in items if p[0] == "thread"]
        if not items:
            return
        if not self.mw.confirm([c.name for c in fas] + [f"thread @ {t.part_uid}" for t in thr]):
            return
        hp = self.mw.panels["holes"]
        hf = hp.hole_filter(for_fasteners=True)
        heal = self.cb_heal.isChecked()
        cats = {c.uid: c.category for c in fas}
        op = S.op_remove_fasteners([c.uid for c in fas], heal, hf, hp.sp_assoc.value(),
                                   hp.method(), categories=cats)
        if thr:
            op2 = S.op_remove_features(thr)

            def both(m):
                r = op2(m)
                r2 = op(m)
                for k, v in r.stats.items():
                    r2.stats[k] = r2.stats.get(k, 0) + v
                r2.messages += r.messages
                r2.warnings += r.warnings
                return r2
            self.mw.run_op(tr("tab_fasteners"), both)
        else:
            self.mw.run_op(tr("tab_fasteners"), op)
        self.table.set_rows([])
        self.mw.viewer.set_candidates([])

    def settings(self) -> dict:
        return {"categories": [c for c, cb in self.cat_boxes.items() if cb.isChecked()],
                "use_names": self.cb_names.isChecked(), "use_geometry": self.cb_geom.isChecked(),
                "keywords": [k.strip() for k in self.ed_kw.text().split(",") if k.strip()],
                "max_size": self.sp_size.value(), "max_volume_fraction": self.sp_frac.value() / 100,
                "min_confidence": self.sp_conf.value() / 100, "heal_holes": self.cb_heal.isChecked(),
                "threads": self.cb_threads.isChecked()}

    def apply_settings(self, d: dict):
        cats = set(d.get("categories", F.CATEGORIES))
        for c, cb in self.cat_boxes.items():
            cb.setChecked(c in cats)
        self.cb_names.setChecked(d.get("use_names", True))
        self.cb_geom.setChecked(d.get("use_geometry", True))
        self.ed_kw.setText(", ".join(d.get("keywords", [])))
        self.sp_size.setValue(d.get("max_size", 80))
        self.sp_frac.setValue(100 * d.get("max_volume_fraction", 0.02))
        self.sp_conf.setValue(int(round(100 * d.get("min_confidence", 0.6))))
        self.cb_heal.setChecked(d.get("heal_holes", True))
        self.cb_threads.setChecked(d.get("threads", False))


# ======================================================== manual removal

class ManualPanel(BasePanel):
    def __init__(self, mw, parent=None):
        super().__init__(mw, parent)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(tr("protected_skip")))

        def btn(key, fn, icon_name=None):
            b = QPushButton(tr(key))
            b.clicked.connect(fn)
            if icon_name:
                from .icons import icon
                b.setIcon(icon(icon_name, self.mw.dark))
            lay.addWidget(b)
            return b
        btn("rm_selected", self.rm_selected, "remove")
        btn("rm_identical", self.rm_identical)
        btn("rm_group", self.rm_group)
        # by name
        g = QGroupBox(tr("rm_name"))
        fl = QFormLayout(g)
        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText("screw*, ^M[0-9]+")
        self.cb_mode = QComboBox()
        for m in ("contains", "wildcard", "regex", "exact"):
            self.cb_mode.addItem(tr(f"m_{m}"), m)
        fl.addRow(tr("col_name"), self.ed_name)
        fl.addRow(tr("name_mode"), self.cb_mode)
        b = QPushButton(tr("rm_name"))
        b.clicked.connect(self.rm_name)
        fl.addRow(b)
        lay.addWidget(g)
        # by volume / size / area
        g = QGroupBox(tr("rm_volume") + " / " + tr("rm_size") + " / " + tr("rm_area"))
        fl = QFormLayout(g)
        self.sp_vol = dspin(10.0, 0, 1e12, 3, 1)
        self.sp_size = dspin(5.0, 0, 1e6, 3, 0.5)
        self.sp_area = dspin(10.0, 0, 1e12, 3, 1)
        for key, sp, fld in (("rm_volume", self.sp_vol, "volume"), ("rm_size", self.sp_size, "max_size"),
                             ("rm_area", self.sp_area, "area")):
            row = QHBoxLayout()
            row.addWidget(QLabel(tr("less_than")))
            row.addWidget(sp)
            b = QPushButton(tr(key))
            b.clicked.connect(lambda _=False, f_=fld, s_=sp: self.rm_metric(f_, s_.value()))
            row.addWidget(b)
            fl.addRow(row)
        lay.addWidget(g)
        # region
        g = QGroupBox(tr("rm_region"))
        fl = QFormLayout(g)
        self.rmin = [dspin(0, -1e9, 1e9, 3, 1) for _ in range(3)]
        self.rmax = [dspin(0, -1e9, 1e9, 3, 1) for _ in range(3)]
        r1, r2 = QHBoxLayout(), QHBoxLayout()
        for w in self.rmin:
            r1.addWidget(w)
        for w in self.rmax:
            r2.addWidget(w)
        fl.addRow(tr("region_min"), r1)
        fl.addRow(tr("region_max"), r2)
        self.cb_inside = QCheckBox(tr("fully_inside"))
        self.cb_inside.setChecked(True)
        fl.addRow(self.cb_inside)
        b1 = QPushButton(tr("region_from_sel"))
        b1.clicked.connect(self.region_from_sel)
        b2 = QPushButton(tr("rm_region"))
        b2.clicked.connect(self.rm_region)
        fl.addRow(b1)
        fl.addRow(b2)
        lay.addWidget(g)
        btn("rm_hidden", self.rm_hidden)
        btn("keep_only", self.keep_only)
        h = QHBoxLayout()
        b = QPushButton(tr("protect"))
        b.clicked.connect(lambda: self.protect(True))
        from .icons import icon
        b.setIcon(icon("protect", self.mw.dark))
        h.addWidget(b)
        b = QPushButton(tr("unprotect"))
        b.clicked.connect(lambda: self.protect(False))
        h.addWidget(b)
        lay.addLayout(h)
        lay.addStretch(1)

    def _remove(self, uids, label):
        if not uids:
            self.mw.log(tr("nothing_found"))
            return
        names = [self.session.model.find(u).name for u in uids if self.session.model.find(u)]
        self.mw.select_uids(uids)
        if self.mw.confirm(names):
            self.mw.run_op(label, S.op_remove(uids, label))

    def _sel(self):
        uids = self.mw.selected_part_uids(include_assemblies=True)
        if not uids:
            QMessageBox.information(self, tr("info"), tr("select_first"))
        return uids

    def rm_selected(self):
        if self.need_model():
            self._remove(self._sel(), tr("rm_selected"))

    def rm_identical(self):
        if not self.need_model():
            return
        out = []
        for u in self._sel():
            out += S.identical_uids(self.session.model, u)
        self._remove(sorted(set(out)), tr("rm_identical"))

    def rm_group(self):
        if not self.need_model():
            return
        out = []
        for u in self._sel():
            out += S.same_group_uids(self.session.model, u)
        self._remove(sorted(set(out)), tr("rm_group"))

    def rm_name(self):
        if self.need_model() and self.ed_name.text().strip():
            try:
                uids = S.name_match_uids(self.session.model, self.ed_name.text().strip(),
                                         self.cb_mode.currentData())
            except Exception as exc:
                QMessageBox.warning(self, tr("error"), str(exc))
                return
            self._remove(uids, tr("rm_name"))

    def rm_metric(self, fld, value):
        if not self.need_model():
            return
        flt = SF.SizeFilter([SF.Rule(fld, "<", value)], "AND")
        self._remove([n.uid for n in SF.select(self.session.model, flt)], tr(f"rm_{'size' if fld == 'max_size' else fld}"))

    def region_from_sel(self):
        if not self.need_model():
            return
        shapes = [self.session.model.find(u).world_shape() for u in self.mw.selected_part_uids()]
        bb = occ.bbox(occ.make_compound(shapes)) if shapes else None
        if bb is None:
            QMessageBox.information(self, tr("info"), tr("select_first"))
            return
        for i in range(3):
            self.rmin[i].setValue(bb[i] - 1e-3)
            self.rmax[i].setValue(bb[i + 3] + 1e-3)

    def rm_region(self):
        if not self.need_model():
            return
        box = tuple(w.value() for w in self.rmin) + tuple(w.value() for w in self.rmax)
        self._remove(S.region_uids(self.session.model, box, self.cb_inside.isChecked()), tr("rm_region"))

    def rm_hidden(self):
        if self.need_model():
            self._remove(S.hidden_uids(self.session.model), tr("rm_hidden"))

    def keep_only(self):
        if not self.need_model():
            return
        uids = self._sel()
        if not uids:
            return
        keep = set()
        for u in uids:
            n = self.session.model.find(u)
            keep |= {p.uid for p in n.parts()}
        drop = [p.name for p in self.session.model.parts() if p.uid not in keep]
        if self.mw.confirm(drop):
            self.mw.run_op(tr("keep_only"), S.op_keep_only(uids))

    def protect(self, value):
        if self.need_model():
            uids = self._sel()
            if uids:
                self.mw.run_op(tr("protect") if value else tr("unprotect"), S.op_protect(uids, value),
                               background=False)


# ================================================================= holes

class HolesPanel(BasePanel):
    def __init__(self, mw, parent=None):
        super().__init__(mw, parent)
        self.protected_ids: set[str] = set()
        lay = QVBoxLayout(self)
        g = QGroupBox(tr("tab_holes"))
        grid = QGridLayout(g)
        self.cb = {}
        keys = ["h_fastener_screws", "h_fastener_bolts", "h_through", "h_blind", "h_threaded",
                "h_countersunk", "h_counterbored", "h_cylindrical", "h_conical", "h_irregular",
                "h_only_selected", "h_within_d", "h_keep_vents", "h_keep_functional"]
        for i, k in enumerate(keys):
            c = QCheckBox(tr(k))
            c.setChecked(k not in ("h_irregular", "h_keep_functional"))
            self.cb[k] = c
            grid.addWidget(c, i, 0)
        lay.addWidget(g)
        g2 = QGroupBox(tr("h_profiles"))
        grid2 = QGridLayout(g2)
        for i, k in enumerate(PROFILE_TYPES):
            c = QCheckBox(tr(f"h_{k}"))
            c.setChecked(True)
            self.cb[f"h_{k}"] = c
            grid2.addWidget(c, i // 2, i % 2)
        lay.addWidget(g2)
        f = QFormLayout()
        self.sp_dmin = dspin(0.0, 0, 1e5, 3, 0.5)
        self.sp_dmax = dspin(20.0, 0, 1e5, 3, 0.5)
        self.sp_depmin = dspin(0.0, 0, 1e5, 3, 0.5)
        self.sp_depmax = dspin(1000.0, 0, 1e6, 3, 1)
        self.sp_tol = dspin(0.001, 1e-6, 10, 4, 0.001)
        self.sp_assoc = dspin(1.0, 0, 100, 3, 0.1)
        self.sp_func = dspin(20.0, 0, 1e5, 2, 1)
        self.sp_wall = dspin(10.0, 0, 1e5, 3, 0.5)
        self.sp_size = dspin(50.0, 0, 1e6, 2, 1)
        for k, w in (("h_dmin", self.sp_dmin), ("h_dmax", self.sp_dmax), ("h_depmin", self.sp_depmin),
                     ("h_depmax", self.sp_depmax), ("h_wall", self.sp_wall), ("h_size", self.sp_size),
                     ("h_tol", self.sp_tol), ("h_assoc", self.sp_assoc),
                     ("h_func_d", self.sp_func)):
            f.addRow(tr(k), w)
        self.cb_method = QComboBox()
        for m in ("auto", "defeature", "fill"):
            self.cb_method.addItem(tr(f"hm_{m}"), m)
        f.addRow(tr("h_method"), self.cb_method)
        self.cb_source = QComboBox()
        self.cb_source.addItem(tr("hs_fasteners"), "fasteners")
        self.cb_source.addItem(tr("hs_parts"), "parts")
        f.addRow(tr("h_source"), self.cb_source)
        self.scope = self.scope_combo()
        f.addRow(tr("scope"), self.scope)
        lay.addLayout(f)
        b = QPushButton(tr("analyze"))
        b.clicked.connect(self.analyze)
        lay.addWidget(b)
        hb = QHBoxLayout()
        b1 = QPushButton(tr("h_from_face"))
        b1.setToolTip(tr("h_from_face_tip"))
        b1.clicked.connect(lambda: self.from_selection("face"))
        b2 = QPushButton(tr("h_from_pick"))
        b2.setToolTip(tr("h_from_pick_tip"))
        b2.clicked.connect(lambda: self.from_selection("pick"))
        hb.addWidget(b1)
        hb.addWidget(b2)
        lay.addLayout(hb)
        self.table = CandidateTable([tr("c_part"), tr("c_hole"), tr("c_kind"), tr("c_d"), tr("c_dmax"),
                                     tr("c_depth"), tr("c_vent"), tr("c_fastener"), tr("c_protected")])
        self.table.rowActivated.connect(self._show)
        lay.addWidget(self.table, 1)
        h = check_buttons(self.table)
        bp = QPushButton(tr("h_protect_sel"))
        bp.clicked.connect(self.protect_checked)
        h.addWidget(bp)
        lay.addLayout(h)
        ap = QPushButton(tr("apply"))
        ap.clicked.connect(self.apply)
        lay.addWidget(ap)

    def method(self) -> str:
        return self.cb_method.currentData()

    def hole_filter(self, for_fasteners: bool = False) -> H.HoleFilter:
        types = {t for t in H.HOLE_TYPES if self.cb[f"h_{t}"].isChecked()}
        within = self.cb["h_within_d"].isChecked()
        return H.HoleFilter(
            types=types,
            min_diameter=self.sp_dmin.value() if within else 0.0,
            max_diameter=self.sp_dmax.value() if within else 1e9,
            min_depth=self.sp_depmin.value(), max_depth=self.sp_depmax.value(),
            keep_vents=self.cb["h_keep_vents"].isChecked() and not for_fasteners,
            keep_functional=self.cb["h_keep_functional"].isChecked(),
            functional_min_diameter=self.sp_func.value(),
            max_wall=self.sp_wall.value(), max_size=self.sp_size.value(),
            protected_ids=set(self.protected_ids))

    def analyze(self):
        if not self.need_model():
            return
        model = self.session.model
        flt = self.hole_filter()
        scope = {p.uid for p in self.scope_parts(self.scope)}
        src = self.cb_source.currentData()
        axes = self.session.removed_fastener_axes()
        screws = {"screw", "set_screw", "threaded_insert", "generic"}
        if src == "fasteners":
            axes = [a for a in axes if
                    (self.cb["h_fastener_screws"].isChecked() and a.get("category") in screws) or
                    (self.cb["h_fastener_bolts"].isChecked() and a.get("category") not in screws)]
            if not axes:
                self.mw.log(tr("no_removed_fasteners"))
                src = "parts"
        tol = self.sp_tol.value()
        assoc = self.sp_assoc.value()

        def job(progress=None):
            if src == "fasteners":
                hs = H.associate(model, axes, assoc, progress=progress)
                hs = [h for h in hs if h.part_uid in scope]
            else:
                hs = []
                parts = [p for p in model.parts() if p.uid in scope and not p.is_effectively_protected()]
                for i, p in enumerate(parts):
                    if progress:
                        progress(i / max(1, len(parts)), p.name)
                    hs += H.detect_part_holes(p, tol=tol)
            return [h for h in hs if flt.accepts(h) or h.id in self.protected_ids]
        self.mw.run_bg(tr("tab_holes"), job, progress=True, on_done=lambda hs: self._fill(model, hs))

    def _fill(self, model, hs):
        self._analyzed_model = model
        rows = []
        for h in hs:
            n = model.find(h.part_uid)
            fas = ""
            if h.associated_with:
                fas = next((a["name"] for a in self.session.removed_fastener_axes()
                            if a["uid"] == h.associated_with), h.associated_with)
            prot = h.id in self.protected_ids
            rows.append((not prot, [n.name if n else "?", h.id.split(":")[-1], h.kind,
                                    round(h.diameter, 3), round(h.max_diameter, 3), round(h.depth, 3),
                                    tr("yes") if h.vent else "", fas, tr("yes") if prot else ""], h))
        self.table.set_rows(rows)
        self._preview(hs)
        self.mw.log(f"{tr('tab_holes')}: {len(hs)} {tr('candidates').lower()}")

    def _faces(self, hs):
        out = []
        for h in hs:
            n = self.session.model.find(h.part_uid)
            if n is None:
                continue
            fl = occ.faces(n.world_shape())
            out += [fl[i] for i in h.face_ids if i < len(fl)]
        return out

    def _preview(self, hs):
        self.mw.viewer.show_faces(self._faces(hs))

    def _show(self, hs):
        self._preview(hs)

    def _part_holes(self, node):
        """Holes of a part, cached per geometry (picking must be quick)."""
        cache = getattr(self, "_hcache", {})
        key = (node.uid, id(node.shape), round(self.sp_tol.value(), 9))
        if key not in cache:
            if len(cache) > 200:
                cache.clear()
            cache[key] = H.detect_part_holes(node, tol=self.sp_tol.value())
        self._hcache = cache
        return cache[key]

    def from_selection(self, mode: str, quiet: bool = False):
        """Openings picked in 3D.

        mode 'face': every opening of the selected faces (all openings of a face);
        mode 'pick': only the openings whose wall, contour edge or contour wire
        was picked (selective closing of single openings).
        """
        if not self.need_model():
            return
        picks = [(u, s_) for u, s_ in self.mw.viewer.selected() if s_ is not None]
        if not picks:
            if quiet:
                self.mw.viewer.clear_overlays()
                return
            QMessageBox.information(self, tr("info"), tr("h_pick_hint"))
            return
        model = self.session.model
        flt = self.hole_filter()
        out = []
        by_part: dict = {}
        for u, sub in picks:
            by_part.setdefault(u, []).append(sub)
        for u, subs in by_part.items():
            node = model.find(u)
            if node is None or node.is_effectively_protected():
                continue
            hs = self._part_holes(node)
            fl, adj, _ = occ.face_adjacency(node.world_shape())
            for sub in subs:
                sel_faces = {i for i, f in enumerate(fl) if f.IsPartner(sub)} if \
                    sub.ShapeType() == occ.TopAbs_FACE else set()
                sel_edges = occ.edges(sub) if sub.ShapeType() in (occ.TopAbs_EDGE, occ.TopAbs_WIRE) else []
                for h in hs:
                    hit = False
                    if sel_faces:
                        if mode == "face":
                            hit = bool(sel_faces & set(h.face_ids)) or any(
                                sel_faces & adj[i] for i in h.face_ids) or h.host_face in sel_faces
                        else:
                            hit = bool(sel_faces & set(h.face_ids))
                    elif sel_edges:
                        hedges = [e for i in h.face_ids for e in occ.edges(fl[i])]
                        hit = any(e.IsPartner(x) for e in sel_edges for x in hedges)
                    if hit and h not in out:
                        out.append(h)
        if mode == "face":
            out = [h for h in out if flt.accepts(h)]
        self._fill(model, out)
        if quiet:
            for h in out:
                self.mw.log(f"   {model.find(h.part_uid).name} {h.id.split(':')[-1]}: {h.kind}, "
                            f"Ø {h.diameter:.3f} / {h.max_diameter:.3f} mm, {tr('c_depth')} {h.depth:.3f}")
            if not out:
                self.mw.log(tr("no_hole_here"))
        else:
            self.mw.log(f"{tr('h_from_face') if mode == 'face' else tr('h_from_pick')}: {len(out)}")

    def protect_checked(self):
        for h in self.table.checked():
            self.protected_ids.add(h.id)
        self.mw.log(tr("protected_n", n=len(self.protected_ids)))
        if self._analyzed_model is not None:
            self._fill(self._analyzed_model, [h for h in self.table.all()])

    def apply(self):
        if not self.need_model() or self.stale():
            return
        hs = self.table.checked() if self.cb["h_only_selected"].isChecked() else self.table.all()
        hs = [h for h in hs if h.id not in self.protected_ids]
        if not hs:
            return
        names = [f"{self.session.model.find(h.part_uid).name} {h.id.split(':')[-1]} ({h.kind}, Ø{h.diameter:.2f})"
                 for h in hs]
        if not self.mw.confirm(names):
            return
        self.mw.viewer.clear_overlays()
        self.mw.run_op(tr("tab_holes"), S.op_heal_holes(hs, self.method()))
        self.table.set_rows([])

    def settings(self) -> dict:
        return {"types": [t for t in H.HOLE_TYPES if self.cb[f"h_{t}"].isChecked()],
                "max_wall": self.sp_wall.value(), "max_size": self.sp_size.value(),
                "min_diameter": self.sp_dmin.value(), "max_diameter": self.sp_dmax.value(),
                "min_depth": self.sp_depmin.value(), "max_depth": self.sp_depmax.value(),
                "tolerance": self.sp_tol.value(), "assoc_distance": self.sp_assoc.value(),
                "keep_vents": self.cb["h_keep_vents"].isChecked(),
                "keep_functional": self.cb["h_keep_functional"].isChecked(),
                "functional_min_diameter": self.sp_func.value(), "method": self.method()}

    def apply_settings(self, d: dict):
        types = set(d.get("types", []))
        for t in H.HOLE_TYPES:
            self.cb[f"h_{t}"].setChecked(t in types)
        self.sp_wall.setValue(d.get("max_wall", 10.0))
        self.sp_size.setValue(d.get("max_size", 50.0))
        self.cb["h_within_d"].setChecked(True)
        self.sp_dmin.setValue(d.get("min_diameter", 0))
        self.sp_dmax.setValue(d.get("max_diameter", 20))
        self.sp_depmin.setValue(d.get("min_depth", 0))
        self.sp_depmax.setValue(d.get("max_depth", 1000))
        self.sp_tol.setValue(d.get("tolerance", 0.001))
        self.sp_assoc.setValue(d.get("assoc_distance", 1.0))
        self.cb["h_keep_vents"].setChecked(d.get("keep_vents", True))
        self.cb["h_keep_functional"].setChecked(d.get("keep_functional", False))
        self.sp_func.setValue(d.get("functional_min_diameter", 20))
        i = self.cb_method.findData(d.get("method", "auto"))
        self.cb_method.setCurrentIndex(max(0, i))


# =========================================================== defeaturing

class DefeaturePanel(BasePanel):
    FEATURES = ["fillet", "chamfer", "groove", "engraving", "text", "thread", "boss", "cavity",
                "small_face", "cosmetic"]
    TOOLS = ["small_edge", "unify_planar", "unify_cyl", "duplicates", "repair", "gaps"]

    def __init__(self, mw, parent=None):
        super().__init__(mw, parent)
        lay = QVBoxLayout(self)
        g = QGroupBox(tr("tab_defeature"))
        grid = QGridLayout(g)
        self.cb = {}
        for i, k in enumerate(self.FEATURES):
            c = QCheckBox(tr(f"d_{k}"))
            self.cb[k] = c
            grid.addWidget(c, i, 0)
        lay.addWidget(g)
        f = QFormLayout()
        self.sp_r = dspin(2.0, 0, 1e4, 3, 0.1)
        self.sp_w = dspin(1.5, 0, 1e4, 3, 0.1)
        self.sp_fs = dspin(8.0, 0, 1e5, 3, 0.5)
        self.sp_fh = dspin(3.0, 0, 1e5, 3, 0.5)
        self.sp_ed = dspin(1.0, 0, 1e4, 3, 0.1)
        self.sp_fa = dspin(0.5, 0, 1e6, 4, 0.1)
        self.sp_el = dspin(0.05, 0, 100, 4, 0.01)
        self.sp_gap = dspin(0.01, 1e-6, 100, 4, 0.01)
        self.sp_dv = dspin(5.0, 0, 100, 2, 0.5)
        for k, w in (("d_fillet_r", self.sp_r), ("d_chamfer_w", self.sp_w), ("d_feat_size", self.sp_fs),
                     ("d_feat_h", self.sp_fh), ("d_engr_depth", self.sp_ed), ("d_face_area", self.sp_fa),
                     ("d_edge_len", self.sp_el), ("d_gap_tol", self.sp_gap), ("d_max_dv", self.sp_dv)):
            f.addRow(tr(k), w)
        self.cb_contacts = QCheckBox(tr("d_protect_contacts"))
        self.cb_contacts.setChecked(True)
        f.addRow(self.cb_contacts)
        self.scope = self.scope_combo()
        f.addRow(tr("scope"), self.scope)
        lay.addLayout(f)
        b = QPushButton(tr("analyze"))
        b.clicked.connect(self.analyze)
        lay.addWidget(b)
        self.table = CandidateTable([tr("c_part"), tr("c_feature"), tr("c_size"), tr("c_depth"),
                                     tr("c_faces")])
        self.table.rowActivated.connect(lambda fs: self.mw.viewer.show_faces(self._faces(fs)))
        lay.addWidget(self.table, 1)
        lay.addLayout(check_buttons(self.table))
        ap = QPushButton(tr("apply"))
        ap.clicked.connect(self.apply)
        lay.addWidget(ap)
        rib = QPushButton(tr("d_rib"))
        rib.clicked.connect(self.remove_ribs)
        lay.addWidget(rib)
        g2 = QGroupBox(tr("d_shape_tools"))
        v2 = QVBoxLayout(g2)
        for k in self.TOOLS:
            c = QCheckBox(tr(f"d_{k}"))
            self.cb[k] = c
            v2.addWidget(c)
        bt = QPushButton(tr("d_shape_tools"))
        bt.clicked.connect(self.apply_tools)
        v2.addWidget(bt)
        lay.addWidget(g2)

    def dsettings(self) -> D.DefeatureSettings:
        return D.DefeatureSettings(
            fillet_max_radius=self.sp_r.value(), chamfer_max_width=self.sp_w.value(),
            small_face_max_area=self.sp_fa.value(), feature_max_size=self.sp_fs.value(),
            feature_max_height=self.sp_fh.value(), engraving_max_depth=self.sp_ed.value(),
            small_edge_max_length=self.sp_el.value(), max_volume_change=self.sp_dv.value() / 100,
            gap_tolerance=self.sp_gap.value())

    def analyze(self):
        if not self.need_model():
            return
        kinds = {k for k in self.FEATURES if self.cb[k].isChecked()}
        if not kinds:
            return
        st = self.dsettings()
        model = self.session.model
        parts = [p for p in self.scope_parts(self.scope) if not p.is_effectively_protected()]
        contacts = self.cb_contacts.isChecked()

        def job(progress=None):
            out = []
            allp = model.parts()
            for i, p in enumerate(parts):
                if progress:
                    progress(i / max(1, len(parts)), p.name)
                fs = D.find_features(p, kinds, st)
                if contacts and fs:
                    cf = SIM.contact_faces(p, allp)
                    fs = [x for x in fs if not (set(x.face_ids) & cf)]
                out += fs
            return out
        self.mw.run_bg(tr("tab_defeature"), job, progress=True, on_done=lambda fs: self._fill(model, fs))

    def _fill(self, model, fs):
        self._analyzed_model = model
        rows = []
        for x in fs:
            n = model.find(x.part_uid)
            rows.append((True, [n.name if n else "?", tr(f"d_{x.kind}") if x.kind != "small_face"
                                else tr("d_small_face"), round(x.size, 3), round(x.depth, 3),
                                len(x.face_ids)], x))
        self.table.set_rows(rows)
        self.mw.viewer.show_faces(self._faces(fs))
        self.mw.log(f"{tr('tab_defeature')}: {len(fs)} {tr('candidates').lower()}")

    def _faces(self, fs):
        out = []
        cache = {}
        for x in fs:
            if x.part_uid not in cache:
                n = self.session.model.find(x.part_uid)
                cache[x.part_uid] = occ.faces(n.world_shape()) if n else []
            fl = cache[x.part_uid]
            out += [fl[i] for i in x.face_ids if i < len(fl)]
        return out

    def apply(self):
        if not self.need_model() or self.stale():
            return
        fs = self.table.checked()
        if not fs:
            return
        if not self.mw.confirm([f"{self.session.model.find(x.part_uid).name}: {x.kind} {x.size:.2f}"
                                for x in fs]):
            return
        self.mw.viewer.clear_overlays()
        self.mw.run_op(tr("tab_defeature"), S.op_remove_features(fs, self.sp_dv.value() / 100))
        self.table.set_rows([])

    def remove_ribs(self):
        if not self.need_model():
            return
        picks = [(u, s) for u, s in self.mw.viewer.selected() if s is not None]
        if not picks:
            QMessageBox.information(self, tr("info"), tr("no_faces_selected"))
            return
        by_part: dict[str, list[int]] = {}
        for u, sub in picks:
            n = self.session.model.find(u)
            fl = occ.faces(n.world_shape())
            for i, f in enumerate(fl):
                if f.IsPartner(sub):
                    by_part.setdefault(u, []).append(i)
        feats = []
        for u, ids in by_part.items():
            feats += D.features_from_faces(self.session.model.find(u), ids, "rib")
        if feats and self.mw.confirm([f"{self.session.model.find(x.part_uid).name}: {len(x.face_ids)} faces"
                                      for x in feats]):
            self.mw.run_op(tr("d_rib"), S.op_remove_features(feats, self.sp_dv.value() / 100))

    def apply_tools(self):
        if not self.need_model():
            return
        parts = [p for p in self.scope_parts(self.scope) if not p.is_effectively_protected()]
        uids = [p.uid for p in parts]
        steps = []
        if self.cb["small_edge"].isChecked():
            el = self.sp_el.value()
            steps.append(S.op_shape_tool(uids, tr("d_small_edge"), lambda s: D.remove_small_edges(s, el),
                                         "parts_repaired"))
        if self.cb["repair"].isChecked():
            steps.append(S.op_shape_tool(uids, tr("d_repair"), D.repair_surfaces, "parts_repaired"))
        if self.cb["gaps"].isChecked():
            gt = self.sp_gap.value()
            steps.append(S.op_shape_tool(uids, tr("d_gaps"), lambda s: D.close_gaps(s, gt),
                                         "parts_repaired"))
        up, uc = self.cb["unify_planar"].isChecked(), self.cb["unify_cyl"].isChecked()
        if up or uc:
            steps.append(S.op_shape_tool(uids, tr("d_unify_planar"),
                                         lambda s: D.unify_faces(s, up, uc), "faces_unified"))
        if self.cb["duplicates"].isChecked():
            steps.append(S.op_remove_duplicates())
        if not steps or not self.mw.confirm([p.name for p in parts]):
            return

        def combined(m):
            res = S.OpResult(tr("d_shape_tools"))
            for st in steps:
                r = st(m)
                for k, v in r.stats.items():
                    res.stats[k] = res.stats.get(k, 0) + v
                res.messages += [f"[{r.label}] {x}" for x in r.messages]
                res.warnings += r.warnings
            return res
        self.mw.run_op(tr("d_shape_tools"), combined)

    def settings(self) -> dict:
        d = {"kinds": [k for k in self.FEATURES if self.cb[k].isChecked()],
             "fillet_max_radius": self.sp_r.value(), "chamfer_max_width": self.sp_w.value(),
             "feature_max_size": self.sp_fs.value(), "feature_max_height": self.sp_fh.value(),
             "engraving_max_depth": self.sp_ed.value(), "small_face_max_area": self.sp_fa.value(),
             "small_edge_max_length": self.sp_el.value(), "gap_tolerance": self.sp_gap.value(),
             "max_volume_change": self.sp_dv.value() / 100,
             "protect_contact_faces": self.cb_contacts.isChecked(),
             "remove_small_edges": self.cb["small_edge"].isChecked(),
             "unify_planar": self.cb["unify_planar"].isChecked(),
             "unify_cylindrical": self.cb["unify_cyl"].isChecked(),
             "remove_duplicates": self.cb["duplicates"].isChecked(),
             "repair": self.cb["repair"].isChecked(), "close_gaps": self.cb["gaps"].isChecked()}
        return d

    def apply_settings(self, d: dict):
        kinds = set(d.get("kinds", []))
        for k in self.FEATURES:
            self.cb[k].setChecked(k in kinds)
        self.sp_r.setValue(d.get("fillet_max_radius", 2))
        self.sp_w.setValue(d.get("chamfer_max_width", 1.5))
        self.sp_fs.setValue(d.get("feature_max_size", 8))
        self.sp_fh.setValue(d.get("feature_max_height", 3))
        self.sp_ed.setValue(d.get("engraving_max_depth", 1))
        self.sp_fa.setValue(d.get("small_face_max_area", 0.5))
        self.sp_el.setValue(d.get("small_edge_max_length", 0.05))
        self.sp_gap.setValue(d.get("gap_tolerance", 0.01))
        self.sp_dv.setValue(100 * d.get("max_volume_change", 0.05))
        self.cb_contacts.setChecked(d.get("protect_contact_faces", True))
        self.cb["small_edge"].setChecked(d.get("remove_small_edges", False))
        self.cb["unify_planar"].setChecked(d.get("unify_planar", False))
        self.cb["unify_cyl"].setChecked(d.get("unify_cylindrical", False))
        self.cb["duplicates"].setChecked(d.get("remove_duplicates", False))
        self.cb["repair"].setChecked(d.get("repair", False))
        self.cb["gaps"].setChecked(d.get("close_gaps", False))


# =========================================================== size filter

class SizePanel(BasePanel):
    def __init__(self, mw, parent=None):
        super().__init__(mw, parent)
        lay = QVBoxLayout(self)
        self.rules = QTableWidget(0, 4)
        self.rules.setHorizontalHeaderLabels([tr("c_enabled"), tr("c_field"), tr("c_op"), tr("c_value")])
        self.rules.verticalHeader().setVisible(False)
        self.rules.horizontalHeader().setStretchLastSection(True)
        self.rules.setMinimumHeight(150)
        lay.addWidget(self.rules)
        h = QHBoxLayout()
        a = QPushButton(tr("add_rule"))
        a.clicked.connect(lambda: self.add_rule())
        d = QPushButton(tr("del_rule"))
        d.clicked.connect(self.del_rule)
        h.addWidget(a)
        h.addWidget(d)
        lay.addLayout(h)
        f = QFormLayout()
        self.cb_comb = QComboBox()
        self.cb_comb.addItems(["AND", "OR"])
        f.addRow(tr("combine"), self.cb_comb)
        lay.addLayout(f)
        b = QPushButton(tr("find"))
        b.clicked.connect(self.find)
        lay.addWidget(b)
        self.table = CandidateTable([tr("col_name"), tr("f_volume"), tr("f_area"), tr("f_max_size"),
                                     tr("f_thickness")])
        self.table.rowActivated.connect(lambda ns: self.mw.select_uids([n.uid for n in ns]))
        lay.addWidget(self.table, 1)
        lay.addLayout(check_buttons(self.table))
        h = QHBoxLayout()
        s = QPushButton(tr("select_found"))
        s.clicked.connect(lambda: self.mw.select_uids([n.uid for n in self.table.checked()]))
        r = QPushButton(tr("remove_found"))
        r.clicked.connect(self.remove)
        h.addWidget(s)
        h.addWidget(r)
        lay.addLayout(h)
        self.add_rule("volume", "<", 1.0, True)
        self.add_rule("max_size", "<", 2.0, False)

    def add_rule(self, fld="volume", op="<", value=1.0, enabled=True):
        r = self.rules.rowCount()
        self.rules.insertRow(r)
        it = QTableWidgetItem()
        it.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
        it.setCheckState(Qt.Checked if enabled else Qt.Unchecked)
        self.rules.setItem(r, 0, it)
        cf = QComboBox()
        for k in SF.FIELDS:
            cf.addItem(tr(f"f_{k}"), k)
        cf.setCurrentIndex(max(0, cf.findData(fld)))
        co = QComboBox()
        co.addItems(SF.OPS)
        co.setCurrentText(op)
        sp = dspin(value, 0, 1e12, 4, 1)
        self.rules.setCellWidget(r, 1, cf)
        self.rules.setCellWidget(r, 2, co)
        self.rules.setCellWidget(r, 3, sp)
        self.rules.resizeColumnsToContents()

    def del_rule(self):
        r = self.rules.currentRow()
        if r >= 0:
            self.rules.removeRow(r)

    def sfilter(self) -> SF.SizeFilter:
        rules = []
        for r in range(self.rules.rowCount()):
            rules.append(SF.Rule(self.rules.cellWidget(r, 1).currentData(),
                                 self.rules.cellWidget(r, 2).currentText(),
                                 self.rules.cellWidget(r, 3).value(),
                                 self.rules.item(r, 0).checkState() == Qt.Checked))
        return SF.SizeFilter(rules, self.cb_comb.currentText())

    def find(self):
        if not self.need_model():
            return
        nodes = SF.select(self.session.model, self.sfilter())
        rows = []
        for n in nodes:
            p = n.props()
            rows.append((True, [n.name, round(p["volume"], 3), round(p["area"], 3),
                                round(p["obb_dims"][0], 3), round(p["thickness"], 3)], n))
        self.table.set_rows(rows)
        self._analyzed_model = self.session.model
        self.mw.viewer.set_candidates([n.uid for n in nodes])
        self.mw.log(f"{tr('tab_size')}: {len(nodes)} {tr('candidates').lower()}")

    def remove(self):
        if not self.need_model() or self.stale():
            return
        ns = self.table.checked()
        if ns and self.mw.confirm([n.name for n in ns]):
            self.mw.run_op(tr("tab_size"), S.op_remove([n.uid for n in ns], tr("tab_size")))
            self.table.set_rows([])
            self.mw.viewer.set_candidates([])

    def settings(self) -> dict:
        return self.sfilter().to_dict()

    def apply_settings(self, d: dict):
        self.rules.setRowCount(0)
        for r in d.get("rules", []):
            self.add_rule(r["field"], r["op"], r["value"], r.get("enabled", True))
        self.cb_comb.setCurrentText(d.get("combine", "AND"))


# ============================================================ primitives

class PrimitivesPanel(BasePanel):
    def __init__(self, mw, parent=None):
        super().__init__(mw, parent)
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.cb_kind = QComboBox()
        for k in P.PRIMITIVES:
            self.cb_kind.addItem(tr(f"pk_{k}"), k)
        self.cb_kind.setCurrentIndex(self.cb_kind.findData("obb"))
        f.addRow(tr("c_kind"), self.cb_kind)
        self.cb_vol = QCheckBox(tr("keep_volume"))
        self.cb_area = QCheckBox(tr("keep_area"))
        self.cb_center = QCheckBox(tr("keep_center"))
        self.cb_center.setChecked(True)
        self.cb_env = QCheckBox(tr("keep_envelope"))
        self.cb_env.setChecked(True)
        self.cb_pos = QCheckBox(tr("keep_position"))
        self.cb_pos.setChecked(True)
        self.cb_pos.setEnabled(False)
        for w in (self.cb_vol, self.cb_area, self.cb_center, self.cb_env, self.cb_pos):
            f.addRow(w)
        self.dims = [dspin(10, 0.001, 1e6, 3, 1) for _ in range(3)]
        h = QHBoxLayout()
        for w in self.dims:
            h.addWidget(w)
        f.addRow(tr("custom_dims"), h)
        self.sp_rho = dspin(0.0, 0, 1e5, 1, 100)
        f.addRow(tr("density"), self.sp_rho)
        lay.addLayout(f)
        b = QPushButton(tr("pick_electronics"))
        b.clicked.connect(self.pick_electronics)
        lay.addWidget(b)
        b = QPushButton(tr("replace_selected"))
        b.clicked.connect(self.replace_selected)
        lay.addWidget(b)
        lay.addStretch(1)

    def options(self) -> P.PrimitiveOptions:
        return P.PrimitiveOptions(kind=self.cb_kind.currentData(), preserve_volume=self.cb_vol.isChecked(),
                                  preserve_area=self.cb_area.isChecked(),
                                  preserve_center=self.cb_center.isChecked(),
                                  preserve_envelope=self.cb_env.isChecked(),
                                  custom_dims=tuple(w.value() for w in self.dims),
                                  density=self.sp_rho.value())

    def pick_electronics(self):
        if self.need_model():
            ns = [n for n in P.electronic_candidates(self.session.model)
                  if not n.is_effectively_protected()]
            self.mw.select_uids([n.uid for n in ns])
            self.mw.log(f"{tr('pick_electronics')}: {len(ns)}")

    def replace_selected(self, uids=None):
        if not self.need_model():
            return
        uids = uids or self.mw.selected_part_uids()
        if not uids:
            QMessageBox.information(self, tr("info"), tr("select_first"))
            return
        names = [self.session.model.find(u).name for u in uids]
        if self.mw.confirm(names):
            self.mw.run_op(tr("tab_prims"), S.op_replace_primitives(uids, self.options()))

    def settings(self) -> dict:
        o = self.options()
        return {"kind": o.kind, "preserve_volume": o.preserve_volume, "preserve_area": o.preserve_area,
                "preserve_center": o.preserve_center}

    def apply_settings(self, d: dict):
        self.cb_kind.setCurrentIndex(max(0, self.cb_kind.findData(d.get("kind", "obb"))))
        self.cb_vol.setChecked(d.get("preserve_volume", False))
        self.cb_area.setChecked(d.get("preserve_area", False))
        self.cb_center.setChecked(d.get("preserve_center", True))


# ============================================================ simulation

class SimulationPanel(BasePanel):
    def __init__(self, mw, parent=None):
        super().__init__(mw, parent)
        self.last_fluid = None
        lay = QVBoxLayout(self)
        g = QGroupBox(tr("tab_sim"))
        v = QVBoxLayout(g)
        self.cb = {}
        for k in ("s_keep_contacts", "s_keep_interfaces", "s_keep_heatsinks", "s_keep_fins",
                  "s_keep_vents", "s_keep_fans"):
            c = QCheckBox(tr(k))
            self.cb[k] = c
            v.addWidget(c)
        b = QPushButton(tr("s_apply_protect"))
        b.clicked.connect(self.apply_protections)
        v.addWidget(b)
        lay.addWidget(g)
        b = QPushButton(tr("s_simplify_el"))
        b.clicked.connect(self.simplify_electronics)
        lay.addWidget(b)
        # pair analysis
        g = QGroupBox(tr("s_interf") + " / " + tr("s_contacts") + " / " + tr("s_gaps"))
        v = QVBoxLayout(g)
        f = QFormLayout()
        for k in ("s_interf", "s_contacts", "s_gaps"):
            c = QCheckBox(tr(k))
            c.setChecked(True)
            self.cb[k] = c
            f.addRow(c)
        self.sp_ct = dspin(0.01, 0, 100, 4, 0.01)
        self.sp_gap = dspin(1.0, 0, 1e4, 3, 0.1)
        f.addRow(tr("s_contact_tol"), self.sp_ct)
        f.addRow(tr("s_gap_max"), self.sp_gap)
        v.addLayout(f)
        b = QPushButton(tr("s_run_pairs"))
        b.clicked.connect(self.run_pairs)
        v.addWidget(b)
        self.pairs = CandidateTable([tr("c_kind"), tr("c_a"), tr("c_b"), tr("c_dist"), tr("c_vol")])
        self.pairs.rowActivated.connect(lambda ps: self.mw.select_uids([x for p in ps for x in (p.a, p.b)]))
        v.addWidget(self.pairs)
        lay.addWidget(g, 1)
        # fluid
        g = QGroupBox(tr("s_extract"))
        v = QVBoxLayout(g)
        self.margins = [dspin(m, 0, 100, 2, 0.1) for m in (0.5, 0.5, 0.5, 0.5, 0.5, 2.0)]
        h = QHBoxLayout()
        for w in self.margins:
            w.setMinimumWidth(55)
            h.addWidget(w)
        v.addWidget(QLabel(tr("s_margins")))
        v.addLayout(h)
        self.cb_add = QCheckBox(tr("s_add_to_model"))
        self.cb_add.setChecked(True)
        v.addWidget(self.cb_add)
        for key, fn in (("s_internal", lambda: self.fluid(False)), ("s_cavities", lambda: self.fluid(False)),
                        ("s_external", lambda: self.fluid(True)), ("s_export_domain", self.export_domain),
                        ("s_close_open", self.close_openings)):
            b = QPushButton(tr(key))
            b.clicked.connect(fn)
            v.addWidget(b)
        lay.addWidget(g)
        h = QHBoxLayout()
        b = QPushButton(tr("s_merge"))
        b.clicked.connect(self.merge)
        h.addWidget(b)
        b = QPushButton(tr("s_split"))
        b.clicked.connect(self.split)
        h.addWidget(b)
        lay.addLayout(h)

    def apply_protections(self):
        if not self.need_model():
            return
        c = SIM.protection_candidates(self.session.model, self.cb["s_keep_heatsinks"].isChecked(),
                                      self.cb["s_keep_fins"].isChecked(), self.cb["s_keep_fans"].isChecked(),
                                      self.cb["s_keep_vents"].isChecked(),
                                      self.cb["s_keep_interfaces"].isChecked())
        uids = [n.uid for v in c.values() for n in v]
        dp = self.mw.panels["defeature"]
        hp = self.mw.panels["holes"]
        if self.cb["s_keep_contacts"].isChecked() or self.cb["s_keep_interfaces"].isChecked():
            dp.cb_contacts.setChecked(True)
        if self.cb["s_keep_vents"].isChecked():
            hp.cb["h_keep_vents"].setChecked(True)
        if uids:
            self.mw.run_op(tr("s_apply_protect"), S.op_protect(uids, True), background=False)
        self.mw.log(tr("protected_n", n=len(uids)) + ": " + ", ".join(
            self.session.model.find(u).name for u in uids if self.session.model.find(u)))

    def simplify_electronics(self):
        if not self.need_model():
            return
        ns = [n for n in P.electronic_candidates(self.session.model) if not n.is_effectively_protected()]
        pp = self.mw.panels["prims"]
        self.mw.select_uids([n.uid for n in ns])
        pp.replace_selected([n.uid for n in ns])

    def run_pairs(self):
        if not self.need_model():
            return
        model = self.session.model
        ct, gm = self.sp_ct.value(), self.sp_gap.value()
        want = {k for k, key in (("interference", "s_interf"), ("contact", "s_contacts"), ("gap", "s_gaps"))
                if self.cb[key].isChecked()}

        def job(progress=None):
            return [p for p in SIM.analyse_pairs(model, ct, gm, "interference" in want, progress)
                    if p.kind in want]

        def done(res):
            self.pairs.set_rows([(False, [tr(f"k_{p.kind}"), p.a_name, p.b_name, round(p.distance, 4),
                                          round(p.volume, 4)], p) for p in res])
            from collections import Counter
            c = Counter(p.kind for p in res)
            self.mw.log(", ".join(f"{tr('k_' + k)}: {v}" for k, v in c.items()) or tr("nothing_found"))
        self.mw.run_bg(tr("s_run_pairs"), job, progress=True, on_done=done)

    def fluid(self, external: bool):
        if not self.need_model():
            return
        model = self.session.model
        margins = tuple(w.value() for w in self.margins)

        def job(progress=None):
            if external:
                return SIM.fluid_domains(model, margins, True, progress=progress)
            r = SIM.fluid_domains(model, (1e-3,) * 6, True, progress=progress)
            r.external = None
            return r

        def done(r):
            self.last_fluid = r
            if r.message:
                self.mw.log(r.message)
                return
            self.mw.log(tr("fluid_result", e="1" if r.external is not None else "0", c=len(r.cavities)))
            if not external and not r.cavities:
                self.mw.log(tr("no_cavities"))
            shapes = ([r.external] if r.external is not None else []) + list(r.cavities)
            if shapes:
                self.mw.viewer.show_faces(shapes, (0.3, 0.7, 1.0))
            if shapes and self.cb_add.isChecked():
                name = "Fluid_External" if external else "Fluid_Internal"
                self.mw.run_op(name, S.op_add_domains(shapes, name))
        self.mw.run_bg(tr("s_extract"), job, progress=True, on_done=done)

    def export_domain(self):
        from PySide6.QtWidgets import QFileDialog
        from ..core.io_cad import export_shape
        r = self.last_fluid
        if r is None:
            self.mw.log(tr("nothing_found"))
            return
        shapes = ([r.external] if r.external is not None else []) + list(r.cavities)
        if not shapes:
            self.mw.log(tr("nothing_found"))
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("s_export_domain"), "fluid_domain.step",
                                              "STEP (*.step *.stp);;BREP (*.brep);;STL (*.stl)")
        if path:
            fmt = "STL" if path.lower().endswith(".stl") else "BREP" if path.lower().endswith(".brep") else "STEP AP242"
            export_shape(occ.make_compound(shapes), path, fmt, "FluidDomain")
            self.mw.log(tr("x_done", p=path))

    def close_openings(self):
        hp = self.mw.panels["holes"]
        hp.cb_source.setCurrentIndex(hp.cb_source.findData("parts"))
        hp.scope.setCurrentIndex(hp.scope.findData("sel"))
        hp.cb["h_irregular"].setChecked(True)
        hp.cb["h_keep_vents"].setChecked(False)
        self.mw.show_panel("holes")
        hp.analyze()

    def merge(self):
        if not self.need_model():
            return
        uids = self.mw.selected_part_uids()
        if len(uids) < 2:
            QMessageBox.information(self, tr("info"), tr("select_first"))
            return
        if self.mw.confirm([self.session.model.find(u).name for u in uids]):
            self.mw.run_op(tr("s_merge"), S.op_merge(uids, "Merged_" + self.session.model.find(uids[0]).name))

    def split(self):
        if not self.need_model():
            return
        uids = self.mw.selected_part_uids()
        if uids:
            self.mw.run_op(tr("s_split"), S.op_split(uids))

    def settings(self) -> dict:
        return {"protect_heatsinks": self.cb["s_keep_heatsinks"].isChecked(),
                "protect_fins": self.cb["s_keep_fins"].isChecked(),
                "protect_fans": self.cb["s_keep_fans"].isChecked(),
                "protect_vents": self.cb["s_keep_vents"].isChecked(),
                "protect_tims": self.cb["s_keep_interfaces"].isChecked(),
                "protect_contacts": self.cb["s_keep_contacts"].isChecked(),
                "interferences": self.cb["s_interf"].isChecked(),
                "contacts": self.cb["s_contacts"].isChecked(), "gaps": self.cb["s_gaps"].isChecked(),
                "contact_tolerance": self.sp_ct.value(), "gap_max": self.sp_gap.value(),
                "margins": [w.value() for w in self.margins]}

    def apply_settings(self, d: dict):
        for k, key in (("protect_heatsinks", "s_keep_heatsinks"), ("protect_fins", "s_keep_fins"),
                       ("protect_fans", "s_keep_fans"), ("protect_vents", "s_keep_vents"),
                       ("protect_tims", "s_keep_interfaces"), ("protect_contacts", "s_keep_contacts"),
                       ("interferences", "s_interf"), ("contacts", "s_contacts"), ("gaps", "s_gaps")):
            self.cb[key].setChecked(bool(d.get(k, False)))
        self.sp_ct.setValue(d.get("contact_tolerance", 0.01))
        self.sp_gap.setValue(d.get("gap_max", 1.0))
        for w, m in zip(self.margins, d.get("margins", [0.5, 0.5, 0.5, 0.5, 0.5, 2.0])):
            w.setValue(m)
