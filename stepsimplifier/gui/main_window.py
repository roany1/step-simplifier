"""Main application window."""
from __future__ import annotations

import os
import time
from typing import Optional

from PySide6.QtCore import Qt, QSettings, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence, QPalette
from PySide6.QtWidgets import (QApplication, QComboBox, QDockWidget, QFileDialog, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSlider, QStyleFactory,
                               QTabWidget, QTableWidget, QTableWidgetItem, QToolBar, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget, QHeaderView, QAbstractItemView)

from .. import __version__, APP_FULL_NAME, APP_NAME, AUTHOR, ORG_NAME
from ..core import io_cad, occ, presets, project, report, validation
from ..core import session as S
from ..core.repair import repair_geometry
from ..i18n import tr
from . import panels as PN
from .dialogs import (CompareDialog, ExportDialog, PreferencesDialog, TextDialog, ValidationDialog,
                      measure_text)
from .icons import icon
from .viewer import OccViewer
from .worker import Runner


def apply_theme(app: QApplication, dark: bool):
    app.setStyle(QStyleFactory.create("Fusion"))
    pal = QPalette()
    if dark:
        base, alt, text, win, btn = "#1e2228", "#262b33", "#e3e7ee", "#2b3039", "#353b46"
        pal.setColor(QPalette.Window, QColor(win))
        pal.setColor(QPalette.WindowText, QColor(text))
        pal.setColor(QPalette.Base, QColor(base))
        pal.setColor(QPalette.AlternateBase, QColor(alt))
        pal.setColor(QPalette.ToolTipBase, QColor(win))
        pal.setColor(QPalette.ToolTipText, QColor(text))
        pal.setColor(QPalette.Text, QColor(text))
        pal.setColor(QPalette.Button, QColor(btn))
        pal.setColor(QPalette.ButtonText, QColor(text))
        pal.setColor(QPalette.BrightText, QColor("#ff5050"))
        pal.setColor(QPalette.Highlight, QColor("#2f7fd8"))
        pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
        pal.setColor(QPalette.PlaceholderText, QColor("#8a93a2"))
        pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#6b7380"))
        pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#6b7380"))
        pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor("#6b7380"))
    else:
        pal = app.style().standardPalette()
    app.setPalette(pal)


STATUS_COLORS = {"modified": "#4a90e2", "replaced": "#a35ce6", "candidate": "#ff8c00"}


