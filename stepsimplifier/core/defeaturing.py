"""Geometric defeaturing: fillets, chamfers, small features, engravings, text,
threads, ribs, small faces / edges, face unification, duplicates, repair.

Every *remove* operation follows the same pattern:

1. ``find_*`` returns :class:`Feature` objects (face indices in the part local
   shape) so that the GUI can preview and let the user untick candidates;
2. :func:`remove_features` deletes the faces with OCCT
   ``BRepAlgoAPI_Defeaturing`` (adjacent faces are extended / intersected to
   close the solid), all at once and, on failure, feature by feature;
3. each result is validated; features that cannot be removed are reported and
   the geometry is left untouched.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Optional

from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing
from OCP.BRepTools import BRepTools
from OCP.TopAbs import TopAbs_WIRE

from . import occ
from .model import Model, Node
from .repair import fix_shape, fix_small_edges, close_small_gaps

FEATURE_KINDS = ["fillet", "chamfer", "groove", "engraving", "text", "thread", "boss",
                 "cavity", "rib", "small_face", "cosmetic"]


@dataclass
class Feature:
    id: str
    part_uid: str
    kind: str
    face_ids: list[int]
    size: float = 0.0          # characteristic size (radius, width, footprint ...)
    area: float = 0.0
    depth: float = 0.0
    center: tuple = (0.0, 0.0, 0.0)
    selected: bool = True
    note: str = ""

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class DefeatureSettings:
    fillet_max_radius: float = 3.0
    chamfer_max_width: float = 2.0
    small_face_max_area: float = 1.0          # mm^2
    feature_max_size: float = 10.0            # footprint of bosses / cavities / grooves
    feature_max_height: float = 5.0
    engraving_max_depth: float = 1.0
    text_min_count: int = 3
    groove_min_aspect: float = 4.0
    small_edge_max_length: float = 0.05
    tangent_angle_deg: float = 5.0
    max_volume_change: float = 0.05           # relative, for acceptance
    gap_tolerance: float = 0.01


# ============================================================ detection

def _angle_between_faces_at(edge, f1, f2) -> Optional[float]:
    return occ.dihedral_angle(edge, f1, f2)


def find_fillets(node: Node, s: DefeatureSettings) -> list[Feature]:
    shape = node.shape
    fl, adj, shared = occ.face_adjacency(shape)
    out = []
    for i, f in enumerate(fl):
        try:
            fi = occ.face_info(f)
        except Exception:
            continue
        t = fi["type"]
        if t not in ("cylinder", "torus", "sphere", "bspline"):
            continue
        r = fi.get("radius")
        if t == "bspline":
            r = _approx_blend_radius(f)
            if r is None:
                continue
        if r is None or r > s.fillet_max_radius + 1e-9:
            continue
        if t == "cylinder":
            u0, u1 = fi["u"]
            if (u1 - u0) >= math.pi * 1.01:     # holes / shafts are not fillets
                continue
        tangent = 0
        for j in adj[i]:
            key = (min(i, j), max(i, j))
            for e in shared.get(key, []):
                a = _angle_between_faces_at(e, f, fl[j])
                if a is not None and a <= s.tangent_angle_deg:
                    tangent += 1
                    break
        if tangent >= (1 if t in ("sphere", "torus") else 2) or (tangent >= 1 and t == "cylinder"
                                                                  and len(adj[i]) <= 3):
            c, _ = occ.face_sample_point(f)
            out.append(Feature(f"{node.uid}:f{len(out) + 1}", node.uid, "fillet", [i], size=r,
                               area=occ.area(f), center=c, note=t))
    return out


def _approx_blend_radius(face) -> Optional[float]:
    """Rough radius estimate of a B-spline blend from its curvature."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepLProp import BRepLProp_SLProps
    try:
        ad = BRepAdaptor_Surface(face, True)
        u = 0.5 * (ad.FirstUParameter() + ad.LastUParameter())
        v = 0.5 * (ad.FirstVParameter() + ad.LastVParameter())
        pr = BRepLProp_SLProps(ad, u, v, 2, 1e-6)
        if not pr.IsCurvatureDefined():
            return None
        k = max(abs(pr.MaxCurvature()), abs(pr.MinCurvature()))
        kmin = min(abs(pr.MaxCurvature()), abs(pr.MinCurvature()))
        if k < 1e-9 or kmin > 0.2 * k:      # not a single-curvature blend
            return None
        return 1.0 / k
    except Exception:
        return None


