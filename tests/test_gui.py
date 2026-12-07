"""GUI smoke test (offscreen Qt platform; the OpenGL view degrades gracefully)."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def app():
    a = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield a


def _wait(app, w, timeout=120):
    t = time.time()
    while w.runner.busy and time.time() - t < timeout:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


@pytest.mark.parametrize("lang", ["en", "it"])
def test_main_window_workflow(app, demo_step, lang, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QMessageBox
    from stepsimplifier.i18n import set_language
    set_language(lang)
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: QMessageBox.Ok))
    from stepsimplifier.gui.main_window import MainWindow
    w = MainWindow()
    w.show()
    w.open_file(demo_step)
    _wait(app, w)
    assert w.session is not None and len(w.session.model.parts()) == 21
    w.apply_preset("thermal")
    fp = w.panels["fasteners"]
    fp.analyze()
    _wait(app, w)
    assert fp.table.rowCount() == 11
    fp.apply()
    _wait(app, w)
    assert len(w.session.model.parts()) == 10
    assert w.session.totals()["holes_closed"] == 5
    dp = w.panels["defeature"]
    dp.analyze()
    _wait(app, w)
    assert dp.table.rowCount() > 0
    w.undo()
    w.redo()
    p = str(tmp_path / "w.ssproj")
    w.project_path = p
    w.save_project()
    assert os.path.exists(p)
    w.close()
