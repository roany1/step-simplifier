"""Small vector icons drawn at run time (no external image files needed)."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

_cache: dict[str, QIcon] = {}


def _pm(draw, color="#d0d6e0") -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), 4.5)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    draw(p)
    p.end()
    return QIcon(pm)


def _cube(p, fill=None):
    top = QPolygonF([QPointF(32, 8), QPointF(56, 20), QPointF(32, 32), QPointF(8, 20)])
    left = QPolygonF([QPointF(8, 20), QPointF(32, 32), QPointF(32, 58), QPointF(8, 46)])
    right = QPolygonF([QPointF(32, 32), QPointF(56, 20), QPointF(56, 46), QPointF(32, 58)])
    for poly, c in ((top, "#6fa8dc"), (left, "#3d78b5"), (right, "#2a5a8c")):
        if fill:
            p.setBrush(QColor(c))
        p.drawPolygon(poly)


def icon(name: str, dark: bool = True) -> QIcon:
    key = f"{name}:{dark}"
    if key in _cache:
        return _cache[key]
    col = "#d0d6e0" if dark else "#34404f"
    acc = "#ff9a1f"

    def d_open(p):
        p.drawRect(10, 22, 44, 30)
        p.drawLine(10, 22, 18, 12)
        p.drawLine(18, 12, 32, 12)
        p.drawLine(32, 12, 36, 22)

    def d_save(p):
        p.drawRect(10, 10, 44, 44)
        p.drawRect(20, 10, 22, 14)
        p.drawRect(18, 34, 28, 20)

    def d_export(p):
        p.drawRect(10, 26, 32, 28)
        p.drawLine(30, 34, 54, 10)
        p.drawLine(40, 10, 54, 10)
        p.drawLine(54, 10, 54, 24)

    def d_undo(p):
        path = QPainterPath(QPointF(18, 26))
        path.cubicTo(30, 10, 56, 16, 50, 42)
        p.drawPath(path)
        p.drawLine(18, 26, 16, 12)
        p.drawLine(18, 26, 31, 30)

    def d_redo(p):
        path = QPainterPath(QPointF(46, 26))
        path.cubicTo(34, 10, 8, 16, 14, 42)
        p.drawPath(path)
        p.drawLine(46, 26, 48, 12)
        p.drawLine(46, 26, 33, 30)

    def d_fit(p):
        for (a, b, c, d) in ((8, 20, 8, 8), (8, 8, 20, 8), (56, 20, 56, 8), (56, 8, 44, 8),
                             (8, 44, 8, 56), (8, 56, 20, 56), (56, 44, 56, 56), (56, 56, 44, 56)):
            p.drawLine(a, b, c, d)
        p.drawRect(22, 22, 20, 20)

    def d_iso(p):
        _cube(p, True)

    def d_wire(p):
        _cube(p, False)

    def d_shaded(p):
        p.setPen(Qt.NoPen)
        _cube(p, True)

    def d_edges(p):
        _cube(p, True)

    def d_screw(p):
        p.drawRect(20, 8, 24, 12)
        p.drawLine(26, 20, 26, 56)
        p.drawLine(38, 20, 38, 56)
        for y in range(26, 56, 7):
            p.drawLine(24, y, 40, y + 4)

    def d_hole(p):
        p.drawEllipse(QRectF(10, 10, 44, 44))
        pen = p.pen()
        pen.setColor(QColor(acc))
        p.setPen(pen)
        p.setBrush(QColor(acc))
        p.drawEllipse(QRectF(24, 24, 16, 16))

    def d_defeature(p):
        path = QPainterPath(QPointF(8, 54))
        path.lineTo(8, 30)
        path.quadTo(8, 10, 28, 10)
        path.lineTo(56, 10)
        p.drawPath(path)
        pen = p.pen()
        pen.setColor(QColor(acc))
        p.setPen(pen)
        p.drawLine(8, 10, 22, 10)
        p.drawLine(8, 10, 8, 24)

    def d_filter(p):
        p.drawPolygon(QPolygonF([QPointF(8, 10), QPointF(56, 10), QPointF(36, 34),
                                 QPointF(36, 54), QPointF(28, 50), QPointF(28, 34)]))

    def d_prim(p):
        p.drawRect(10, 26, 22, 28)
        p.drawEllipse(QRectF(34, 10, 22, 22))

    def d_sim(p):
        for y in (16, 32, 48):
            path = QPainterPath(QPointF(8, y))
            path.cubicTo(22, y - 10, 38, y + 10, 56, y)
            p.drawPath(path)

    def d_validate(p):
        p.drawLine(12, 34, 26, 48)
        p.drawLine(26, 48, 54, 16)

    def d_repair(p):
        p.drawLine(14, 50, 40, 24)
        p.drawEllipse(QRectF(36, 8, 20, 20))

    def d_compare(p):
        p.drawRect(8, 14, 22, 36)
        p.drawRect(34, 14, 22, 36)
        p.drawLine(32, 8, 32, 56)

    def d_measure(p):
        p.drawLine(8, 48, 48, 8)
        for k in range(5):
            x = 14 + k * 8
            p.drawLine(x, 48 - (x - 8), x + 5, 48 - (x - 8) + 5)

    def d_section(p):
        _cube(p, False)
        pen = p.pen()
        pen.setColor(QColor(acc))
        p.setPen(pen)
        p.drawLine(4, 34, 60, 24)

    def d_explode(p):
        p.drawRect(22, 22, 20, 20)
        for (a, b, c, d) in ((20, 20, 8, 8), (44, 20, 56, 8), (20, 44, 8, 56), (44, 44, 56, 56)):
            p.drawLine(a, b, c, d)

    def d_protect(p):
        path = QPainterPath(QPointF(32, 6))
        path.lineTo(54, 14)
        path.quadTo(54, 46, 32, 58)
        path.quadTo(10, 46, 10, 14)
        path.closeSubpath()
        p.drawPath(path)

    def d_remove(p):
        p.drawLine(16, 16, 48, 48)
        p.drawLine(48, 16, 16, 48)

    def d_asm(p):
        p.drawRect(8, 8, 20, 20)
        p.drawRect(36, 36, 20, 20)
        p.drawLine(18, 28, 18, 46)
        p.drawLine(18, 46, 36, 46)

    def d_part(p):
        _cube(p, True)

    draws = {"open": d_open, "save": d_save, "export": d_export, "undo": d_undo, "redo": d_redo,
             "fit": d_fit, "iso": d_iso, "wire": d_wire, "shaded": d_shaded, "edges": d_edges,
             "screw": d_screw, "hole": d_hole, "defeature": d_defeature, "filter": d_filter,
             "prim": d_prim, "sim": d_sim, "validate": d_validate, "repair": d_repair,
             "compare": d_compare, "measure": d_measure, "section": d_section,
             "explode": d_explode, "protect": d_protect, "remove": d_remove, "asm": d_asm,
             "part": d_part}
    ic = _pm(draws.get(name, d_part), col)
    _cache[key] = ic
    return ic