def find_chamfers(node: Node, s: DefeatureSettings) -> list[Feature]:
    shape = node.shape
    fl, adj, shared = occ.face_adjacency(shape)
    out = []
    for i, f in enumerate(fl):
        if occ.surface_type(f) != "plane":
            continue
        es = occ.edges(f)
        if len(es) < 3:
            continue
        lengths = [occ.length(e) for e in es]
        lmax = max(lengths)
        a = occ.area(f)
        width = a / lmax if lmax > 0 else 0
        if width > s.chamfer_max_width + 1e-9 or lmax < 2 * width:
            continue
        ok_neighbors = 0
        bad = False
        for j in adj[i]:
            key = (min(i, j), max(i, j))
            for e in shared.get(key, []):
                if occ.length(e) < 0.5 * lmax:
                    continue
                ang = _angle_between_faces_at(e, f, fl[j])
                if ang is None:
                    continue
                if ang <= s.tangent_angle_deg:
                    bad = True          # tangent: it's part of a smooth surface
                elif 15.0 <= ang <= 75.0:
                    ok_neighbors += 1
        if not bad and ok_neighbors >= 2:
            c, _ = occ.face_sample_point(f)
            out.append(Feature(f"{node.uid}:c{len(out) + 1}", node.uid, "chamfer", [i],
                               size=width, area=a, center=c))
    return out


def find_small_faces(node: Node, s: DefeatureSettings) -> list[Feature]:
    out = []
    for i, f in enumerate(occ.faces(node.shape)):
        a = occ.area(f)
        if a < s.small_face_max_area:
            c, _ = occ.face_sample_point(f)
            out.append(Feature(f"{node.uid}:s{len(out) + 1}", node.uid, "small_face", [i],
                               size=math.sqrt(a), area=a, center=c))
    return out


def find_loop_features(node: Node, s: DefeatureSettings) -> list[Feature]:
    """Bosses, cavities, engravings, grooves and text bounded by an inner loop."""
    shape = node.shape
    fl, adj, shared = occ.face_adjacency(shape)
    out: list[Feature] = []
    used: set[int] = set()
    per_host: dict[int, list[Feature]] = {}
    for i, f in enumerate(fl):
        try:
            outer = occ.static(BRepTools, "OuterWire")(f)
        except Exception:
            continue
        wires = occ.explore(f, TopAbs_WIRE)
        if len(wires) < 2:
            continue
        for w in wires:
            if w.IsSame(outer):
                continue
            wedges = occ.edges(w)
            walls = set()
            for j in adj[i]:
                if j in used:
                    continue
                fe = occ.edges(fl[j])
                if any(any(e.IsSame(e2) for e2 in fe) for e in wedges):
                    walls.add(j)
            if not walls:
                continue
            wb = occ.bbox(w)
            fp = occ.bbox_dims(wb)
            foot = sorted(fp, reverse=True)
            if foot[0] > s.feature_max_size + 1e-9:
                continue
            lim = max(s.feature_max_height, s.engraving_max_depth) + 1e-6
            box = (wb[0] - lim, wb[1] - lim, wb[2] - lim, wb[3] + lim, wb[4] + lim, wb[5] + lim)
            region = set(walls)
            frontier = list(walls)
            escaped = False
            while frontier:
                j = frontier.pop()
                for k in adj[j]:
                    if k == i or k in region:
                        continue
                    bk = occ.bbox(fl[k])
                    if bk is None or not all(bk[a] >= box[a] for a in range(3)) or \
                            not all(bk[a] <= box[a + 3] for a in range(3)):
                        escaped = True
                        continue
                    region.add(k)
                    frontier.append(k)
            if escaped:
                continue   # the loop belongs to something bigger (e.g. a through slot)
            # convex (boss) or concave (cavity)?
            centre = tuple((wb[a] + wb[a + 3]) / 2 for a in range(3))
            vote = 0
            for j in walls:
                p, n = occ.face_sample_point(fl[j])
                if n is not None:
                    vote += 1 if occ.vdot(n, occ.vsub(centre, p)) > 0 else -1
            p_h, n_h = occ.face_sample_point(f)
            rb = occ.bbox(occ.make_compound(fl[k] for k in region))
            if n_h is not None:
                corners = [(x, y, z) for x in (rb[0], rb[3]) for y in (rb[1], rb[4])
                           for z in (rb[2], rb[5])]
                hts = [occ.project_on_axis(c, centre, n_h) for c in corners]
                height = max(abs(min(hts)), abs(max(hts)))
            else:
                height = max(occ.bbox_dims(rb))
            if height > s.feature_max_height + 1e-9:
                continue
            concave = vote > 0
            if concave:
                if height <= s.engraving_max_depth + 1e-9:
                    kind = "engraving"
                elif foot[1] > 0 and foot[0] / max(foot[1], 1e-9) >= s.groove_min_aspect:
                    kind = "groove"
                else:
                    kind = "cavity"
            else:
                kind = "boss"
            ft = Feature(f"{node.uid}:l{len(out) + 1}", node.uid, kind, sorted(region),
                         size=foot[0], depth=height, center=centre,
                         area=sum(occ.area(fl[k]) for k in region))
            used |= region
            out.append(ft)
            per_host.setdefault(i, []).append(ft)
    # text / logos: many small engravings or embossings on the same host face
    for host, feats in per_host.items():
        small = [f for f in feats if f.kind in ("engraving", "boss") and
                 f.depth <= s.engraving_max_depth + 1e-9]
        if len(small) >= s.text_min_count:
            for f in small:
                f.kind = "text"
                f.note = f"{len(small)} glyphs on face {host}"
    return out


