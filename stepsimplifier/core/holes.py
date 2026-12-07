"""Hole recognition and Automatic Hole Healing.

Recognition (per part, in the part local frame)
    * seed faces: *inner* cylindrical faces (normal pointing to the axis);
    * growth: coaxial inner cylinders / cones, planar faces perpendicular to the
      axis that lie completely inside the hole radius (counter-bore steps,
      blind bottoms), spline faces inside the radius (modelled threads);
    * classification: through / blind (number of boundary loops), cylindrical /
      conical, counter-bored, countersunk, threaded, irregular openings
      (inner loops of planar faces not made of cylinders).

Healing modifies the real B-Rep:
    * ``defeature`` - OCCT ``BRepAlgoAPI_Defeaturing``: the hole faces are
      removed and the adjacent faces are extended and intersected to rebuild a
      closed solid (covers methods 1, 2 and 3 of the specification);
    * ``fill`` - volumetric filling: a revolved plug matching the hole envelope is
      fused with the solid, then coplanar faces are unified (method 4);
    * every result is then healed (ShapeFix, method 5) and validated as a solid
      (method 6). If validation fails the original geometry is kept.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable, Optional

from OCP.BRep import BRep_Tool
from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing, BRepAlgoAPI_Fuse
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

from . import occ
from .model import Model, Node

HOLE_TYPES = ["through", "blind", "threaded", "countersunk", "counterbored", "cylindrical",
              "conical", "rectangular", "square", "elliptical", "slot", "single_d", "double_d",
              "dsub", "anti_rotation", "mixed", "irregular"]
# Shapes of constant-profile (prismatic) openings, classified from their contour.
PROFILE_KINDS = ["rectangular", "square", "elliptical", "slot", "single_d", "double_d", "dsub",
                 "anti_rotation", "mixed", "irregular"]


@dataclass
class Hole:
    id: str
    part_uid: str
    face_ids: list[int]
    tags: set = field(default_factory=set)
    diameter: float = 0.0          # smallest diameter
    max_diameter: float = 0.0
    depth: float = 0.0
    axis_point: tuple = (0.0, 0.0, 0.0)   # local frame
    axis_dir: tuple = (0.0, 0.0, 1.0)
    axial_range: tuple = (0.0, 0.0)
    world_point: tuple = (0.0, 0.0, 0.0)
    world_dir: tuple = (0.0, 0.0, 1.0)
    openings: int = 0
    vent: bool = False
    protected: bool = False
    associated_with: str = ""       # uid of the fastener that occupied it
    selected: bool = True
    profile: object = field(default=None, repr=False)   # contour wire of prismatic openings
    profile_kind: str = ""          # rectangular, slot, single_d, dsub ... (prismatic openings)
    area: float = 0.0               # opening (profile) area, prismatic openings
    size: float = 0.0               # largest dimension of the opening
    host_face: int = -1             # planar face that carries the contour

    @property
    def kind(self) -> str:
        order = PROFILE_KINDS + ["countersunk", "counterbored", "threaded", "through", "blind",
                                 "conical", "cylindrical"]
        return ", ".join(t for t in order if t in self.tags)

    def as_dict(self) -> dict:
        d = dict(self.__dict__)
        d.pop("profile", None)
        d["tags"] = sorted(self.tags)
        return d


@dataclass
class HoleFilter:
    types: set = field(default_factory=lambda: set(HOLE_TYPES))
    min_diameter: float = 0.0
    max_diameter: float = 1e9
    min_depth: float = 0.0
    max_depth: float = 1e9
    keep_vents: bool = True
    keep_functional: bool = False
    functional_min_diameter: float = 20.0   # holes larger than this are 'functional passages'
    max_wall: float = 1e9                   # max wall thickness (depth) of openings to close
    max_size: float = 1e9                   # max opening dimension
    protected_ids: set = field(default_factory=set)
    only_ids: Optional[set] = None          # 'close only selected holes'

    def accepts(self, h: Hole) -> bool:
        if h.id in self.protected_ids or h.protected:
            return False
        if self.only_ids is not None and h.id not in self.only_ids:
            return False
        if self.keep_vents and h.vent:
            return False
        if self.keep_functional and h.max_diameter >= self.functional_min_diameter:
            return False
        if not (self.min_diameter - 1e-9 <= h.diameter <= self.max_diameter + 1e-9):
            return False
        if not (self.min_depth - 1e-9 <= h.depth <= self.max_depth + 1e-9):
            return False
        opening = bool(h.profile_kind) or "irregular" in h.tags
        if opening and h.depth > self.max_wall + 1e-9:          # wall openings only
            return False
        if opening and max(h.size, h.max_diameter) > self.max_size + 1e-9:
            return False
        # A hole must match at least one enabled type for each tag family.
        fam_through = {"through", "blind"} & h.tags
        if fam_through and not (fam_through & self.types):
            return False
        if h.profile_kind:
            return h.profile_kind in self.types
        if "irregular" in h.tags:
            return "irregular" in self.types
        if "threaded" in h.tags and "threaded" not in self.types:
            return False
        if "countersunk" in h.tags and "countersunk" not in self.types:
            return False
        if "counterbored" in h.tags and "counterbored" not in self.types:
            return False
        fam_shape = {"cylindrical", "conical"} & h.tags
        if fam_shape and not (fam_shape & self.types):
            return False
        return True


# ================================================================ detection

def _vertex_points(face) -> list:
    return [occ._p(occ.static(BRep_Tool, "Pnt")(v)) for v in occ.vertices(face)]


def _edge_samples(face, n: int = 6) -> list:
    """Points sampled on the edges of a face (robust for full circles)."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    pts = []
    for e in occ.edges(face):
        try:
            c = BRepAdaptor_Curve(e)
            a, b = c.FirstParameter(), c.LastParameter()
            for k in range(n):
                p = c.Value(a + (b - a) * k / (n - 1))
                pts.append((p.X(), p.Y(), p.Z()))
        except Exception:
            pass
    return pts or _vertex_points(face)


