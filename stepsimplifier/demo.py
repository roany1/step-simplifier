"""Procedural demo assembly (electronics enclosure with fasteners).

Used by the test-suite and by *Help > Create demo model*: it produces a real
STEP assembly with named ISO/DIN fasteners, an anonymous screw (to test
geometric recognition), through / blind / counterbored / countersunk holes,
fillets, chamfers, a small boss, engraved marks, a vent-hole array, a PCB with
components, a heat-sink and a fan.
"""
from __future__ import annotations

import math

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet, BRepFilletAPI_MakeChamfer
from OCP.BRepPrimAPI import (BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder,
                             BRepPrimAPI_MakeCone, BRepPrimAPI_MakePrism)
from OCP.gp import gp_Ax2, gp_Pnt, gp_Dir, gp_Vec, gp_Trsf

from .core import occ
from .core.model import Model, Node

Z = gp_Dir(0, 0, 1)


def box(x, y, z, dx, dy, dz):
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), dx, dy, dz).Shape()


def cyl(x, y, z, r, h, d=Z):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z), d), r, h).Shape()


def cone(x, y, z, r1, r2, h):
    return BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(x, y, z), Z), r1, r2, h).Shape()


def cut(a, *tools):
    for t in tools:
        a = BRepAlgoAPI_Cut(a, t).Shape()
    return a


def fuse(a, *tools):
    for t in tools:
        a = BRepAlgoAPI_Fuse(a, t).Shape()
    return a


def hex_prism(cx, cy, z, across_flats, h):
    r = across_flats / math.sqrt(3)
    poly = BRepBuilderAPI_MakePolygon()
    for k in range(6):
        a = math.radians(60 * k)
        poly.Add(gp_Pnt(cx + r * math.cos(a), cy + r * math.sin(a), z))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire()).Face()
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, h)).Shape()


def translate(x, y, z) -> gp_Trsf:
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(x, y, z))
    return t


def socket_head_screw(d=6.0, length=20.0, head_d=10.0, head_h=6.0, socket=5.0):
    """Screw with axis along Z, shank from z=-length to 0, head 0..head_h."""
    shank = cyl(0, 0, -length, d / 2, length)
    head = cyl(0, 0, 0, head_d / 2, head_h)
    s = fuse(head, shank)
    return cut(s, hex_prism(0, 0, head_h - socket * 0.6, socket, socket))


def hex_nut(d=6.0, af=10.0, h=5.0):
    return cut(hex_prism(0, 0, 0, af, h), cyl(0, 0, -1, d / 2, h + 2))


def washer(d_in=6.4, d_out=12.0, t=1.6):
    return cut(cyl(0, 0, 0, d_out / 2, t), cyl(0, 0, -1, d_in / 2, t + 2))


def dowel_pin(d=4.0, length=16.0):
    return cyl(0, 0, -length / 2, d / 2, length)


def base_plate():
    W, D, T = 220.0, 170.0, 12.0
    plate = box(0, 0, 0, W, D, T)
    # fillet the 4 vertical edges
    mk = BRepFilletAPI_MakeFillet(plate)
    for e in occ.edges(plate):
        b = occ.bbox(e)
        if abs((b[5] - b[2]) - T) < 1e-6:
            mk.Add(5.0, e)
    plate = mk.Shape()
    # chamfer top outer straight edges (z == T, long edges)
    ch = BRepFilletAPI_MakeChamfer(plate)
    for e in occ.edges(plate):
        b = occ.bbox(e)
        if abs(b[2] - T) < 1e-6 and abs(b[5] - T) < 1e-6 and occ.edge_curve_type(e) == "line":
            if (b[3] - b[0]) > 100 or (b[4] - b[1]) > 100:
                ch.Add(1.0, e)
    try:
        plate = ch.Shape()
    except Exception:
        pass
    tools = []
    for (x, y) in [(10, 10), (210, 10), (10, 160), (210, 160)]:
        tools.append(cyl(x, y, -1, 3.3, T + 2))                       # through Ø6.6
    tools.append(cyl(110, 10, -1, 3.3, T + 2))                          # counterbored
    tools.append(cyl(110, 10, T - 6, 5.5, 7))
    tools.append(cyl(110, 160, -1, 3.3, T + 2))                         # countersunk
    tools.append(cone(110, 160, T - 3.0, 3.3, 6.3, 3.0001))
    tools.append(cyl(10, 85, T - 8, 2.5, 9))                            # blind Ø5 depth 8
    tools.append(cone(10, 85, T - 8 - 1.44, 0.0, 2.5, 1.44))            # drill tip
    tools.append(cyl(210, 85, -1, 2.0, T + 2))                          # dowel hole Ø4
    # engraved marks (text-like), 0.3 mm deep
    for k in range(5):
        tools.append(box(30 + k * 3, 157, T - 0.3, 1.2, 4, 1))
    plate = cut(plate, *tools)
    plate = fuse(plate, cyl(190, 140, T, 2.0, 1.0))                    # small boss
    return plate


