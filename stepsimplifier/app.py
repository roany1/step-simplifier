"""Application entry point.

    python -m stepsimplifier [file.step | project.ssproj]
"""
from __future__ import annotations

import os
import sys


def selftest() -> int:
    """Headless check of the geometry stack (used by CI on the frozen app)."""
    import tempfile
    from .demo import write_demo_step
    from .core import io_cad, fasteners, holes, session as S
    d = tempfile.mkdtemp()
    p = write_demo_step(os.path.join(d, "demo.step"))
    m = io_cad.import_step(p)
    ses = S.Session(m)
    c = fasteners.recognize(ses.model)
    r = ses.run("selftest", S.op_remove_fasteners([x.uid for x in c], True,
                                                   holes.HoleFilter(max_diameter=20)))
    out = io_cad.export_step(ses.model, os.path.join(d, "out.step"), "AP242")
    ok = r.stats.get("components_removed") == 11 and r.stats.get("holes_closed") == 5 \
        and os.path.getsize(out) > 0
    print("SELFTEST", "OK" if ok else "FAILED", r.stats)
    return 0 if ok else 1


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if "--selftest" in argv:
        return selftest()
    if "--version" in argv:
        from . import __version__, APP_FULL_NAME, AUTHOR
        print(f"{APP_FULL_NAME} {__version__} - {AUTHOR}")
        return 0
    # OpenGL viewer needs a native window; on Linux prefer X11 (xcb) over Wayland.
    if sys.platform.startswith("linux") and "QT_QPA_PLATFORM" not in os.environ \
            and os.environ.get("WAYLAND_DISPLAY"):
        os.environ["QT_QPA_PLATFORM"] = "xcb"
    from PySide6.QtCore import QSettings, Qt, QCoreApplication
    from PySide6.QtWidgets import QApplication
    from . import APP_NAME, ORG_NAME, __version__
    from .i18n import set_language
    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationVersion(__version__)
    qs = QSettings(ORG_NAME, APP_NAME)
    lang = qs.value("language", "")
    if not lang:
        from PySide6.QtCore import QLocale
        lang = "it" if QLocale.system().name().startswith("it") else "en"
        qs.setValue("language", lang)
    set_language(lang)
    from .gui.main_window import MainWindow, apply_theme
    apply_theme(app, qs.value("dark", True, type=bool))
    path = next((a for a in argv[1:] if not a.startswith("-")), None)
    w = MainWindow(path)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
