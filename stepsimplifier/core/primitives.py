"""Replacement of complex components with simple equivalent primitives."""
from __future__ import annotations

import math
from dataclasses import dataclass

from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeSphere
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

from . import occ
from .model import Node

PRIMITIVES = ["box", "cylinder", "sphere", "bbox", "obb", "volume_equivalent",
              "area_equivalent", "custom_box"]


@dataclass
class PrimitiveOptions:
    kind: str = "obb"
    preserve_volume: bool = False
    preserve_area: bool = False
    preserve_center: bool = True          # centroid of the original part
    preserve_envelope: bool = True        # keep the OBB extents (if no volume/area target)
    custom_dims: tuple = (10.0, 10.0, 10.0)
    density: float = 0.0                  # kg/m3, 0 = unknown (mass not handled)


def _obb_frame(shape):
    c, axes, hs = occ.obb(shape)
    bb = occ.bbox(shape, optimal=True)
    d = occ.bbox_dims(bb)
    if d[0] * d[1] * d[2] <= 8 * hs[0] * hs[1] * hs[2] * 1.0001:
        # the axis-aligned box is at least as tight: use it
        c = ((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, (bb[2] + bb[5]) / 2)
        axes = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
        hs = [d[0] / 2, d[1] / 2, d[2] / 2]
    order = sorted(range(3), key=lambda k: -hs[k])     # largest first
    axes = [axes[k] for k in order]
    hs = [hs[k] for k in order]
    # right-handed frame
    z = occ.vcross(axes[0], axes[1])
    axes[2] = occ.vunit(z)
    return c, axes, hs


def _box_in_frame(center, axes, dims):
    """Box of size dims along axes (x=axes[0], y=axes[1]) centred on center."""
    dx, dy, dz = dims
    corner = occ.vsub(center, occ.vadd(occ.vadd(occ.vmul(axes[0], dx / 2), occ.vmul(axes[1], dy / 2)),
                                       occ.vmul(axes[2], dz / 2)))
    ax = gp_Ax2(gp_Pnt(*corner), gp_Dir(*axes[2]), gp_Dir(*axes[0]))
    return BRepPrimAPI_MakeBox(ax, max(dx, 1e-6), max(dy, 1e-6), max(dz, 1e-6)).Shape()


def _scale_to(dims, kind: str, target: float, func):
    """Uniformly scale dims so that func(dims) == target."""
    cur = func(dims)
    if cur <= 0 or target <= 0:
        return dims
    if kind == "volume":
        k = (target / cur) ** (1 / 3)
    else:
        k = (target / cur) ** 0.5
    return tuple(d * k for d in dims)


def make_primitive(shape, opt: PrimitiveOptions):
    """Return the replacement shape in the same (part local) frame."""
    vol = abs(occ.volume(shape)) if occ.solids(shape) else 0.0
    ar = occ.area(shape)
    cen = occ.centroid(shape)
    oc, axes, hs = _obb_frame(shape)
    center = cen if opt.preserve_center else oc
    dims = (2 * hs[0], 2 * hs[1], 2 * hs[2])
    kind = opt.kind

    def box_vol(d):
        return d[0] * d[1] * d[2]

    def box_area(d):
        return 2 * (d[0] * d[1] + d[1] * d[2] + d[0] * d[2])

    if kind == "bbox":
        bb = occ.bbox(shape)
        d = occ.bbox_dims(bb)
        c = cen if opt.preserve_center else ((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, (bb[2] + bb[5]) / 2)
        if opt.preserve_volume and vol > 0:
            d = _scale_to(d, "volume", vol, box_vol)
        elif opt.preserve_area:
            d = _scale_to(d, "area", ar, box_area)
        return _box_in_frame(c, [(1, 0, 0), (0, 1, 0), (0, 0, 1)], d)
    if kind in ("obb", "box", "volume_equivalent", "area_equivalent", "custom_box"):
        d = dims
        if kind == "custom_box":
            d = tuple(opt.custom_dims)
        if kind == "volume_equivalent" or (opt.preserve_volume and kind != "custom_box"):
            if vol > 0:
                d = _scale_to(d, "volume", vol, box_vol)
        elif kind == "area_equivalent" or opt.preserve_area:
            d = _scale_to(d, "area", ar, box_area)
        return _box_in_frame(center, axes, d)
    if kind == "cylinder":
        L = dims[0]
        r = 0.5 * math.sqrt(dims[1] * dims[2]) if not opt.preserve_envelope else 0.5 * max(dims[1], dims[2])
        if opt.preserve_volume and vol > 0:
            r = math.sqrt(vol / (math.pi * L))
        elif opt.preserve_area and ar > 0:
            # 2 pi r^2 + 2 pi r L = A  ->  r = (-L + sqrt(L^2 + 2A/pi)) / 2
            r = 0.5 * (-L + math.sqrt(L * L + 2 * ar / math.pi))
        base = occ.vsub(center, occ.vmul(axes[0], L / 2))
        return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*base), gp_Dir(*axes[0])), max(r, 1e-6),
                                        max(L, 1e-6)).Shape()
    if kind == "sphere":
        if opt.preserve_volume and vol > 0:
            r = (3 * vol / (4 * math.pi)) ** (1 / 3)
        elif opt.preserve_area and ar > 0:
            r = math.sqrt(ar / (4 * math.pi))
        else:
            r = max(dims) / 2
        return BRepPrimAPI_MakeSphere(gp_Pnt(*center), max(r, 1e-6)).Shape()
    raise ValueError(f"unknown primitive {kind}")


def replace_with_primitive(node: Node, opt: PrimitiveOptions) -> dict:
    """Replace the node geometry; returns a dict with before/after properties."""
    old = node.shape
    new = make_primitive(old, opt)
    before = {"volume": abs(occ.volume(old)) if occ.solids(old) else 0.0, "area": occ.area(old),
              "centroid": occ.centroid(old)}
    node.set_shape(new, status="replaced")
    node.metadata["replaced_by"] = opt.kind
    after = {"volume": occ.volume(new), "area": occ.area(new), "centroid": occ.centroid(new)}
    if opt.density > 0 and before["volume"] > 0:
        mass = opt.density * before["volume"] * 1e-9   # kg
        node.metadata["mass_kg"] = mass
        node.metadata["equivalent_density"] = mass / (after["volume"] * 1e-9)
    node.metadata["original_volume"] = before["volume"]
    node.metadata["original_area"] = before["area"]
    return {"before": before, "after": after}


ELECTRONIC_KEYWORDS = ["pcb", "board", "scheda", "connector", "connettore", "conn_", "ic_", "chip",
                       "capacitor", "condensatore", "cap_", "resistor", "resistenza", "inductor",
                       "induttore", "transformer", "trasformatore", "psu", "power supply",
                       "alimentatore", "module", "modulo", "som", "cpu", "gpu", "fpga", "dimm",
                       "ram", "ssd", "relay", "relè", "rele", "crystal", "quarzo", "led", "diode",
                       "diodo", "transistor", "mosfet", "bga", "qfp", "qfn", "soic", "sot", "dip",
                       "header", "socket", "usb", "rj45", "hdmi"]


def electronic_candidates(model, extra_keywords=()) -> list[Node]:
    import re
    kws = [k.lower() for k in list(ELECTRONIC_KEYWORDS) + list(extra_keywords)]
    out = []
    for p in model.parts():
        low = p.name.lower()
        for k in kws:
            if len(k) <= 3:
                if re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", low):
                    out.append(p)
                    break
            elif k in low:
                out.append(p)
                break
    return out