def cover():
    x0, y0, W, D, H, t = 20.0, 20.0, 180.0, 130.0, 60.0, 3.0
    outer = box(x0, y0, 12, W, D, H)
    inner = box(x0 + t, y0 + t, 11, W - 2 * t, D - 2 * t, H - t + 1)
    c = cut(outer, inner)
    vents = [cyl(60 + 10 * i, 85 + 12 * j, 12 + H - t - 1, 1.5, t + 2)
             for i in range(6) for j in (-1, 1)]
    return cut(c, *vents)


def pcb():
    return box(0, 0, 0, 100, 80, 1.6)


def heatsink():
    hs = box(0, 0, 0, 40, 40, 3)
    fins = [box(1 + 4.2 * k, 0, 3, 1.2, 40, 15) for k in range(10)]
    return fuse(hs, *fins)


def fan():
    frame = cut(box(0, 0, 0, 40, 40, 10), cyl(20, 20, -1, 18.5, 12))
    hub = cyl(20, 20, 0, 7, 10)
    return fuse(frame, hub)


def build_demo_model() -> Model:
    root = Node("Demo_Enclosure", kind="assembly")
    root.add(Node("Base_Plate", shape=base_plate(), color=(0.6, 0.62, 0.66), prototype="plate"))
    root.add(Node("Top_Cover", shape=cover(), color=(0.25, 0.3, 0.38), prototype="cover"))

    fas = root.add(Node("Fasteners", kind="assembly"))
    scr = socket_head_screw(6, 22)
    nut = hex_nut()
    wsh = washer()
    for i, (x, y) in enumerate([(10, 10), (210, 10), (10, 160)], 1):
        n = fas.add(Node(f"ISO 4762 M6x22 - {i}", shape=scr, color=(0.15, 0.15, 0.15),
                         prototype="screw_m6"))
        n.trsf = translate(x, y, 12 + 1.6)
        w = fas.add(Node(f"ISO 7089 - 6 - {i}", shape=wsh, color=(0.8, 0.8, 0.8),
                         prototype="washer6"))
        w.trsf = translate(x, y, 12)
        nn = fas.add(Node(f"DIN 934 M6 - {i}", shape=nut, color=(0.5, 0.5, 0.5),
                          prototype="nut_m6"))
        nn.trsf = translate(x, y, -5)
    # anonymous screw: recognised only by geometry
    anon = fas.add(Node("Part_4711", shape=scr, color=(0.15, 0.15, 0.15), prototype="anon"))
    anon.trsf = translate(210, 160, 12)
    pin = fas.add(Node("ISO 8734 4x16", shape=dowel_pin(), color=(0.7, 0.7, 0.7), prototype="pin"))
    pin.trsf = translate(210, 85, 6)

    el = root.add(Node("Electronics", kind="assembly"))
    p = el.add(Node("PCB_Main", shape=pcb(), color=(0.0, 0.45, 0.1), prototype="pcb"))
    p.trsf = translate(40, 45, 20)
    ic = el.add(Node("IC_U1_BGA", shape=box(0, 0, 0, 15, 15, 2), color=(0.1, 0.1, 0.1),
                     prototype="ic"))
    ic.trsf = translate(70, 70, 21.6)
    cap = el.add(Node("CAP_C12", shape=cyl(0, 0, 0, 3, 8), color=(0.2, 0.3, 0.8),
                      prototype="cap"))
    cap.trsf = translate(110, 60, 21.6)
    con = el.add(Node("Connector_J1", shape=box(0, 0, 0, 20, 8, 9), color=(0.9, 0.9, 0.85),
                      prototype="conn"))
    con.trsf = translate(45, 105, 21.6)
    hs = el.add(Node("Heatsink_CPU", shape=heatsink(), color=(0.75, 0.75, 0.8),
                     prototype="hs"))
    hs.trsf = translate(57.5, 57.5, 23.6)
    fn = el.add(Node("Fan_40mm", shape=fan(), color=(0.1, 0.1, 0.1), prototype="fan"))
    fn.trsf = translate(150, 90, 22)
    return Model(root, source_path="", units="mm", metadata={"format": "demo"})


def write_demo_step(path: str, schema: str = "AP214") -> str:
    from .core.io_cad import export_step
    return export_step(build_demo_model(), path, schema)


if __name__ == "__main__":  # pragma: no cover
    import sys
    print(write_demo_step(sys.argv[1] if len(sys.argv) > 1 else "demo_enclosure.step"))
