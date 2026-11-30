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
              "conical", "irregular"]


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
    profile: object = field(default=None, repr=False)   # inner wire of irregular openings

    @property
    def kind(self) -> str:
        order = ["irregular", "countersunk", "counterbored", "threaded", "through", "blind",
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
        # A hole must match at least one enabled type for each tag family.
        fam_through = {"through", "blind"} & h.tags
        if fam_through and not (fam_through & self.types):
            return False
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
        # A planar annulus is only part of a hole if the outer hole wall exists;
        # discard planar faces whose radius equals rmax but no coaxial wall touches it
        assigned |= group
        holes.append(_classify(f"{part_uid}:h{len(holes) + 1}", part_uid, sorted(group), fl,
                               infos, adj, loc, d))
    if include_irregular:
        holes += _irregular_openings(shape, fl, infos, adj, assigned, part_uid, len(holes))
    return holes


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
            if "irregular" in h.tags:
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
    v0, v1 = occ.volume(old), occ.volume(new)
    if v1 < v0 - 1e-6 * max(v0, 1.0):
        return False, "volume decreased"
    expected = sum(math.pi * (0.5 * h.max_diameter) ** 2 * max(h.depth, 1e-6) for h in holes)
    if v1 - v0 > 1.5 * expected + 1e-6 * max(v0, 1.0):
        return False, "unexpected volume growth"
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