def _radial_extent(face, loc, d) -> tuple[float, float, float, float]:
    """(min radius, max radius, min axial, max axial) of a face around an axis."""
    pts = _edge_samples(face)
    rs = [occ.point_line_distance(p, loc, d) for p in pts]
    ts = [occ.project_on_axis(p, loc, d) for p in pts]
    return min(rs), max(rs), min(ts), max(ts)


def _is_inner_revolved(face, fi) -> bool:
    p, n = occ.face_sample_point(face)
    if n is None:
        return False
    d = occ.vunit(fi["axis_dir"])
    to_axis = occ.vsub(fi["axis_loc"], p)
    to_axis = occ.vsub(to_axis, occ.vmul(d, occ.vdot(to_axis, d)))
    if occ.vnorm(to_axis) < 1e-9:
        return False
    return occ.vdot(n, to_axis) > 0


def detect_holes(shape, part_uid: str = "", tol: float = 1e-3, max_diameter: float = 1e9,
                 include_irregular: bool = True) -> list[Hole]:
    fl, adj, shared = occ.face_adjacency(shape)
    infos = []
    for f in fl:
        try:
            infos.append(occ.face_info(f))
        except Exception:
            infos.append({"type": "other"})
    inner = {}
    for i, (f, fi) in enumerate(zip(fl, infos)):
        if fi["type"] in ("cylinder", "cone"):
            try:
                inner[i] = _is_inner_revolved(f, fi)
            except Exception:
                inner[i] = False
    assigned: set[int] = set()
    holes: list[Hole] = []
    # 1) constant-profile openings (D, double-D, D-SUB, slots, rectangles, ...)
    if include_irregular:
        holes += _prismatic_openings(fl, infos, adj, assigned, part_uid, tol)
    # 2) revolved holes (cylindrical, conical, counter-bored, countersunk, blind, threaded)
    seeds = sorted((i for i, v in inner.items() if v and infos[i]["type"] == "cylinder"),
                   key=lambda i: infos[i]["radius"])
    for seed in seeds:
        if seed in assigned:
            continue
        loc = infos[seed]["axis_loc"]
        d = occ.vunit(infos[seed]["axis_dir"])
        if 2 * infos[seed]["radius"] > max_diameter:
            continue
        group = {seed}
        rmin_, rmax, _, _ = _radial_extent(fl[seed], loc, d)
        rmax = max(rmax, infos[seed]["radius"])
        changed = True
        while changed:
            changed = False
            for i in list(group):
                for j in adj[i]:
                    if j in group or j in assigned:
                        continue
                    fj = infos[j]
                    t = fj["type"]
                    ok = False
                    if t in ("cylinder", "cone") and inner.get(j):
                        if occ.parallel(fj["axis_dir"], d, 1.0) and \
                                occ.point_line_distance(fj["axis_loc"], loc, d) < max(tol, 1e-3 * rmax):
                            ok = True
                    elif t == "plane":
                        if occ.parallel(fj["normal"], d, 1.0):
                            r0, r1, _, _ = _radial_extent(fl[j], loc, d)
                            if r1 <= rmax * 1.0001 + tol:
                                ok = True
                            elif r0 <= rmax * 1.0001 + tol and all(
                                    k in group or (infos[k]["type"] in ("cylinder", "cone")
                                                   and inner.get(k)
                                                   and occ.parallel(infos[k]["axis_dir"], d, 1.0)
                                                   and occ.point_line_distance(
                                                       infos[k]["axis_loc"], loc, d) < max(tol, 1e-3 * r1))
                                    for k in adj[j]):
                                # counter-bore step: annulus bounded only by hole walls
                                ok = True
                                rmax = max(rmax, r1)
                    elif t in ("bspline", "bezier", "revolution", "torus", "other", "offset"):
                        r0, r1, _, _ = _radial_extent(fl[j], loc, d)
                        if r1 <= rmax * 1.35 + tol:
                            ok = True
                    if ok:
                        group.add(j)
                        changed = True
                        if t in ("cylinder", "cone", "bspline", "revolution", "torus"):
                            _, r1, _, _ = _radial_extent(fl[j], loc, d)
                            if r1 > rmax:
                                rmax = r1
        # A real hole wall closes around its axis: concave blends (partial cylinders)
        # are not holes.
        r_seed = infos[seed]["radius"]
        cover = 0.0
        for i in group:
            fi = infos[i]
            if fi["type"] == "cylinder" and abs(fi["radius"] - r_seed) <= max(tol, 1e-4 * r_seed):
                cover += abs(fi["u"][1] - fi["u"][0])
        if cover < 1.6 * math.pi:
            continue
        assigned |= group
        holes.append(_classify(f"{part_uid}:h{len(holes) + 1}", part_uid, sorted(group), fl,
                               infos, adj, loc, d))
    # 3) any other opening bounded by an inner loop of a planar face
    if include_irregular:
        holes += _irregular_openings(shape, fl, infos, adj, assigned, part_uid, len(holes))
    return holes


