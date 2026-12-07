"""Geometric properties of parts used by recognition, filters and reports."""
from __future__ import annotations

import math

from . import occ


def compute_properties(shape) -> dict:
    if shape is None or shape.IsNull():
        return {}
    fl = occ.faces(shape)
    sl = occ.solids(shape)
    vol = abs(occ.volume_precise(shape)) if sl else 0.0
    ar = occ.area(shape)
    bb = occ.bbox(shape)
    dims = occ.bbox_dims(bb)
    try:
        center, axes, hs = occ.obb(shape)
        obb_dims = sorted((2 * h for h in hs), reverse=True)
    except Exception:
        center, axes, hs = None, None, None
        obb_dims = sorted(dims, reverse=True)
    surf_count: dict[str, int] = {}
    surf_area: dict[str, float] = {}
    max_cyl_r = 0.0
    for f in fl:
        t = occ.surface_type(f)
        surf_count[t] = surf_count.get(t, 0) + 1
        a = occ.area(f)
        surf_area[t] = surf_area.get(t, 0.0) + a
        if t == "cylinder":
            try:
                max_cyl_r = max(max_cyl_r, occ.face_info(f)["radius"])
            except Exception:
                pass
    diag = math.sqrt(sum(d * d for d in dims))
    diameter = 2 * max_cyl_r if max_cyl_r > 0 else (obb_dims[1] if len(obb_dims) > 1 else 0.0)
    return {
        "volume": vol,
        "area": ar,
        "bbox": bb,
        "dims": dims,
        "obb_dims": obb_dims,            # sorted descending
        "obb_center": center,
        "obb_axes": axes,
        "obb_half": hs,
        "char_length": diag,
        "diameter": diameter,
        "thickness": obb_dims[-1] if obb_dims else 0.0,
        "faces": len(fl),
        "edges": len(occ.edges(shape)),
        "solids": len(sl),
        "surf_count": surf_count,
        "surf_area": surf_area,
        "signature": signature(vol, ar, obb_dims, len(fl)),
    }


def signature(vol, ar, obb_dims, nfaces, rel=1e-3) -> str:
    """Geometric fingerprint used to detect identical components."""
    def q(x):
        if x <= 0:
            return "0"
        e = math.floor(math.log10(x))
        return f"{round(x / 10 ** e / rel) * rel:.3f}e{e}"
    return "|".join([q(vol), q(ar)] + [q(d) for d in obb_dims] + [str(nfaces)])


def principal_axis(shape):
    """Return (centroid, axis direction, is_axisymmetric, moments).

    The symmetry axis of an axisymmetric part is the principal axis whose
    moment differs from the other two (which are equal).
    """
    p = occ.volume_props(shape)
    c = p.CentreOfMass()
    pp = p.PrincipalProperties()
    I1, I2, I3 = pp.Moments()
    axes = [pp.FirstAxisOfInertia(), pp.SecondAxisOfInertia(), pp.ThirdAxisOfInertia()]
    mom = [I1, I2, I3]
    pairs = [(0, 1, 2), (0, 2, 1), (1, 2, 0)]
    best = None
    for a, b, odd in pairs:
        rel = abs(mom[a] - mom[b]) / max(abs(mom[a]), abs(mom[b]), 1e-30)
        if best is None or rel < best[0]:
            best = (rel, odd)
    rel, odd = best
    d = axes[odd]
    return (c.X(), c.Y(), c.Z()), (d.X(), d.Y(), d.Z()), rel < 0.02, mom