class MainWindow(QMainWindow):
    def __init__(self, open_path: Optional[str] = None):
        super().__init__()
        self.qs = QSettings(ORG_NAME, APP_NAME)
        self.prefs = {"language": self.qs.value("language", "en"),
                      "dark": self.qs.value("dark", True, type=bool),
                      "split_bodies": self.qs.value("split_bodies", True, type=bool),
                      "auto_rollback": self.qs.value("auto_rollback", True, type=bool),
                      "undo_levels": self.qs.value("undo_levels", 50, type=int)}
        self.dark = self.prefs["dark"]
        self.session: Optional[S.Session] = None
        self.project_path: Optional[str] = None
        self.saved_version = None
        self.runner = Runner(self)
        self.runner.started.connect(self._busy_on)
        self.runner.progress.connect(self._progress)
        self.runner.finished.connect(self._busy_off)
        self._sync = False
        self._iconed: list = []
        self._selection: list[str] = []
        self.setWindowTitle(f"{APP_FULL_NAME} {__version__} — {AUTHOR}")
        self.resize(1600, 980)
        self._build_viewer()
        self._build_docks()
        self._build_actions()
        self._build_menus()
        self._build_toolbars()
        self._build_status()
        self.restoreGeometry(self.qs.value("geometry", b""))
        self.restoreState(self.qs.value("state", b""))
        self.log(f"{APP_FULL_NAME} {__version__} — {AUTHOR}")
        self.apply_preset("manual")
        if open_path:
            QTimer.singleShot(300, lambda: self.open_file(open_path))

    # ================================================================ UI
    def _build_viewer(self):
        self.viewer = OccViewer(self)
        self.viewer.dark = self.dark
        self.viewer.selectionChanged.connect(self._viewer_selection)
        self.viewer.initFailed.connect(lambda e: self.log(tr("viewer_unavailable", e=e)))
        self.setCentralWidget(self.viewer)

    def _dock(self, key, widget, area, name):
        d = QDockWidget(tr(key), self)
        d.setObjectName(name)
        d.setWidget(widget)
        self.addDockWidget(area, d)
        return d

    def _build_docks(self):
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("col_name"), tr("col_type"), tr("col_status"), tr("col_volume"),
                                   tr("col_pn"), tr("col_qty")])
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Interactive)
        self.tree.setColumnWidth(0, 260)
        self.tree.itemSelectionChanged.connect(self._tree_selection)
        self.tree.itemChanged.connect(self._tree_check)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        tw = QWidget()
        tv = QVBoxLayout(tw)
        tv.setContentsMargins(0, 0, 0, 0)
        th = QHBoxLayout()
        self.tree_filter = QLineEdit()
        self.tree_filter.setPlaceholderText(tr("tree_search"))
        self.tree_filter.textChanged.connect(self._filter_tree)
        th.addWidget(self.tree_filter, 1)
        for key, fn in (("expand_all", lambda: self.tree.expandAll()),
                        ("collapse_all", lambda: self.tree.collapseAll())):
            b = QPushButton("⊞" if key == "expand_all" else "⊟")
            b.setToolTip(tr(key))
            b.setFixedWidth(30)
            b.clicked.connect(fn)
            th.addWidget(b)
        tv.addLayout(th)
        tv.addWidget(self.tree, 1)
        self.d_tree = self._dock("dock_tree", tw, Qt.LeftDockWidgetArea, "dock_tree")

        self.props = QTableWidget(0, 2)
        self.props.setHorizontalHeaderLabels([tr("property"), tr("value")])
        self.props.verticalHeader().setVisible(False)
        self.props.horizontalHeader().setStretchLastSection(True)
        self.props.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.d_props = self._dock("dock_props", self.props, Qt.LeftDockWidgetArea, "dock_props")

        ops = QWidget()
        v = QVBoxLayout(ops)
        h = QHBoxLayout()
        h.addWidget(QLabel(tr("preset")))
        self.cb_preset = QComboBox()
        self._fill_presets()
        self.cb_preset.activated.connect(lambda _: self.apply_preset(self.cb_preset.currentData()))
        h.addWidget(self.cb_preset, 1)
        b = QPushButton("💾")
        b.setToolTip(tr("save_preset"))
        b.clicked.connect(self.save_preset)
        h.addWidget(b)
        v.addLayout(h)
        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.West)
        self.panels = {
            "fasteners": PN.FastenersPanel(self), "manual": PN.ManualPanel(self),
            "holes": PN.HolesPanel(self), "defeature": PN.DefeaturePanel(self),
            "size": PN.SizePanel(self), "prims": PN.PrimitivesPanel(self),
            "sim": PN.SimulationPanel(self)}
        names = {"fasteners": ("tab_fasteners", "screw"), "manual": ("tab_manual", "remove"),
                 "holes": ("tab_holes", "hole"), "defeature": ("tab_defeature", "defeature"),
                 "size": ("tab_size", "filter"), "prims": ("tab_prims", "prim"),
                 "sim": ("tab_sim", "sim")}
        self._tab_index = {}
        for k, p in self.panels.items():
            key, ic = names[k]
            self._tab_index[k] = self.tabs.addTab(PN.scroll(p), icon(ic, self.dark), "")
            self.tabs.setTabToolTip(self._tab_index[k], tr(key))
        self.tabs.currentChanged.connect(self._tab_changed)
        self.tab_title = QLabel()
        f = self.tab_title.font()
        f.setBold(True)
        self.tab_title.setFont(f)
        v.addWidget(self.tab_title)
        v.addWidget(self.tabs, 1)
        self._tab_changed(0)
        self.d_ops = self._dock("dock_ops", ops, Qt.RightDockWidgetArea, "dock_ops")
        self.d_ops.setMinimumWidth(430)

        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(5000)
        self.d_console = self._dock("dock_console", self.console, Qt.BottomDockWidgetArea, "dock_console")
        self.history = QListWidget()
        self.d_hist = self._dock("dock_history", self.history, Qt.BottomDockWidgetArea, "dock_history")
        self.tabifyDockWidget(self.d_console, self.d_hist)
        self.d_console.raise_()

    def _tab_changed(self, i):
        for k, idx in self._tab_index.items():
            if idx == i:
                key = {"fasteners": "tab_fasteners", "manual": "tab_manual", "holes": "tab_holes",
                       "defeature": "tab_defeature", "size": "tab_size", "prims": "tab_prims",
                       "sim": "tab_sim"}[k]
                self.tab_title.setText(tr(key))

    def show_panel(self, key):
        self.tabs.setCurrentIndex(self._tab_index[key])
        self.d_ops.raise_()

    def _act(self, key, slot, shortcut=None, ic=None, checkable=False, checked=False):
        a = QAction(tr(key), self)
        if ic:
            a.setIcon(icon(ic, self.dark))
            self._iconed.append((a, ic))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.setCheckable(checkable)
        if checkable:
            a.setChecked(checked)
            a.toggled.connect(slot)
        else:
            a.triggered.connect(slot)
        return a

    def _build_actions(self):
        A = self._act
        self.a_open = A("open", self.open_dialog, QKeySequence.Open, "open")
        self.a_open_proj = A("open_project", self.open_project)
        self.a_save = A("save_project", self.save_project, QKeySequence.Save, "save")
        self.a_save_as = A("save_project_as", lambda: self.save_project(True), QKeySequence.SaveAs)
        self.a_export = A("export", self.export, "Ctrl+E", "export")
        self.a_export_sel = A("export_selected", lambda: self.export("selected"))
        self.a_report = A("export_report", self.export_report)
        self.a_quit = A("quit", self.close, QKeySequence.Quit)
        self.a_undo = A("undo", self.undo, QKeySequence.Undo, "undo")
        self.a_redo = A("redo", self.redo, QKeySequence.Redo, "redo")
        self.a_prefs = A("preferences", self.preferences)
        self.a_rename = A("rename", self.rename, "F2")
        self.a_clear_sel = A("clear_selection", self.clear_selection, "Esc")
        self.a_fit = A("fit_all", lambda: self.viewer.fit(), "F", "fit")
        self.a_views = {}
        for k, sc in (("iso", "0"), ("top", "7"), ("bottom", "Ctrl+7"), ("front", "1"),
                      ("back", "Ctrl+1"), ("left", "Ctrl+3"), ("right", "3")):
            self.a_views[k] = A(f"view_{k}", lambda _=False, k_=k: self.viewer.set_view(k_), sc,
                                "iso" if k == "iso" else None)
        g = QActionGroup(self)
        self.a_wire = A("wireframe", lambda on: on and self.viewer.set_display_mode("wireframe"),
                        "W", "wire", True)
        self.a_shaded = A("shaded", lambda on: on and self.viewer.set_display_mode("shaded"),
                          "S", "shaded", True)
        self.a_edges = A("shaded_edges", lambda on: on and self.viewer.set_display_mode("shaded_edges"),
                         "E", "edges", True, True)
        for a in (self.a_wire, self.a_shaded, self.a_edges):
            g.addAction(a)
        self.a_axes = A("axes", self.viewer.set_axes, None, None, True, True)
        self.a_status = A("status_colors", self.viewer.set_status_colors, None, None, True, True)
        self.a_dark = A("dark_mode", self.set_dark, None, None, True, self.dark)
        self.a_isolate = A("isolate", self.isolate, "I")
        self.a_hide = A("hide", lambda: self.set_hidden(True), "H")
        self.a_show = A("show", lambda: self.set_hidden(False))
        self.a_show_all = A("show_all", self.show_all, "Shift+H")
        self.a_measure = A("measure", self.measure, "M", "measure")
        self.a_validate = A("validate", self.validate, None, "validate")
        self.a_repair = A("repair", self.repair, None, "repair")
        self.a_compare = A("compare", self.compare, None, "compare")
        self.a_protect = A("protect", lambda: self.panels["manual"].protect(True), "P", "protect")
        self.a_delete = A("rm_selected", lambda: self.panels["manual"].rm_selected(), QKeySequence.Delete,
                          "remove")
        self.a_about = A("about", self.about)
        self.a_limits = A("limitations", lambda: TextDialog(self, tr("limitations"), tr("limits_text")).exec())
        self.a_guide = A("user_guide", lambda: TextDialog(self, tr("user_guide"), tr("guide_text")).exec(), "F1")
        self.a_demo = A("demo_model", self.demo_model)

    def _build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu(tr("menu_file"))
        for a in (self.a_open, self.a_open_proj):
            m.addAction(a)
        self.m_recent = m.addMenu(tr("recent"))
        self._fill_recent()
        m.addSeparator()
        for a in (self.a_save, self.a_save_as):
            m.addAction(a)
        m.addSeparator()
        for a in (self.a_export, self.a_export_sel, self.a_report):
            m.addAction(a)
        m.addSeparator()
        m.addAction(self.a_quit)
        m = mb.addMenu(tr("menu_edit"))
        for a in (self.a_undo, self.a_redo):
            m.addAction(a)
        m.addSeparator()
        for a in (self.a_delete, self.a_protect, self.a_rename, self.a_clear_sel):
            m.addAction(a)
        m.addSeparator()
        m.addAction(self.a_prefs)
        m = mb.addMenu(tr("menu_view"))
        m.addAction(self.a_fit)
        for a in self.a_views.values():
            m.addAction(a)
        m.addSeparator()
        for a in (self.a_wire, self.a_shaded, self.a_edges):
            m.addAction(a)
        m.addSeparator()
        sm = m.addMenu(tr("selection_mode"))
        self._sel_actions = {}
        g = QActionGroup(self)
        for k in ("component", "body", "face", "hole", "wire", "edge", "vertex"):
            key = {"component": "sel_component", "body": "sel_body", "face": "sel_face",
                   "hole": "sel_hole", "wire": "sel_wire", "edge": "sel_edge",
                   "vertex": "sel_vertex"}[k]
            a = QAction(tr(key), self, checkable=True)
            a.setChecked(k == "component")
            a.triggered.connect(lambda _=False, k_=k: self._set_sel_mode(k_))
            g.addAction(a)
            sm.addAction(a)
            self._sel_actions[k] = a
        for a in (self.a_isolate, self.a_hide, self.a_show, self.a_show_all):
            m.addAction(a)
        m.addSeparator()
        for a in (self.a_axes, self.a_status, self.a_dark):
            m.addAction(a)
        m.addSeparator()
        for d in (self.d_tree, self.d_props, self.d_ops, self.d_console, self.d_hist):
            m.addAction(d.toggleViewAction())
        m = mb.addMenu(tr("menu_tools"))
        for k, key in (("fasteners", "tab_fasteners"), ("manual", "tab_manual"), ("holes", "tab_holes"),
                       ("defeature", "tab_defeature"), ("size", "tab_size"), ("prims", "tab_prims"),
                       ("sim", "tab_sim")):
            a = QAction(tr(key), self)
            a.triggered.connect(lambda _=False, k_=k: self.show_panel(k_))
            m.addAction(a)
        m.addSeparator()
        for a in (self.a_measure, self.a_validate, self.a_repair, self.a_compare):
            m.addAction(a)
        m = mb.addMenu(tr("menu_presets"))
        for name in presets.PRESET_NAMES:
            a = QAction(tr(f"pr_{name}"), self)
            a.triggered.connect(lambda _=False, n=name: self.apply_preset(n))
            m.addAction(a)
        m.addSeparator()
        a = QAction(tr("save_preset"), self)
        a.triggered.connect(self.save_preset)
        m.addAction(a)
        m = mb.addMenu(tr("menu_help"))
        for a in (self.a_guide, self.a_limits, self.a_demo, self.a_about):
            m.addAction(a)

    def _build_toolbars(self):
        tb = QToolBar("main")
        tb.setObjectName("tb_main")
        for a in (self.a_open, self.a_save, self.a_export, None, self.a_undo, self.a_redo):
            tb.addSeparator() if a is None else tb.addAction(a)
        self.addToolBar(tb)
        tb = QToolBar("view")
        tb.setObjectName("tb_view")
        tb.addAction(self.a_fit)
        tb.addAction(self.a_views["iso"])
        for k in ("top", "front", "right"):
            a = self.a_views[k]
            tb.addAction(a)
        tb.addSeparator()
        for a in (self.a_wire, self.a_shaded, self.a_edges):
            tb.addAction(a)
        tb.addSeparator()
        tb.addWidget(QLabel(" " + tr("transparency") + " "))
        s = QSlider(Qt.Horizontal)
        s.setRange(0, 90)
        s.setFixedWidth(90)
        s.valueChanged.connect(lambda v: self.viewer.set_transparency(v / 100))
        tb.addWidget(s)
        tb.addSeparator()
        self.sec_axis = QComboBox()
        self.sec_axis.addItems(["—", "X", "Y", "Z"])
        self.sec_axis.setToolTip(tr("section"))
        self.sec_pos = QSlider(Qt.Horizontal)
        self.sec_pos.setRange(0, 100)
        self.sec_pos.setValue(50)
        self.sec_pos.setFixedWidth(90)
        lab = QLabel()
        lab.setPixmap(icon("section", self.dark).pixmap(20, 20))
        tb.addWidget(lab)
        tb.addWidget(self.sec_axis)
        tb.addWidget(self.sec_pos)
        self.sec_axis.currentIndexChanged.connect(self._section)
        self.sec_pos.valueChanged.connect(self._section)
        tb.addSeparator()
        lab = QLabel()
        lab.setPixmap(icon("explode", self.dark).pixmap(20, 20))
        lab.setToolTip(tr("exploded"))
        tb.addWidget(lab)
        ex = QSlider(Qt.Horizontal)
        ex.setRange(0, 200)
        ex.setFixedWidth(90)
        ex.setToolTip(tr("exploded"))
        ex.valueChanged.connect(lambda v: self.viewer.set_explode(v / 100))
        tb.addWidget(ex)
        self.addToolBar(tb)
        tb = QToolBar("tools")
        tb.setObjectName("tb_tools")
        for k, ic, key in (("fasteners", "screw", "tab_fasteners"), ("holes", "hole", "tab_holes"),
                           ("defeature", "defeature", "tab_defeature"), ("size", "filter", "tab_size"),
                           ("prims", "prim", "tab_prims"), ("sim", "sim", "tab_sim")):
            a = QAction(icon(ic, self.dark), tr(key), self)
            a.triggered.connect(lambda _=False, k_=k: self.show_panel(k_))
            self._iconed.append((a, ic))
            tb.addAction(a)
        tb.addSeparator()
        for a in (self.a_protect, self.a_delete, self.a_measure, self.a_validate, self.a_repair,
                  self.a_compare):
            tb.addAction(a)
        self.addToolBar(tb)

    def _build_status(self):
        self.status_label = QLabel(tr("ready"))
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(280)
        self.progress.setRange(0, 1000)
        self.progress.setVisible(False)
        self.statusBar().addWidget(self.status_label, 1)
        self.statusBar().addPermanentWidget(self.progress)
        self._t0 = 0.0

    # ======================================================== utilities
    def log(self, msg: str, level: str = "info"):
        ts = time.strftime("%H:%M:%S")
        prefix = {"warn": "⚠ ", "error": "✖ "}.get(level, "")
        self.console.appendPlainText(f"[{ts}] {prefix}{msg}")

    def confirm(self, items: list[str]) -> bool:
        n = len(items)
        shown = items[:25]
        txt = "\n".join(f"• {x}" for x in shown)
        if n > len(shown):
            txt += "\n" + tr("and_more", n=n - len(shown))
        r = QMessageBox.question(self, tr("confirm"), tr("confirm_apply", n=n, items=txt),
                                 QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return r == QMessageBox.Yes

    def _busy_on(self, label):
        self._t0 = time.time()
        self.status_label.setText(f"{tr('busy')} {label}")
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.d_ops.widget().setEnabled(False)
        QApplication.setOverrideCursor(Qt.BusyCursor)

    def _progress(self, f, msg):
        self.progress.setValue(int(1000 * max(0.0, min(1.0, f))))
        if msg:
            self.status_label.setText(f"{tr('busy')} {msg}")

    def _busy_off(self):
        self.progress.setVisible(False)
        self.status_label.setText(tr("ready"))
        self.d_ops.widget().setEnabled(True)
        QApplication.restoreOverrideCursor()

    def run_bg(self, label, fn, *args, on_done=None, progress=False, **kw):
        if self.runner.busy:
            return False
        if progress:
            kw["progress"] = True

        def err(msg):
            self.log(msg.splitlines()[0], "error")
            QMessageBox.critical(self, tr("error"), msg[:2000])
        return self.runner.run(label, fn, *args, on_done=on_done, on_error=err, **kw)

    def run_op(self, label, op, background=True):
        """Run a model-changing operation through the session (undoable)."""
        if self.session is None:
            return
        if not background:
            res = self.session.run(label, op)
            self._op_done(res)
            return
        self.run_bg(label, self.session.run, label, op, on_done=self._op_done)

    def _op_done(self, res: S.OpResult):
        self.log(tr("op_done", op=res.label, t=res.duration))
        st = ", ".join(f"{tr(k) if k in ('components_removed', 'holes_closed', 'holes_failed', 'features_removed', 'primitives_replaced') else k}={v}"
                       for k, v in res.stats.items() if v)
        if st:
            self.log("   " + st)
        for m in res.messages[:200]:
            self.log("   " + m)
        for w in res.warnings[:200]:
            self.log("   " + w, "warn")
        for x in res.rolled_back:
            self.log("   " + tr("rolled_back", x=x), "warn")
        self.viewer.set_candidates([])
        self.refresh()

    # ============================================================ model
    def refresh(self, fit=False):
        self._fill_tree()
        if self.session is not None:
            self.viewer.set_model(self.session.model, fit=fit)
        self._fill_history()
        self._update_props()
        self.a_undo.setEnabled(bool(self.session and self.session.can_undo()))
        self.a_redo.setEnabled(bool(self.session and self.session.can_redo()))
        name = os.path.basename(self.session.original.source_path) if self.session else ""
        dirty = "*" if self.session and self.saved_version is not self.session.model else ""
        self.setWindowTitle(f"{APP_FULL_NAME} {__version__} — {AUTHOR}" + (f" — {name}{dirty}" if name else ""))

    def _fill_tree(self):
        self._sync = True
        self.tree.blockSignals(True)
        self.tree.clear()
        self._items: dict[str, QTreeWidgetItem] = {}
        if self.session is not None:
            model = self.session.model
            qty: dict = {}
            for n in model.nodes():
                key = n.prototype or n.metadata.get("part_number") or n.name
                qty[key] = qty.get(key, 0) + 1

            def add(node, parent_item):
                vol = node.props().get("volume", 0.0) if node.is_part else model.assembly_volume(node)
                key = node.prototype or node.metadata.get("part_number") or node.name
                it = QTreeWidgetItem([node.name, tr("assembly") if node.kind == "assembly" else tr("part"),
                                      tr("st_protected") if node.protected else tr(f"st_{node.status}"),
                                      f"{vol:,.1f}", str(node.metadata.get("part_number", "")),
                                      str(qty.get(key, 1)) if node.parent is not None else ""])
                it.setTextAlignment(3, Qt.AlignRight | Qt.AlignVCenter)
                it.setTextAlignment(5, Qt.AlignRight | Qt.AlignVCenter)
                it.setData(0, Qt.UserRole, node.uid)
                it.setIcon(0, icon("asm" if node.kind == "assembly" else "part", self.dark))
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(0, Qt.Unchecked if node.hidden else Qt.Checked)
                col = STATUS_COLORS.get(node.status)
                if node.protected:
                    col = "#2fbf55"
                if col:
                    it.setForeground(0, QColor(col))
                    it.setForeground(2, QColor(col))
                if parent_item is None:
                    self.tree.addTopLevelItem(it)
                else:
                    parent_item.addChild(it)
                self._items[node.uid] = it
                for c in node.children:
                    add(c, it)
            add(self.session.model.root, None)
            self.tree.expandToDepth(1)
            for u in self._selection:
                if u in self._items:
                    self._items[u].setSelected(True)
        self.tree.blockSignals(False)
        self._sync = False

    def _fill_history(self):
        self.history.clear()
        if self.session is None:
            return
        self.history.addItem(f"● {os.path.basename(self.session.original.source_path) or 'model'}")
        for e in self.session.undo_stack:
            extra = ""
            if e.result is not None:
                extra = "  " + ", ".join(f"{k}={v}" for k, v in e.result.stats.items() if v)
            self.history.addItem(f"✔ {e.label}{extra}")
        for e in reversed(self.session.redo_stack):
            it_txt = f"↷ {e.label}"
            self.history.addItem(it_txt)

    def _tree_selection(self):
        if self._sync or self.session is None:
            return
        # recursive selection: selecting an assembly selects every child item
        self._sync = True
        self.tree.blockSignals(True)
        for it in list(self.tree.selectedItems()):
            stack = [it.child(i) for i in range(it.childCount())]
            while stack:
                c = stack.pop()
                c.setSelected(True)
                stack += [c.child(i) for i in range(c.childCount())]
        self.tree.blockSignals(False)
        self._sync = False
        uids = [it.data(0, Qt.UserRole) for it in self.tree.selectedItems()]
        self._selection = uids
        parts = self.selected_part_uids()
        self._sync = True
        self.viewer.select_uids(parts)
        self._sync = False
        self._update_props()

    def _set_sel_mode(self, mode: str):
        self.viewer.set_selection_mode(mode)
        if mode == "hole":
            self.show_panel("holes")
            self.log(tr("hole_mode_hint"))

    def _viewer_selection(self):
        if self._sync or self.session is None:
            return
        if self.viewer.sel_mode == "hole":
            self.panels["holes"].from_selection("pick", quiet=True)
            return
        uids = self.viewer.selected_uids()
        self._selection = uids
        self._sync = True
        self.tree.clearSelection()
        for u in uids:
            it = self._items.get(u)
            if it is not None:
                it.setSelected(True)
                self.tree.scrollToItem(it)
        self._sync = False
        self._update_props()

    def _tree_check(self, item, col):
        if self._sync or self.session is None or col != 0:
            return
        n = self.session.model.find(item.data(0, Qt.UserRole))
        if n is not None:
            n.hidden = item.checkState(0) != Qt.Checked
            self.viewer.set_model(self.session.model)

    def _tree_menu(self, pos):
        m = QMenu(self)
        for a in (self.a_isolate, self.a_hide, self.a_show, self.a_show_all, None, self.a_protect,
                  self.a_delete, self.a_rename, None, self.a_export_sel):
            m.addSeparator() if a is None else m.addAction(a)
        a = QAction(tr("rm_identical"), self)
        a.triggered.connect(self.panels["manual"].rm_identical)
        m.addAction(a)
        a = QAction(tr("select_same_pn"), self)
        a.triggered.connect(self.select_same_pn)
        m.addAction(a)
        m.addSeparator()
        item = self.tree.itemAt(pos)
        for key, fn in (("expand_branch", lambda: self._expand(item, True)),
                        ("collapse_branch", lambda: self._expand(item, False)),
                        ("expand_all", self.tree.expandAll), ("collapse_all", self.tree.collapseAll)):
            a = QAction(tr(key), self)
            a.triggered.connect(fn)
            m.addAction(a)
        a = QAction(tr("unprotect"), self)
        a.triggered.connect(lambda: self.panels["manual"].protect(False))
        m.addAction(a)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _expand(self, item, on: bool):
        if item is None:
            return
        stack = [item]
        while stack:
            it = stack.pop()
            it.setExpanded(on)
            stack += [it.child(i) for i in range(it.childCount())]

    def _filter_tree(self, text: str):
        text = text.strip().lower()

        def visit(it) -> bool:
            match = not text or text in it.text(0).lower() or text in it.text(4).lower()
            child_match = False
            for i in range(it.childCount()):
                child_match = visit(it.child(i)) or child_match
            it.setHidden(not (match or child_match))
            if text and child_match:
                it.setExpanded(True)
            return match or child_match
        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i))

    def select_same_pn(self):
        if self.session is None or not self._selection:
            return
        out = []
        for u in self._selection:
            out += [n.uid for n in self.session.model.same_part_number(u)]
        self.select_uids(list(dict.fromkeys(out)))
        self.log(f"{tr('select_same_pn')}: {len(set(out))}")

    def selected_part_uids(self, include_assemblies=False) -> list[str]:
        if self.session is None:
            return []
        out = []
        for u in self._selection:
            n = self.session.model.find(u)
            if n is None:
                continue
            if include_assemblies:
                out.append(u)
            else:
                out += [p.uid for p in n.parts()]
        seen = set()
        return [u for u in out if not (u in seen or seen.add(u))]

    def select_uids(self, uids):
        self._selection = list(uids)
        self._sync = True
        self.tree.clearSelection()
        for u in uids:
            it = self._items.get(u) if hasattr(self, "_items") else None
            if it is not None:
                it.setSelected(True)
        if uids and hasattr(self, "_items") and uids[0] in self._items:
            self.tree.scrollToItem(self._items[uids[0]])
        self.viewer.select_uids(uids)
        self._sync = False
        self._update_props()

    def clear_selection(self):
        self.select_uids([])
        self.viewer.clear_overlays()
        self.viewer.set_candidates([])

    def _update_props(self):
        rows = []
        if self.session is not None:
            if len(self._selection) == 1:
                n = self.session.model.find(self._selection[0])
                if n is not None:
                    rows += [(tr("p_name"), n.name), (tr("p_path"), n.path()),
                             (tr("p_kind"), tr("assembly") if n.kind == "assembly" else tr("part")),
                             (tr("p_status"), tr(f"st_{n.status}")),
                             (tr("p_protected"), tr("yes") if n.is_effectively_protected() else tr("no"))]
                    if n.is_part:
                        p = n.props()
                        d = p["dims"]
                        o = p["obb_dims"]
                        wt = occ.trsf_to_list(n.world_trsf())
                        rows += [(tr("p_volume"), f"{p['volume']:,.4f}"), (tr("p_area"), f"{p['area']:,.4f}"),
                                 (tr("p_bbox"), f"{d[0]:.3f} × {d[1]:.3f} × {d[2]:.3f}"),
                                 (tr("p_obb"), f"{o[0]:.3f} × {o[1]:.3f} × {o[2]:.3f}"),
                                 (tr("p_faces"), str(p["faces"])), (tr("p_edges"), str(p["edges"])),
                                 (tr("p_solids"), str(p["solids"])),
                                 (tr("p_position"), f"({wt[3]:.3f}, {wt[7]:.3f}, {wt[11]:.3f})")]
                        if n.color:
                            rows.append((tr("p_color"), "RGB(" + ", ".join(f"{int(255 * c)}" for c in n.color) + ")"))
                    else:
                        rows.append((tr("p_children"), str(sum(1 for _ in n.parts()))))
                    for k, v in n.metadata.items():
                        rows.append((k, str(v)))
            elif len(self._selection) > 1:
                parts = [self.session.model.find(u) for u in self.selected_part_uids()]
                parts = [p for p in parts if p]
                rows += [(tr("p_children"), str(len(parts))),
                         (tr("p_volume"), f"{sum(p.props()['volume'] for p in parts):,.4f}"),
                         (tr("p_area"), f"{sum(p.props()['area'] for p in parts):,.4f}")]
            else:
                md = self.session.original.metadata
                c = self.session.model.counts()
                rows += [(tr("p_source"), self.session.original.source_path),
                         (tr("p_schema"), str(md.get("schema", md.get("format", "")))),
                         (tr("p_system"), str(md.get("originating_system", ""))),
                         (tr("p_units"), f"{self.session.model.units} (file: {md.get('file_units', '?')})"),
                         (tr("components"), str(c["components"])), (tr("faces"), str(c["faces"])),
                         (tr("edges"), str(c["edges"])), (tr("volume"), f"{c['volume']:,.3f}"),
                         (tr("area"), f"{c['area']:,.3f}")]
        self.props.setRowCount(len(rows))
        for i, (k, v) in enumerate(rows):
            self.props.setItem(i, 0, QTableWidgetItem(k))
            self.props.setItem(i, 1, QTableWidgetItem(v))
        self.props.resizeColumnToContents(0)

    # ============================================================== file
    def open_dialog(self):
        d = self.qs.value("last_dir", os.path.expanduser("~"))
        p, _ = QFileDialog.getOpenFileName(self, tr("open"), d, io_cad.IMPORT_FILTERS + ";;*")
        if p:
            self.open_file(p)

    def _confirm_discard(self) -> bool:
        if self.session is not None and self.session.can_undo() and self.saved_version is not self.session.model:
            return QMessageBox.question(self, tr("warning"), tr("unsaved")) == QMessageBox.Yes
        return True

    def open_file(self, path):
        if path.lower().endswith(".ssproj"):
            return self.open_project(path)
        if not self._confirm_discard():
            return
        self.qs.setValue("last_dir", os.path.dirname(path))
        t0 = time.time()
        split = self.prefs["split_bodies"]

        def job(progress=None):
            m = io_cad.import_cad(path, split, progress)
            for p in m.parts():   # pre-compute properties off the GUI thread
                p.props()
            return m

        def done(m):
            self.session = S.Session(m, self.prefs["undo_levels"])
            self.session.auto_rollback = self.prefs["auto_rollback"]
            self.project_path = None
            self.saved_version = self.session.model
            self._selection = []
            self._add_recent(path)
            self.refresh(fit=True)
            self.viewer.set_view("iso")
            self.log(tr("loaded", p=os.path.basename(path), n=len(m.parts()), t=time.time() - t0))
        self.run_bg(tr("open"), job, progress=True, on_done=done)

    def open_project(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr("open_project"), self.qs.value("last_dir", ""),
                                                  tr("project_filter"))
        if not path or not self._confirm_discard():
            return

        def done(res):
            self.session, settings = res
            self.project_path = path
            self.saved_version = self.session.model
            if settings:
                self.apply_settings(settings)
            self._add_recent(path)
            self.refresh(fit=True)
            self.log(tr("loaded", p=os.path.basename(path), n=len(self.session.model.parts()), t=0.0))
        self.run_bg(tr("open_project"), project.load_project, path, on_done=done)

    def save_project(self, save_as=False):
        if self.session is None:
            return
        path = self.project_path
        if save_as or not path:
            base = os.path.splitext(self.session.original.source_path or "project")[0] + ".ssproj"
            path, _ = QFileDialog.getSaveFileName(self, tr("save_project"), base, tr("project_filter"))
            if not path:
                return
            if not path.endswith(".ssproj"):
                path += ".ssproj"
        project.save_project(path, self.session, self.collect_settings())
        self.project_path = path
        self.saved_version = self.session.model
        self.log(tr("x_done", p=path))
        self.refresh()

    def export(self, content=None):
        if self.session is None:
            QMessageBox.information(self, tr("info"), tr("no_model"))
            return
        src = self.session.original.source_path or os.path.expanduser("~/model.step")
        has_fluid = any(p.metadata.get("fluid_domain") for p in self.session.model.parts())
        dlg = ExportDialog(self, os.path.dirname(src), os.path.splitext(os.path.basename(src))[0],
                           bool(self.selected_part_uids()), has_fluid)
        if content in dlg.rb:
            dlg.rb[content].setChecked(True)
        if not dlg.exec():
            return
        fmt, path, content = dlg.values()
        allow = False
        if os.path.exists(path) and src and os.path.exists(src) and os.path.samefile(path, src):
            if QMessageBox.warning(self, tr("warning"), tr("x_overwrite"),
                                   QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            allow = True
        model = self.session.original if content == "original" else self.session.model
        keep = None
        if content == "selected":
            keep = set(self.selected_part_uids())
        elif content == "fluid":
            keep = {p.uid for p in model.parts() if p.metadata.get("fluid_domain")}

        def job(progress=None):
            if content == "each":
                base, ext = os.path.splitext(path)
                out = []
                for p in model.parts():
                    safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in p.name)
                    fp = f"{base}_{safe}_{p.uid[:6]}{ext}"
                    io_cad.export_model(model, fp, fmt, {p.uid}, allow)
                    out.append(fp)
                return f"{len(out)} files → {os.path.dirname(path)}"
            return io_cad.export_model(model, path, fmt, keep, allow, progress)
        self.run_bg(tr("export"), job, progress=True,
                    on_done=lambda p: self.log(tr("x_done", p=p)))

    def export_report(self):
        if self.session is None:
            return
        base = os.path.splitext(self.session.original.source_path or "report")[0] + "_report.pdf"
        path, _ = QFileDialog.getSaveFileName(self, tr("export_report"), base, tr("rep_formats"))
        if not path:
            return
        vr = validation.validate_model(self.session.model)
        rep = report.comparison(self.session, True, vr)
        labels = {k: tr(k) for k in ("components", "faces", "edges", "volume", "area", "file_size",
                                     "initial", "final", "components_removed", "holes_closed",
                                     "holes_failed", "features_removed", "primitives_replaced",
                                     "faces_removed", "edges_removed", "simplification_percent",
                                     "processing_time_s", "rollbacks", "residual_errors", "operations",
                                     "report_title")}
        ext = os.path.splitext(path)[1].lower()
        if ext == ".csv":
            report.to_csv(rep, path)
        elif ext == ".json":
            report.to_json(rep, path)
        elif ext in (".html", ".htm"):
            report.to_html_file(rep, path, labels)
        else:
            if not path.lower().endswith(".pdf"):
                path += ".pdf"
            from PySide6.QtGui import QPageSize, QPdfWriter, QTextDocument
            doc = QTextDocument()
            doc.setHtml(report.to_html(rep, labels))
            w = QPdfWriter(path)
            w.setPageSize(QPageSize(QPageSize.A4))
            w.setResolution(120)
            doc.setPageSize(w.pageLayout().paintRectPixels(w.resolution()).size())
            doc.print_(w)
        self.log(tr("x_done", p=path))

    def _add_recent(self, path):
        rec = [p for p in self.qs.value("recent", [], type=list) if p != path]
        rec.insert(0, path)
        self.qs.setValue("recent", rec[:10])
        self._fill_recent()

    def _fill_recent(self):
        self.m_recent.clear()
        for p in self.qs.value("recent", [], type=list):
            a = QAction(p, self)
            a.triggered.connect(lambda _=False, p_=p: self.open_file(p_))
            self.m_recent.addAction(a)

    def demo_model(self):
        from ..demo import write_demo_step
        d = QFileDialog.getExistingDirectory(self, tr("demo_model"), os.path.expanduser("~"))
        if d:
            p = write_demo_step(os.path.join(d, "demo_enclosure.step"))
            self.open_file(p)

    # ============================================================ edit
    def undo(self):
        if self.session and self.session.can_undo():
            lab = self.session.undo()
            self.log(f"{tr('undo')}: {lab}")
            self.refresh()

    def redo(self):
        if self.session and self.session.can_redo():
            lab = self.session.redo()
            self.log(f"{tr('redo')}: {lab}")
            self.refresh()

    def rename(self):
        if self.session is None or len(self._selection) != 1:
            return
        n = self.session.model.find(self._selection[0])
        txt, ok = QInputDialog.getText(self, tr("rename"), tr("col_name"), text=n.name)
        if ok and txt.strip():
            self.run_op(tr("rename"), S.op_rename(n.uid, txt.strip()), background=False)

    def isolate(self):
        if self.session is None:
            return
        keep = set(self.selected_part_uids())
        if not keep:
            return
        for p in self.session.model.parts():
            p.hidden = p.uid not in keep
        for n in self.session.model.nodes():
            if not n.is_part:
                n.hidden = False
        self.refresh()

    def set_hidden(self, value):
        if self.session is None:
            return
        for u in self._selection:
            n = self.session.model.find(u)
            if n is not None:
                n.hidden = value
        self.refresh()

    def show_all(self):
        if self.session is None:
            return
        for n in self.session.model.nodes():
            n.hidden = False
        self.refresh()

    def _section(self, *_):
        ax = self.sec_axis.currentText()
        self.viewer.set_section(ax != "—", ax.lower() if ax != "—" else "x", self.sec_pos.value() / 100)

    def set_dark(self, on):
        self.dark = on
        self.prefs["dark"] = on
        self.qs.setValue("dark", on)
        apply_theme(QApplication.instance(), on)
        for a, ic in self._iconed:
            a.setIcon(icon(ic, on))
        tab_icons = {"fasteners": "screw", "manual": "remove", "holes": "hole", "defeature": "defeature",
                     "size": "filter", "prims": "prim", "sim": "sim"}
        for k, idx in self._tab_index.items():
            self.tabs.setTabIcon(idx, icon(tab_icons[k], on))
        self.viewer.set_dark(on)
        self.viewer.view and self.viewer.view.Redraw()

    def preferences(self):
        dlg = PreferencesDialog(self, self.prefs)
        if dlg.exec():
            v = dlg.values()
            lang_changed = v["language"] != self.prefs["language"]
            self.prefs.update(v)
            for k, val in v.items():
                self.qs.setValue(k, val)
            if self.session:
                self.session.auto_rollback = v["auto_rollback"]
                self.session.max_undo = v["undo_levels"]
            self.set_dark(v["dark"])
            self.a_dark.setChecked(v["dark"])
            if lang_changed:
                QMessageBox.information(self, tr("language"), tr("restart_needed"))

    # =========================================================== tools
    def measure(self):
        picks = []
        for uid, sub in self.viewer.selected():
            if sub is not None:
                picks.append(sub)
            else:
                n = self.session.model.find(uid) if self.session else None
                if n is not None:
                    picks.append(n.world_shape())
        txt = measure_text(picks) if picks else tr("m_hint")
        self.log(tr("m_title") + ":\n" + txt)
        QMessageBox.information(self, tr("m_title"), txt)

    def validate(self):
        if self.session is None:
            return
        check = QMessageBox.question(self, tr("v_title"), tr("v_self") + "?") == QMessageBox.Yes
        model = self.session.model

        def done(reps):
            bad = [r for r in reps if not r.ok]
            self.log(tr("v_ok", n=len(reps)) if not bad else tr("v_bad", k=len(bad), n=len(reps)),
                     "info" if not bad else "warn")
            self.select_uids([r.uid for r in bad])
            ValidationDialog(self, reps).exec()
        self.run_bg(tr("validate"), validation.validate_model, model, check, progress=True, on_done=done)

    def repair(self):
        if self.session is None:
            return
        uids = self.selected_part_uids() or [p.uid for p in self.session.model.parts()]
        names = [self.session.model.find(u).name for u in uids]
        if self.confirm(names):
            self.run_op(tr("repair"), S.op_shape_tool(uids, tr("repair"), repair_geometry, "parts_repaired"))

    def compare(self):
        if self.session is None:
            return
        vr = validation.validate_model(self.session.model)
        rep = report.comparison(self.session, False, vr)

        def overlay(on):
            if on:
                self.viewer.show_ghost(self.session.original.world_compound())
            else:
                self.viewer.clear_ghost()
        dlg = CompareDialog(self, rep, overlay, lambda: report.comparison(self.session, True, vr))
        dlg.exec()
        self.viewer.clear_ghost()

    def about(self):
        try:
            from importlib.metadata import version
            ocp_v = version("cadquery-ocp")
        except Exception:
            ocp_v = "?"
        QMessageBox.about(self, tr("about"), tr("about_text", app=APP_FULL_NAME, ver=__version__,
                                                author=AUTHOR, occ=ocp_v))

    # ========================================================= presets
    def _fill_presets(self):
        self.cb_preset.clear()
        for name in presets.PRESET_NAMES:
            self.cb_preset.addItem(tr(f"pr_{name}"), name)
        for name in presets.load_user_presets():
            self.cb_preset.addItem(f"★ {name}", name)

    def collect_settings(self) -> dict:
        return {"fasteners": self.panels["fasteners"].settings(), "holes": self.panels["holes"].settings(),
                "defeature": self.panels["defeature"].settings(), "size_filter": self.panels["size"].settings(),
                "primitives": self.panels["prims"].settings(), "simulation": self.panels["sim"].settings()}

    def apply_settings(self, d: dict):
        for key, panel in (("fasteners", "fasteners"), ("holes", "holes"), ("defeature", "defeature"),
                           ("size_filter", "size"), ("primitives", "prims"), ("simulation", "sim")):
            if key in d:
                self.panels[panel].apply_settings(d[key])

    def apply_preset(self, name):
        allp = presets.all_presets()
        if name not in allp:
            return
        self.apply_settings(allp[name])
        i = self.cb_preset.findData(name)
        if i >= 0:
            self.cb_preset.setCurrentIndex(i)
        self.log(f"{tr('preset')}: {self.cb_preset.currentText()}")

    def save_preset(self):
        name, ok = QInputDialog.getText(self, tr("save_preset"), tr("preset_name"))
        if ok and name.strip():
            presets.save_user_preset(name.strip(), self.collect_settings())
            self._fill_presets()
            self.cb_preset.setCurrentIndex(self.cb_preset.findData(name.strip()))

    # ============================================================ close
    def closeEvent(self, e):
        if self.runner.busy:
            e.ignore()
            return
        if not self._confirm_discard():
            e.ignore()
            return
        self.qs.setValue("geometry", self.saveGeometry())
        self.qs.setValue("state", self.saveState())
        super().closeEvent(e)