def _ruled_along(face, fi: dict, n) -> bool:
    """True if the face is a wall swept along direction n (plane, cylinder, extrusion)."""
    t = fi["type"]
    if t == "plane":
        return abs(occ.vdot(occ.vunit(fi["normal"]), n)) < 0.02
    if t == "cylinder":
        return occ.parallel(fi["axis_dir"], n, 1.0)
    if t == "extrusion":
        try:
            from OCP.BRepAdaptor import BRepAdaptor_Surface
            dd = BRepAdaptor_Surface(face, True).Direction()
            return occ.parallel((dd.X(), dd.Y(), dd.Z()), n, 1.0)
        except Exception:
            return False
    if t in ("bspline", "other"):
        # accept free-form walls whose normals are all perpendicular to n
        try:
            for fu in (0.2, 0.5, 0.8):
                for fv in (0.2, 0.5, 0.8):
                    u = fi["u"][0] + fu * (fi["u"][1] - fi["u"][0])
                    v = fi["v"][0] + fv * (fi["v"][1] - fi["v"][0])
                    _, nn = occ.face_point_normal(face, u, v)
                    if nn is None or abs(occ.vdot(nn, n)) > 0.02:
                        return False
            return True
        except Exception:
            return False
    return False


def classify_profile(wire, n=None) -> tuple[str, dict]:
    """Classify a closed planar contour.

    Returns (kind, data) where kind is one of ``circle`` or PROFILE_KINDS.
    Arcs on the same circle and collinear segments are merged first, so a
    contour split into several edges by the CAD system is classified correctly.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line, GeomAbs_Circle, GeomAbs_Ellipse
    lines, arcs, other = [], [], 0
    ellipses = 0
    for e in occ.edges(wire):
        try:
            c = BRepAdaptor_Curve(e)
            t = c.GetType()
        except Exception:
            other += 1
            continue
        if t == GeomAbs_Line:
            a, b = c.Value(c.FirstParameter()), c.Value(c.LastParameter())
            p, q = (a.X(), a.Y(), a.Z()), (b.X(), b.Y(), b.Z())
            lines.append([p, q, occ.vunit(occ.vsub(q, p)), occ.vnorm(occ.vsub(q, p))])
        elif t == GeomAbs_Circle:
            ci = c.Circle()
            cc = ci.Location()
            arcs.append([(cc.X(), cc.Y(), cc.Z()), ci.Radius(), abs(c.LastParameter() - c.FirstParameter())])
        elif t == GeomAbs_Ellipse:
            ellipses += 1
        else:
            ca = _canonical_edge(c)
            if ca is None:
                other += 1
            elif ca[0] == "line":
                lines.append([ca[1], ca[2], occ.vunit(occ.vsub(ca[2], ca[1])), occ.vnorm(occ.vsub(ca[2], ca[1]))])
            else:
                arcs.append([ca[1], ca[2], ca[3]])
    # merge arcs of the same circle
    merged: list = []
    for a in arcs:
        for m in merged:
            if abs(m[1] - a[1]) <= 1e-4 * max(a[1], 1.0) and occ.vnorm(occ.vsub(m[0], a[0])) <= 1e-4 * max(a[1], 1.0):
                m[2] += a[2]
                break
        else:
            merged.append(list(a))
    arcs = merged
    # merge collinear segments
    ml: list = []
    for ln in lines:
        for m in ml:
            if occ.parallel(m[2], ln[2], 0.1) and occ.point_line_distance(ln[0], m[0], m[2]) < 1e-6:
                m[3] += ln[3]
                break
        else:
            ml.append(list(ln))
    lines = ml
    data = {"lines": len(lines), "arcs": len(arcs), "ellipses": ellipses, "other": other}
    if other and not lines and not arcs:
        fit = _conic_fit(wire)
        if fit == "ellipse":
            return "elliptical", data
        if fit == "circle":
            return "circle", data
    if other:
        return "irregular", data
    if ellipses and not lines and not arcs:
        return "elliptical", data
    if ellipses:
        return "mixed", data
    full = [a for a in arcs if a[2] >= 2 * math.pi - 1e-3]
    if len(arcs) == 1 and not lines and full:
        data["radius"] = arcs[0][1]
        return "circle", data

    def parallel_pairs(ls):
        return sum(1 for i in range(len(ls)) for j in range(i + 1, len(ls))
                   if occ.parallel(ls[i][2], ls[j][2], 1.0))

    def rect_like(ls):
        if len(ls) != 4:
            return False
        perp = sum(1 for i in range(4) for j in range(i + 1, 4)
                   if abs(occ.vdot(ls[i][2], ls[j][2])) < 0.02)
        return perp == 4 and parallel_pairs(ls) == 2

    def trapezoid(ls):
        return len(ls) == 4 and parallel_pairs(ls) == 1
    if lines:
        size = max(l_[3] for l_ in lines)
    else:
        size = 1.0
    small_arcs = bool(arcs) and bool(lines) and all(
        a[2] <= 2 * math.pi / 3 + 1e-3 and a[1] <= 0.25 * size for a in arcs)
    if not arcs and rect_like(lines) or (len(arcs) == 4 and small_arcs and rect_like(lines)):
        ls = sorted(l_[3] for l_ in lines)
        # side lengths including the rounded corners
        r = arcs[0][1] if arcs else 0.0
        a_, b_ = ls[0] + 2 * r, ls[-1] + 2 * r
        data.update(width=a_, length=b_, corner_radius=r)
        return ("square" if abs(a_ - b_) <= 1e-3 * max(a_, b_) else "rectangular"), data
    if (not arcs and trapezoid(lines)) or (len(arcs) == 4 and small_arcs and trapezoid(lines)):
        return "dsub", data
    if len(lines) == 2 and len(arcs) == 2 and parallel_pairs(lines) == 1:
        same_circle = abs(arcs[0][1] - arcs[1][1]) < 1e-4 * arcs[0][1] and \
            occ.vnorm(occ.vsub(arcs[0][0], arcs[1][0])) < 1e-4 * max(arcs[0][1], 1.0)
        if same_circle:
            data["radius"] = arcs[0][1]
            return "double_d", data
        r = arcs[0][1]
        gap = occ.point_line_distance(lines[1][0], lines[0][0], lines[0][2])
        if abs(gap - 2 * r) <= 1e-3 * max(gap, 1.0) and all(abs(a[2] - math.pi) < 1e-2 for a in arcs):
            data.update(width=2 * r)
            return "slot", data
        return "mixed", data
    if len(lines) == 2 and len(arcs) == 1 and parallel_pairs(lines) == 1 and arcs[0][2] < 2 * math.pi:
        # two flats cut from the same circle (arcs merged above)
        r = arcs[0][1]
        if all(occ.point_line_distance(arcs[0][0], l_[0], l_[2]) < r for l_ in lines):
            data["radius"] = r
            return "double_d", data
    if len(lines) == 1 and len(arcs) == 1 and arcs[0][2] > math.pi:
        data["radius"] = arcs[0][1]
        return "single_d", data
    if len(arcs) == 1 and len(lines) >= 2 and arcs[0][2] > 1.5 * math.pi:
        data["radius"] = arcs[0][1]
        return "anti_rotation", data
    if arcs and lines:
        return "mixed", data
    if lines and not arcs:
        return "irregular", data
    return "mixed", data


def _canonical_edge(c, tol: float = 1e-4):
    """Recognise a free-form edge curve as a line or a circular arc (by sampling).

    Returns ("line", p0, p1) | ("arc", centre, radius, span) | None.
    """
    import numpy as np
    a, b = c.FirstParameter(), c.LastParameter()
    P = []
    for k in range(25):
        q = c.Value(a + (b - a) * k / 24)
        P.append((q.X(), q.Y(), q.Z()))
    P = np.array(P)
    chord = P[-1] - P[0]
    L = np.linalg.norm(chord)
    if L > 1e-9:
        u = chord / L
        dev = np.linalg.norm(np.cross(P - P[0], u), axis=1).max()
        if dev <= tol:
            return ("line", tuple(P[0]), tuple(P[-1]))
    # circle through three points, then check all samples
    p1, p2, p3 = P[0], P[12], P[-1] if L > 1e-9 else P[18]
    v1, v2 = p2 - p1, p3 - p1
    nrm = np.cross(v1, v2)
    nn = np.dot(nrm, nrm)
    if nn < 1e-18:
        return None
    centre = p1 + (np.dot(v2, v2) * np.cross(nrm, v1) + np.dot(v1, v1) * np.cross(v2, nrm)) / (2 * nn)
    r = np.linalg.norm(P - centre, axis=1)
    R = r.mean()
    if np.abs(r - R).max() > tol or abs(np.dot(P - centre, nrm / np.sqrt(nn))).max() > tol:
        return None
    # swept angle
    e1 = (P[0] - centre) / R
    e2 = np.cross(nrm / np.sqrt(nn), e1)
    ang = np.unwrap(np.arctan2((P - centre) @ e2, (P - centre) @ e1))
    span = float(abs(ang[-1] - ang[0]))
    if L <= 1e-9:
        span = 2 * math.pi
    return ("arc", tuple(centre), float(R), span)


def _conic_fit(wire, n_per_edge: int = 40) -> str:
    """Fit a conic to points of a closed contour: 'circle', 'ellipse' or ''."""
    import numpy as np
    pts = []
    for e in occ.edges(wire):
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        c = BRepAdaptor_Curve(e)
        a, b = c.FirstParameter(), c.LastParameter()
        for k in range(n_per_edge):
            q = c.Value(a + (b - a) * k / (n_per_edge - 1))
            pts.append((q.X(), q.Y(), q.Z()))
    P = np.array(pts)
    if len(P) < 8:
        return ""
    c0 = P.mean(axis=0)
    Q = P - c0
    # plane basis from SVD
    _, sv, vt = np.linalg.svd(Q, full_matrices=False)
    if sv[2] > 1e-6 * max(sv[0], 1e-12):
        return ""                       # not planar
    x, y = Q @ vt[0], Q @ vt[1]
    scale = max(np.abs(x).max(), np.abs(y).max(), 1e-12)
    x, y = x / scale, y / scale
    M = np.column_stack([x * x, x * y, y * y, x, y])
    coef, *_ = np.linalg.lstsq(M, np.ones_like(x), rcond=None)
    res = np.abs(M @ coef - 1.0).max()
    A, B, C = coef[0], coef[1], coef[2]
    if res > 1e-3 or B * B - 4 * A * C >= 0:
        return ""
    if abs(A - C) < 1e-3 * max(abs(A), abs(C)) and abs(B) < 1e-3 * max(abs(A), abs(C)):
        return "circle"
    return "ellipse"


def _prismatic_openings(fl, infos, adj, assigned, part_uid, tol) -> list[Hole]:
    """Through or blind openings with a constant profile along the wall thickness."""
    from OCP.BRepTools import BRepTools
    out: list[Hole] = []
    for i, f in enumerate(fl):
        if infos[i]["type"] != "plane" or i in assigned:
            continue
        n = occ.vunit(infos[i]["normal"])
        try:
            outer = occ.static(BRepTools, "OuterWire")(f)
        except Exception:
            continue
        for w in occ.explore(f, occ.TopAbs_WIRE):
            if w.IsSame(outer):
                continue
            kind, pdata = classify_profile(w)
            if kind == "circle":
                continue        # left to the revolved-hole recogniser (keeps csk / cbore)
            wedges = occ.edges(w)
            walls = set()
            for j in adj[i]:
                if j in assigned:
                    continue
                fe = occ.edges(fl[j])
                if any(any(e.IsSame(e2) for e2 in fe) for e in wedges):
                    walls.add(j)
            if not walls:
                continue
            # grow along walls swept in the same direction (the full ring of the opening)
            ring = set(walls)
            frontier = list(walls)
            ok = True
            while frontier:
                j = frontier.pop()
                if not _ruled_along(fl[j], infos[j], n):
                    ok = False
                    break
                for k in adj[j]:
                    if k == i or k in ring or k in assigned:
                        continue
                    if _ruled_along(fl[k], infos[k], n) and any(
                            occ.parallel(occ.vsub(*_edge_ends(e)), n, 1.0) for e in _shared_edges(fl[j], fl[k])):
                        ring.add(k)
                        frontier.append(k)
            if not ok:
                continue
            # the opening must be concave (walls facing its centre), not a boss
            wc = _centroid_of(w)
            vote = 0
            for j in ring:
                p, nn = occ.face_sample_point(fl[j])
                if nn is not None:
                    radial = occ.vsub(wc, p)
                    radial = occ.vsub(radial, occ.vmul(n, occ.vdot(radial, n)))
                    vote += 1 if occ.vdot(nn, radial) > 0 else -1
            if vote <= 0:
                continue
            # other end: through (inner loop of a parallel plane) or blind (a bottom face)
            pts = []
            for j in ring:
                pts += _edge_samples(fl[j], 4)
            ts = [occ.project_on_axis(p, wc, n) for p in pts]
            t0, t1 = min(ts), max(ts)
            depth = t1 - t0
            ends = {k for j in ring for k in adj[j]} - ring - {i}
            bottom = [k for k in ends if infos[k]["type"] == "plane"
                      and occ.parallel(infos[k]["normal"], n, 1.0)
                      and abs(occ.project_on_axis(_centroid_of(fl[k]), wc, n) - t0) < max(tol, 1e-3 * depth)
                      and _inside_contour(fl[k], w, n)]
            faces = set(ring)
            through = not bottom
            if bottom:
                faces |= set(bottom)
            ar = _wire_area(w)
            bb = occ.bbox(w, optimal=True)
            size = max(occ.bbox_dims(bb)) if bb else 0.0
            deq = 2 * math.sqrt(ar / math.pi) if ar > 0 else 0.0
            assigned |= faces
            tags = {"prismatic", kind, "through" if through else "blind"}
            out.append(Hole(id=f"{part_uid}:p{len(out) + 1}", part_uid=part_uid,
                            face_ids=sorted(faces), tags=tags, diameter=deq, max_diameter=size,
                            depth=depth, axis_point=wc, axis_dir=n, axial_range=(t0, t1),
                            openings=2 if through else 1, profile=w, profile_kind=kind,
                            area=ar, size=size, host_face=i))
    return out


def _edge_ends(e):
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    c = BRepAdaptor_Curve(e)
    a, b = c.Value(c.FirstParameter()), c.Value(c.LastParameter())
    return (b.X(), b.Y(), b.Z()), (a.X(), a.Y(), a.Z())


def _shared_edges(f1, f2) -> list:
    e2 = occ.edges(f2)
    return [e for e in occ.edges(f1) if any(e.IsSame(x) for x in e2)]


def _inside_contour(face, wire, n) -> bool:
    """True if the face lies within the contour (projected along n)."""
    bf, bw = occ.bbox(face), occ.bbox(wire)
    if bf is None or bw is None:
        return False
    tol = 1e-3 * max(occ.bbox_dims(bw)) + 1e-6
    for a in range(3):
        if abs(n[a]) > 0.9:
            continue
        if bf[a] < bw[a] - tol or bf[a + 3] > bw[a + 3] + tol:
            return False
    return True


def _classify(hid, part_uid, group, fl, infos, adj, loc, d) -> Hole:
    gset = set(group)
    tags: set = set()
    radii_cyl = [infos[i]["radius"] for i in group if infos[i]["type"] == "cylinder"]
    cones = [i for i in group if infos[i]["type"] == "cone"]
    splines = [i for i in group if infos[i]["type"] in ("bspline", "bezier", "revolution")]
    planes = [i for i in group if infos[i]["type"] == "plane"]
    ts, rs = [], []
    for i in group:
        r0, r1, t0, t1 = _radial_extent(fl[i], loc, d)
        ts += [t0, t1]
        rs += [r0, r1]
    tmin, tmax = min(ts), max(ts)
    # boundary analysis: faces of the group adjacent to faces outside the group
    boundary_faces = [i for i in group if adj[i] - gset]
    # openings: boundary edges grouped by their axial position (entry / exit)
    open_levels = []
    for i in boundary_faces:
        for j in adj[i] - gset:
            _, _, a0, a1 = _radial_extent(fl[i], loc, d)
            # the opening is at the axial end where the outer face is
            r0, r1, b0, b1 = _radial_extent(fl[j], loc, d)
            lvl = b0 if abs(b0 - tmin) < abs(b0 - tmax) else b1
            lvl = tmin if abs(lvl - tmin) < abs(lvl - tmax) else tmax
            if not any(abs(lvl - x) < 1e-6 for x in open_levels):
                open_levels.append(lvl)
    # blind if there is a bottom (plane perpendicular / drill-tip cone) closing one end
    has_bottom = False
    for i in planes:
        r0, r1, t0, t1 = _radial_extent(fl[i], loc, d)
        if r0 < 1e-6 or (r0 < min(radii_cyl or [r1]) * 0.05):
            has_bottom = True
    for i in cones:
        fi = infos[i]
        r0, r1, t0, t1 = _radial_extent(fl[i], loc, d)
        if r0 < 1e-6 and not (adj[i] - gset):
            has_bottom = True
    tags.add("blind" if has_bottom or len(open_levels) < 2 else "through")
    if radii_cyl:
        tags.add("cylindrical")
    if cones and not radii_cyl:
        tags.add("conical")
    if splines:
        tags.add("threaded")
    for i in cones:
        fi = infos[i]
        if adj[i] - gset and math.degrees(fi.get("semi_angle", 0)) > 15:
            tags.add("countersunk")
    distinct = sorted({round(r, 4) for r in radii_cyl})
    if len(distinct) >= 2 and planes:
        tags.add("counterbored")
    dmin = 2 * min(radii_cyl) if radii_cyl else 2 * max(min(rs), 0.0)
    if dmin <= 0 and cones:
        dmin = 2 * min(r for r in rs if r > 1e-6) if any(r > 1e-6 for r in rs) else 0.0
    dmax = 2 * max(rs)
    # axis point at the middle of the hole
    mid = occ.vadd(loc, occ.vmul(d, 0.5 * (tmin + tmax)))
    return Hole(id=hid, part_uid=part_uid, face_ids=list(group), tags=tags, diameter=dmin,
                max_diameter=dmax, depth=tmax - tmin, axis_point=mid, axis_dir=d,
                axial_range=(tmin - 0.5 * (tmin + tmax), tmax - 0.5 * (tmin + tmax)),
                openings=len(open_levels))


def _irregular_openings(shape, fl, infos, adj, assigned, part_uid, start) -> list[Hole]:
    """Non-cylindrical openings: walls bounded by an inner loop of a planar face."""
    from OCP.BRepTools import BRepTools
    out = []
    used = set(assigned)
    fmap = {}
    for i, f in enumerate(fl):
        fmap.setdefault(occ.surface_type(f), []).append(i)
    for i in fmap.get("plane", []):
        f = fl[i]
        outer = occ.static(BRepTools, "OuterWire")(f)
        for w in occ.explore(f, occ.TopAbs_WIRE):
            if w.IsSame(outer):
                continue
            wedges = occ.edges(w)
            walls = set()
            for j in adj[i]:
                if j in used:
                    continue
                if any(any(e.IsSame(e2) for e2 in occ.edges(fl[j])) for e in wedges):
                    walls.add(j)
            if not walls:
                continue
            # an opening has walls facing its centre; a boss has walls facing outwards
            wc = _centroid_of(w)
            concave = 0
            for j in walls:
                p, nn = occ.face_sample_point(fl[j])
                if nn is not None:
                    concave += 1 if occ.vdot(nn, occ.vsub(wc, p)) > 0 else -1
            if concave <= 0:
                continue
            # pockets: include faces adjacent to the walls lying within their bbox
            bbw = occ.bbox(occ.make_compound(fl[j] for j in walls))
            grow = set(walls)
            for j in list(walls):
                for k in adj[j]:
                    if k == i or k in grow or k in used:
                        continue
                    bk = occ.bbox(fl[k])
                    if bk and bbw and all(bk[a] >= bbw[a] - 1e-6 for a in range(3)) and \
                            all(bk[a] <= bbw[a] + 1e-6 for a in range(3, 6)):
                        grow.add(k)
            used |= grow
            n = occ.face_info(f)["normal"]
            ar = _wire_area(w)
            deq = 2 * math.sqrt(ar / math.pi) if ar > 0 else 0.0
            pts = []
            for j in grow:
                pts += _edge_samples(fl[j], 3)
            c = tuple(sum(p[k] for p in pts) / len(pts) for k in range(3)) if pts else (0, 0, 0)
            ts = [occ.project_on_axis(p, c, n) for p in pts] or [0.0]
            # through if any wall also bounds an inner loop of another planar face
            through = any(k != i and k not in grow and infos[k]["type"] == "plane" and
                          occ.parallel(infos[k]["normal"], n, 1.0)
                          for j in grow for k in adj[j])
            h = Hole(id=f"{part_uid}:o{start + len(out) + 1}", part_uid=part_uid,
                     face_ids=sorted(grow), tags={"irregular", "through" if through else "blind"},
                     diameter=deq, max_diameter=deq, depth=max(ts) - min(ts), axis_point=c,
                     axis_dir=occ.vunit(n), axial_range=(min(ts), max(ts)),
                     openings=2 if through else 1, profile=w)
            out.append(h)
    return out


def _centroid_of(shape):
    pts = _edge_samples(shape, 8)
    return tuple(sum(p[k] for p in pts) / len(pts) for k in range(3))


def _wire_area(w) -> float:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    try:
        f = BRepBuilderAPI_MakeFace(w, True).Face()
        return abs(occ.area(f))
    except Exception:
        return 0.0


def mark_vents(holes: list[Hole], min_count: int = 6, max_depth: float = 5.0,
               rel_tol: float = 0.03) -> None:
    """Flag arrays of equal small through holes in thin walls as ventilation."""
    through = [h for h in holes if "through" in h.tags and h.depth <= max_depth]
    groups: list[list[Hole]] = []
    for h in through:
        for g in groups:
            r = g[0]
            if abs(h.diameter - r.diameter) <= rel_tol * max(r.diameter, 1e-9) and \
                    occ.parallel(h.axis_dir, r.axis_dir, 2):
                g.append(h)
                break
        else:
            groups.append([h])
    for g in groups:
        if len(g) >= min_count:
            for h in g:
                h.vent = True


def detect_part_holes(node: Node, **kw) -> list[Hole]:
    holes = detect_holes(node.shape, node.uid, **{k: v for k, v in kw.items()
                                                    if k in ("tol", "max_diameter", "include_irregular")})
    wt = node.world_trsf()
    for h in holes:
        h.world_point = occ.transform_point(wt, h.axis_point)
        h.world_dir = occ.vunit(occ.transform_dir(wt, h.axis_dir))
    mark_vents(holes, kw.get("vent_min_count", 6), kw.get("vent_max_depth", 5.0))
    return holes


# ============================================================== association

def associate(model: Model, fasteners: Iterable[dict], max_distance: float = 1.0,
              angle_tol: float = 5.0, exclude_uids: Iterable[str] = (), progress=None) -> list[Hole]:
    """Find the holes occupied by the given fasteners.

    ``fasteners`` is a list of dicts as returned by
    :func:`fasteners.fastener_world_axis` plus the key ``uid``.
    """
    fas = [f for f in fasteners if f and f.get("bbox")]
    excl = set(exclude_uids) | {f["uid"] for f in fas}
    parts = [p for p in model.parts() if p.uid not in excl]
    out: list[Hole] = []
    cache: dict[str, list[Hole]] = {}
    for k, p in enumerate(parts):
        if progress:
            progress(k / max(1, len(parts)), p.name)
        pb = occ.bbox(p.world_shape())
        if pb is None:
            continue
        near = []
        for f in fas:
            fb = f["bbox"]
            m = max_distance
            if all(fb[a] - m <= pb[a + 3] and fb[a + 3] + m >= pb[a] for a in range(3)):
                near.append(f)
        if not near:
            continue
        if p.uid not in cache:
            cache[p.uid] = detect_part_holes(p)
        for h in cache[p.uid]:
            if "irregular" in h.tags or h.profile_kind:
                continue
            for f in near:
                if not occ.parallel(h.world_dir, f["dir"], angle_tol):
                    continue
                if occ.point_line_distance(h.world_point, f["point"], f["dir"]) > max_distance:
                    continue
                # axial overlap between hole and fastener bbox along the axis
                fb = f["bbox"]
                corners = [(x, y, z) for x in (fb[0], fb[3]) for y in (fb[1], fb[4])
                           for z in (fb[2], fb[5])]
                ft = [occ.project_on_axis(c, h.world_point, h.world_dir) for c in corners]
                h0, h1 = h.axial_range
                if max(ft) < h0 - max_distance or min(ft) > h1 + max_distance:
                    continue
                if f.get("diameter") and h.diameter > 1.6 * f["diameter"] + max_distance:
                    continue
                h.associated_with = f["uid"]
                out.append(h)
                break
    return out


# ================================================================== healing

@dataclass
class HealResult:
    hole_id: str
    ok: bool
    method: str = ""
    message: str = ""


def _defeature(shape, faces: list, parallel: bool = True):
    df = BRepAlgoAPI_Defeaturing()
    df.SetShape(shape)
    df.AddFacesToRemove(occ.shape_list(faces))
    df.SetRunParallel(parallel)
    df.SetToFillHistory(False)
    df.Build()
    if occ.algo_failed(df):
        return None
    return df.Shape()


def _plug(h: Hole, extra_radius: float = 0.0):
    """Plug covering the hole envelope (local frame): a cylinder for revolved
    holes, the extruded opening profile for irregular openings."""
    if h.profile is not None:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
        from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
        from OCP.gp import gp_Vec
        try:
            f = BRepBuilderAPI_MakeFace(h.profile, True).Face()
            depth = max(h.depth, 1e-3)
            n = occ.vmul(occ.vunit(h.axis_dir), -depth)
            return BRepPrimAPI_MakePrism(f, gp_Vec(*n)).Shape()
        except Exception:
            return None
    r = 0.5 * h.max_diameter + extra_radius
    t0, t1 = h.axial_range
    base = occ.vadd(h.axis_point, occ.vmul(h.axis_dir, t0))
    height = t1 - t0
    if r <= 0 or height <= 0:
        return None
    ax = gp_Ax2(gp_Pnt(*base), gp_Dir(*h.axis_dir))
    return BRepPrimAPI_MakeCylinder(ax, r, height).Shape()


def _fill(shape, holes: list, fuzzy: float = 1e-5):
    from .repair import unify
    plugs = [p for p in (_plug(h) for h in holes) if p is not None]
    if not plugs:
        return None
    fu = BRepAlgoAPI_Fuse()
    fu.SetArguments(occ.shape_list([shape]))
    fu.SetTools(occ.shape_list(plugs))
    fu.SetFuzzyValue(fuzzy)
    fu.SetRunParallel(True)
    fu.Build()
    if occ.algo_failed(fu):
        return None
    res = fu.Shape()
    try:
        res = unify(res)
    except Exception:
        pass
    return res


def _accept(new, old, holes: list[Hole]) -> tuple[bool, str]:
    from .validation import is_acceptable
    ok, why = is_acceptable(new, old)
    if not ok:
        return False, why
    if len(occ.solids(new)) != len(occ.solids(old)):
        return False, "solid count changed"
    v0, v1 = occ.volume_precise(old), occ.volume_precise(new)
    if v1 < v0 - 1e-6 * max(v0, 1.0):
        return False, "volume decreased"
    expected = sum((h.area if h.area > 0 else math.pi * (0.5 * h.max_diameter) ** 2) * max(h.depth, 1e-6)
                   for h in holes)
    if v1 - v0 > 1.5 * expected + 1e-6 * max(v0, 1.0):
        return False, "unexpected volume growth"
    if all(h.profile_kind for h in holes) and abs((v1 - v0) - expected) > 0.01 * expected + 1e-6:
        return False, "filled volume differs from opening volume"
    b0, b1 = occ.bbox(old, optimal=True), occ.bbox(new, optimal=True)
    if b0 and b1:
        tol = 1e-5 * max(occ.bbox_dims(b0)) + 1e-6
        if any(b1[k] < b0[k] - tol for k in range(3)) or any(b1[k] > b0[k] + tol for k in range(3, 6)):
            return False, "part envelope / wall thickness changed"
    return True, ""


def heal_shape(shape, holes: list[Hole], method: str = "auto", post_fix: bool = True,
               ) -> tuple[object, list[HealResult]]:
    """Close the given holes of one part. Returns (new shape, per-hole results).

    ``method``: ``auto`` (defeaturing, then filling as fallback, all holes at
    once, then one by one), ``defeature`` or ``fill``.
    """
    from .repair import fix_shape
    if not holes:
        return shape, []
    results: dict[str, HealResult] = {}

    def try_methods(cur, hs):
        fl = occ.faces(cur)
        methods = ["defeature", "fill"] if method == "auto" else [method]
        why = "rebuild not possible"
        for m in methods:
            try:
                if m == "defeature":
                    fs = [fl[i] for h in hs for i in h.face_ids if i < len(fl)]
                    new = _defeature(cur, fs)
                else:
                    new = _fill(cur, hs)
                if new is None:
                    why = f"{m}: kernel error"
                    continue
                if post_fix:
                    new = fix_shape(new)
                ok, why = _accept(new, cur, hs)
                if ok:
                    return new, m, ""
                why = f"{m}: {why}"
            except Exception as exc:  # pragma: no cover - kernel failure
                why = f"{m}: {exc}"
        return None, "", why

    # 1) all holes at once
    new, m, why = try_methods(shape, holes)
    if new is not None:
        return new, [HealResult(h.id, True, m) for h in holes]
    if len(holes) == 1:
        return shape, [HealResult(holes[0].id, False, "", why)]
    # 2) one by one on the evolving shape (holes are re-identified each time)
    cur = shape
    for h in holes:
        target = h if cur is shape else _rematch(cur, h)
        if target is None:
            results[h.id] = HealResult(h.id, False, "", "hole not found after previous edits")
            continue
        new, m, why = try_methods(cur, [target])
        if new is not None:
            cur = new
            results[h.id] = HealResult(h.id, True, m)
        else:
            results[h.id] = HealResult(h.id, False, "", why)
    return cur, [results[h.id] for h in holes]


def _rematch(shape, h: Hole, tol: float = 1e-3) -> Optional[Hole]:
    for c in detect_holes(shape, h.part_uid, include_irregular="irregular" in h.tags):
        if ("irregular" in c.tags) != ("irregular" in h.tags):
            continue
        if not occ.parallel(c.axis_dir, h.axis_dir, 1.0):
            continue
        if occ.point_line_distance(c.axis_point, h.axis_point, h.axis_dir) > tol * 10:
            continue
        if abs(occ.project_on_axis(c.axis_point, h.axis_point, h.axis_dir)) > max(h.depth, tol):
            continue
        if abs(c.diameter - h.diameter) > max(tol * 10, 0.02 * h.diameter):
            continue
        c.id = h.id
        return c
    return None