def find_threads(node: Node, s: DefeatureSettings) -> list[Feature]:
    """Modelled (helical / spline) thread faces lying around a cylindrical axis."""
    shape = node.shape
    fl, adj, shared = occ.face_adjacency(shape)
    cyl_axes = []
    for f in fl:
        if occ.surface_type(f) == "cylinder":
            fi = occ.face_info(f)
            cyl_axes.append((fi["axis_loc"], fi["axis_dir"], fi["radius"]))
    if not cyl_axes:
        return []
    from .holes import _edge_samples
    out = []
    group: list[int] = []
    for i, f in enumerate(fl):
        t = occ.surface_type(f)
        if t not in ("bspline", "revolution", "other", "offset", "bezier"):
            continue
        pts = _edge_samples(f, 6)
        for loc, d, r in cyl_axes:
            rs = [occ.point_line_distance(p, loc, d) for p in pts]
            if rs and 0.6 * r <= min(rs) and max(rs) <= 1.4 * r:
                group.append(i)
                break
    if group:
        out.append(Feature(f"{node.uid}:t1", node.uid, "thread", group,
                           size=0.0, area=sum(occ.area(fl[i]) for i in group),
                           center=occ.centroid(occ.make_compound(fl[i] for i in group))))
    return out


def features_from_faces(node: Node, face_ids: Iterable[int], kind: str = "rib") -> list[Feature]:
    ids = sorted(set(face_ids))
    fl = occ.faces(node.shape)
    if not ids:
        return []
    comp = occ.make_compound(fl[i] for i in ids if i < len(fl))
    return [Feature(f"{node.uid}:{kind}", node.uid, kind, ids,
                    area=occ.area(comp), center=occ.centroid(comp))]


def find_features(node: Node, kinds: set[str], s: DefeatureSettings) -> list[Feature]:
    out: list[Feature] = []
    if "fillet" in kinds or "cosmetic" in kinds:
        out += find_fillets(node, s)
    if "chamfer" in kinds or "cosmetic" in kinds:
        out += find_chamfers(node, s)
    loop_kinds = {"groove", "engraving", "text", "boss", "cavity", "cosmetic"}
    if kinds & loop_kinds:
        lf = find_loop_features(node, s)
        want = set(kinds)
        if "cosmetic" in kinds:
            want |= {"engraving", "text"}
        out += [f for f in lf if f.kind in want]
    if "thread" in kinds:
        out += find_threads(node, s)
    if "small_face" in kinds or "cosmetic" in kinds:
        taken = {i for f in out for i in f.face_ids}
        out += [f for f in find_small_faces(node, s) if f.face_ids[0] not in taken]
    # de-duplicate face usage (a face can only be removed once)
    seen: set[int] = set()
    uniq = []
    for f in out:
        ids = [i for i in f.face_ids if i not in seen]
        if not ids:
            continue
        f.face_ids = ids
        seen |= set(ids)
        uniq.append(f)
    return uniq


# ============================================================== removal

@dataclass
class RemovalResult:
    feature_id: str
    ok: bool
    message: str = ""


def _defeature(shape, faces):
    df = BRepAlgoAPI_Defeaturing()
    df.SetShape(shape)
    df.AddFacesToRemove(occ.shape_list(faces))
    df.SetRunParallel(True)
    df.SetToFillHistory(False)
    df.Build()
    if occ.algo_failed(df):
        return None
    return df.Shape()


def _acceptable(new, old, max_rel: float) -> tuple[bool, str]:
    from .validation import is_acceptable
    ok, why = is_acceptable(new, old)
    if not ok:
        return False, why
    if len(occ.solids(new)) != len(occ.solids(old)):
        return False, "solid count changed"
    v0, v1 = abs(occ.volume(old)), abs(occ.volume(new))
    if v0 > 0 and abs(v1 - v0) / v0 > max_rel:
        return False, f"volume change {100 * (v1 - v0) / v0:.1f}% exceeds limit"
    return True, ""


def remove_features(shape, features: list[Feature], max_rel_volume: float = 0.05):
    """Remove features from one part. Returns (new shape, results)."""
    if not features:
        return shape, []
    fl = occ.faces(shape)

    def faces_of(fs):
        return [fl[i] for f in fs for i in f.face_ids if i < len(fl)]

    try:
        new = _defeature(shape, faces_of(features))
    except Exception:
        new = None
    if new is not None:
        new = fix_shape(new)
        ok, why = _acceptable(new, shape, max_rel_volume)
        if ok:
            return new, [RemovalResult(f.id, True) for f in features]
    # one by one against the original, then combine the successful ones
    good, results = [], {}
    for f in features:
        try:
            r = _defeature(shape, faces_of([f]))
        except Exception as exc:  # pragma: no cover
            r, why = None, str(exc)
        if r is None:
            results[f.id] = RemovalResult(f.id, False, "kernel could not rebuild the faces")
            continue
        ok, why = _acceptable(fix_shape(r), shape, max_rel_volume)
        if ok:
            good.append(f)
        else:
            results[f.id] = RemovalResult(f.id, False, why)
    if not good:
        return shape, [results[f.id] for f in features]
    new = _defeature(shape, faces_of(good)) if len(good) > 1 else None
    if new is not None:
        new = fix_shape(new)
        ok, _ = _acceptable(new, shape, max_rel_volume)
        if ok:
            for f in good:
                results[f.id] = RemovalResult(f.id, True)
            return new, [results[f.id] for f in features]
    # combination failed: apply the first good feature only, report the others
    first = good[0]
    new = fix_shape(_defeature(shape, faces_of([first])))
    results[first.id] = RemovalResult(first.id, True)
    for f in good[1:]:
        results[f.id] = RemovalResult(f.id, False, "conflicts with another feature, retry")
    return new, [results[f.id] for f in features]


# ======================================================== shape-level tools

def unify_faces(shape, planar: bool = True, cylindrical: bool = True, lin_tol: float = 1e-6,
                ang_tol_deg: float = 0.1):
    """Merge coplanar faces and/or compatible cylindrical faces."""
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    u = ShapeUpgrade_UnifySameDomain(shape, True, True, False)
    try:
        u.SetSafeInputMode(True)
    except Exception:
        pass
    u.SetLinearTolerance(lin_tol)
    u.SetAngularTolerance(math.radians(ang_tol_deg))
    if not (planar and cylindrical):
        fl, adj, shared = occ.face_adjacency(shape)
        types = [occ.surface_type(f) for f in fl]
        allowed = set()
        if planar:
            allowed.add("plane")
        if cylindrical:
            allowed.add("cylinder")
        for (a, b), es in shared.items():
            if types[a] == types[b] and types[a] not in allowed:
                for e in es:
                    u.KeepShape(e)
    u.Build()
    return u.Shape()


def remove_small_edges(shape, max_len: float):
    return fix_small_edges(shape, max_len)


def repair_surfaces(shape, precision: float = 1e-4):
    return fix_shape(shape, precision)


def close_gaps(shape, tolerance: float):
    return close_small_gaps(shape, tolerance)


def find_duplicates(model: Model, tol: float = 1e-3) -> list[list[Node]]:
    """Groups of parts with identical geometry at the same world position."""
    groups: dict[tuple, list[Node]] = {}
    for p in model.parts():
        sig = p.props().get("signature")
        bb = occ.bbox(p.world_shape())
        if bb is None:
            continue
        scale = max(occ.bbox_dims(bb)) or 1.0
        q = max(tol * scale, 1e-6)
        key = (sig,) + tuple(round(x / q) for x in bb)
        groups.setdefault(key, []).append(p)
    return [g for g in groups.values() if len(g) > 1]
