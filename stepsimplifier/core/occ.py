"""Thin compatibility layer and helpers around OCP (Open CASCADE Python bindings).

OCP 7.7 exposes static methods with a ``_s`` suffix and NCollection types as
``TopTools_ListOfShape`` etc.; OCP 8.x moved NCollection types to
``OCP.OCP.collections`` and some casts lost the suffix. Every other module of the
application goes through these helpers so that the code base works on both.
"""
from __future__ import annotations

import math
from typing import Iterable, Iterator

from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface, BRepAdaptor_Curve
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.Bnd import Bnd_Box, Bnd_OBB
from OCP.GProp import GProp_GProps
from OCP.GeomAbs import (GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Sphere,
                         GeomAbs_Torus, GeomAbs_BSplineSurface, GeomAbs_BezierSurface,
                         GeomAbs_SurfaceOfRevolution, GeomAbs_SurfaceOfExtrusion,
                         GeomAbs_OffsetSurface, GeomAbs_Line, GeomAbs_Circle)
from OCP.TopAbs import (TopAbs_SOLID, TopAbs_SHELL, TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX,
                        TopAbs_COMPOUND, TopAbs_COMPSOLID, TopAbs_WIRE, TopAbs_REVERSED,
                        TopAbs_ShapeEnum)
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopoDS import TopoDS, TopoDS_Compound, TopoDS_Shape
from OCP.gp import gp_Pnt, gp_Vec, gp_Dir, gp_Ax1, gp_Trsf

# --------------------------------------------------------------------------- casts

def _static(cls, name):
    return getattr(cls, name + "_s", None) or getattr(cls, name)


_cast = {
    TopAbs_SOLID: _static(TopoDS, "Solid"),
    TopAbs_SHELL: _static(TopoDS, "Shell"),
    TopAbs_FACE: _static(TopoDS, "Face"),
    TopAbs_EDGE: _static(TopoDS, "Edge"),
    TopAbs_VERTEX: _static(TopoDS, "Vertex"),
    TopAbs_WIRE: _static(TopoDS, "Wire"),
    TopAbs_COMPOUND: _static(TopoDS, "Compound"),
    TopAbs_COMPSOLID: _static(TopoDS, "CompSolid"),
}


def cast(shape: TopoDS_Shape):
    """Down-cast a generic TopoDS_Shape to its concrete type."""
    return _cast[shape.ShapeType()](shape)


def static(cls, name):
    """Return a static method of an OCP class regardless of ``_s`` suffix."""
    return _static(cls, name)


# --------------------------------------------------------------------- collections
try:  # OCP >= 7.8
    from OCP.OCP import collections as _col  # type: ignore

    def new_shape_list():
        return _col.List_TopoDS_Shape()

    def new_label_sequence():
        return _col.Sequence_TDF_Label()

    def new_indexed_map():
        return _col.IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher()

    def new_ancestor_map():
        return _col.IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher()
except Exception:  # pragma: no cover - OCP 7.7 fallback
    from OCP.TopTools import (TopTools_ListOfShape, TopTools_IndexedMapOfShape,
                              TopTools_IndexedDataMapOfShapeListOfShape)
    from OCP.TDF import TDF_LabelSequence

    def new_shape_list():
        return TopTools_ListOfShape()

    def new_label_sequence():
        return TDF_LabelSequence()

    def new_indexed_map():
        return TopTools_IndexedMapOfShape()

    def new_ancestor_map():
        return TopTools_IndexedDataMapOfShapeListOfShape()


def shape_list(shapes: Iterable[TopoDS_Shape]):
    lst = new_shape_list()
    for s in shapes:
        lst.Append(s)
    return lst


def iter_list(lst) -> Iterator[TopoDS_Shape]:
    """Iterate an NCollection list of shapes."""
    try:
        for s in lst:
            yield s
    except TypeError:  # pragma: no cover
        from OCP.TopTools import TopTools_ListIteratorOfListOfShape
        it = TopTools_ListIteratorOfListOfShape(lst)
        while it.More():
            yield it.Value()
            it.Next()


def iter_sequence(seq):
    for i in range(1, seq.Length() + 1):
        yield seq.Value(i)


# ----------------------------------------------------------------------- topology

def explore(shape: TopoDS_Shape, kind: TopAbs_ShapeEnum, unique: bool = True) -> list:
    """Return the (unique) sub-shapes of a given type, down-cast."""
    if shape is None or shape.IsNull():
        return []
    if unique:
        m = new_indexed_map()
        static(TopExp, "MapShapes")(shape, kind, m)
        return [_cast[kind](m.FindKey(i)) for i in range(1, m.Extent() + 1)]
    out = []
    exp = TopExp_Explorer(shape, kind)
    while exp.More():
        out.append(_cast[kind](exp.Current()))
        exp.Next()
    return out


def faces(shape):
    return explore(shape, TopAbs_FACE)


def edges(shape):
    return explore(shape, TopAbs_EDGE)


def solids(shape):
    return explore(shape, TopAbs_SOLID)


def shells(shape):
    return explore(shape, TopAbs_SHELL)


def vertices(shape):
    return explore(shape, TopAbs_VERTEX)


def edge_face_map(shape):
    """Return an IndexedDataMap edge -> list of faces."""
    m = new_ancestor_map()
    static(TopExp, "MapShapesAndAncestors")(shape, TopAbs_EDGE, TopAbs_FACE, m)
    return m


def face_adjacency(shape) -> tuple[list, dict[int, set[int]], dict[int, list]]:
    """Return (faces, adjacency by index, shared edges by face index pair key).

    Indices refer to the returned ``faces`` list.
    """
    fl = faces(shape)
    fmap = new_indexed_map()
    for f in fl:
        fmap.Add(f)
    em = edge_face_map(shape)
    adj: dict[int, set[int]] = {i: set() for i in range(len(fl))}
    shared: dict[tuple, list] = {}
    for i in range(1, em.Extent() + 1):
        e = em.FindKey(i)
        flist = [fmap.FindIndex(f) - 1 for f in iter_list(em.FindFromIndex(i))]
        flist = sorted({x for x in flist if x >= 0})
        for a in flist:
            for b in flist:
                if a != b:
                    adj[a].add(b)
        if len(flist) == 2:
            shared.setdefault((flist[0], flist[1]), []).append(cast(e))
    return fl, adj, shared


def index_of(shape_list_: list, shape: TopoDS_Shape) -> int:
    for i, s in enumerate(shape_list_):
        if s.IsSame(shape):
            return i
    return -1


def make_compound(shapes: Iterable[TopoDS_Shape]) -> TopoDS_Compound:
    comp = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(comp)
    for s in shapes:
        if s is not None and not s.IsNull():
            b.Add(comp, s)
    return comp


# --------------------------------------------------------------------- properties

def volume(shape) -> float:
    if shape is None or shape.IsNull():
        return 0.0
    p = GProp_GProps()
    static(BRepGProp, "VolumeProperties")(shape, p)
    return p.Mass()


def volume_precise(shape, eps: float = 1e-7) -> float:
    """Volume by adaptive integration (accurate also on B-spline faces)."""
    if shape is None or shape.IsNull():
        return 0.0
    p = GProp_GProps()
    try:
        static(BRepGProp, "VolumeProperties")(shape, p, eps, False)
    except TypeError:
        static(BRepGProp, "VolumeProperties")(shape, p)
    return p.Mass()


def area(shape) -> float:
    if shape is None or shape.IsNull():
        return 0.0
    p = GProp_GProps()
    static(BRepGProp, "SurfaceProperties")(shape, p)
    return p.Mass()


def length(shape) -> float:
    p = GProp_GProps()
    static(BRepGProp, "LinearProperties")(shape, p)
    return p.Mass()


def volume_props(shape) -> GProp_GProps:
    p = GProp_GProps()
    static(BRepGProp, "VolumeProperties")(shape, p)
    return p


def centroid(shape) -> tuple[float, float, float]:
    p = GProp_GProps()
    if solids(shape):
        static(BRepGProp, "VolumeProperties")(shape, p)
    else:
        static(BRepGProp, "SurfaceProperties")(shape, p)
    c = p.CentreOfMass()
    return (c.X(), c.Y(), c.Z())


def bbox(shape, optimal: bool = False) -> tuple[float, float, float, float, float, float] | None:
    if shape is None or shape.IsNull():
        return None
    b = Bnd_Box()
    # Never use the display triangulation: results must not depend on whether
    # the part has been shown in the 3D view.
    if optimal:
        static(BRepBndLib, "AddOptimal")(shape, b, False, False)
    else:
        static(BRepBndLib, "Add")(shape, b, False)
    if b.IsVoid():
        return None
    lo, hi = b.CornerMin(), b.CornerMax()  # Get() is not bound in OCP 8
    return (lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z())


def bbox_dims(bb) -> tuple[float, float, float]:
    if bb is None:
        return (0.0, 0.0, 0.0)
    return (bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2])


def obb(shape):
    """Oriented bounding box -> (center, [axis dirs], [half sizes])."""
    o = Bnd_OBB()
    static(BRepBndLib, "AddOBB")(shape, o, False, True, False)
    c = o.Center()
    axes = [o.XDirection(), o.YDirection(), o.ZDirection()]
    hs = [o.XHSize(), o.YHSize(), o.ZHSize()]
    return (c.X(), c.Y(), c.Z()), [(a.X(), a.Y(), a.Z()) for a in axes], hs


SURF_NAMES = {
    GeomAbs_Plane: "plane", GeomAbs_Cylinder: "cylinder", GeomAbs_Cone: "cone",
    GeomAbs_Sphere: "sphere", GeomAbs_Torus: "torus", GeomAbs_BSplineSurface: "bspline",
    GeomAbs_BezierSurface: "bezier", GeomAbs_SurfaceOfRevolution: "revolution",
    GeomAbs_SurfaceOfExtrusion: "extrusion", GeomAbs_OffsetSurface: "offset",
}


CANONICAL_TOL = 1e-4          # mm: free-form surface accepted as analytic within this gap
_ANALYTIC = {GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Sphere, GeomAbs_Torus}
_canon_cache: dict = {}


def canonical_adaptor(face):
    """Analytic adaptor of a face.

    Many CAD systems export planes, cylinders and cones as B-spline or
    revolution surfaces. They are converted back to the analytic form when the
    deviation is below CANONICAL_TOL, so holes and features are recognised on
    such files too. Returns (adaptor, converted_flag).
    """
    from OCP.GeomAdaptor import GeomAdaptor_Surface
    ad = BRepAdaptor_Surface(face, True)
    if ad.GetType() in _ANALYTIC:
        return ad, False
    key = hash(face)
    hit = _canon_cache.get(key)
    if hit is not None and hit[0].IsSame(face):
        return (hit[1], True) if hit[1] is not None else (ad, False)
    res = None
    try:
        from OCP.GeomConvert import GeomConvert_SurfToAnaSurf
        surf = static(BRep_Tool, "Surface")(face)
        conv = GeomConvert_SurfToAnaSurf(surf)
        r = conv.ConvertToAnalytical(CANONICAL_TOL)
        if r is not None:
            g = GeomAdaptor_Surface(r)
            if g.GetType() in _ANALYTIC:
                res = g
    except Exception:
        res = None
    if len(_canon_cache) > 50000:
        _canon_cache.clear()
    _canon_cache[key] = (face, res)
    return (res, True) if res is not None else (ad, False)


def surface_type(face) -> str:
    try:
        ad, _ = canonical_adaptor(face)
        return SURF_NAMES.get(ad.GetType(), "other")
    except Exception:
        return "other"


def _angular_span(face, loc, d) -> float:
    """Angle (rad) covered by a face around an axis, from points sampled on it."""
    from OCP.BRepTools import BRepTools
    umin, umax, vmin, vmax = static(BRepTools, "UVBounds")(face)
    ad = BRepAdaptor_Surface(face, True)
    d = vunit(d)
    ref = None
    angs = []
    for i in range(24):
        for j in (0.25, 0.5, 0.75):
            q = ad.Value(umin + (umax - umin) * (i + 0.5) / 24, vmin + (vmax - vmin) * j)
            w = vsub((q.X(), q.Y(), q.Z()), loc)
            w = vsub(w, vmul(d, vdot(w, d)))
            if vnorm(w) < 1e-12:
                continue
            if ref is None:
                ref = vunit(w)
                ref2 = vcross(d, ref)
            angs.append(math.atan2(vdot(w, ref2), vdot(w, ref)) % (2 * math.pi))
    if len(angs) < 2:
        return 0.0
    angs.sort()
    gaps = [b - a for a, b in zip(angs, angs[1:])] + [angs[0] + 2 * math.pi - angs[-1]]
    return 2 * math.pi - max(gaps)


def face_info(face) -> dict:
    """Geometric description of a face useful for feature recognition."""
    ad, converted = canonical_adaptor(face)
    t = SURF_NAMES.get(ad.GetType(), "other")
    info = {"type": t, "reversed": face.Orientation() == TopAbs_REVERSED, "converted": converted}
    if t == "cylinder":
        c = ad.Cylinder()
        ax = c.Axis()
        info.update(radius=c.Radius(), axis_loc=_p(ax.Location()), axis_dir=_d(ax.Direction()))
    elif t == "cone":
        c = ad.Cone()
        ax = c.Axis()
        info.update(radius=c.RefRadius(), semi_angle=c.SemiAngle(), axis_loc=_p(ax.Location()),
                    axis_dir=_d(ax.Direction()), apex=_p(c.Apex()))
    elif t == "plane":
        pl = ad.Plane()
        ax = pl.Axis()
        n = _d(ax.Direction())
        if info["reversed"]:
            n = (-n[0], -n[1], -n[2])
        info.update(normal=n, origin=_p(ax.Location()))
    elif t == "torus":
        tt = ad.Torus()
        ax = tt.Axis()
        info.update(radius=tt.MinorRadius(), major_radius=tt.MajorRadius(),
                    axis_loc=_p(ax.Location()), axis_dir=_d(ax.Direction()))
    elif t == "sphere":
        sp = ad.Sphere()
        info.update(radius=sp.Radius(), center=_p(sp.Location()))
    if converted:
        # parameters of the original free-form surface
        from OCP.BRepTools import BRepTools
        umin, umax, vmin, vmax = static(BRepTools, "UVBounds")(face)
        info["u"] = (umin, umax)
        info["v"] = (vmin, vmax)
        if t in ("cylinder", "cone"):
            span = _angular_span(face, info["axis_loc"], info["axis_dir"])
            info["u"] = (0.0, span)
        if t == "plane":
            # orientation of the free-form face against the analytic normal
            p, n = face_point_normal(face)
            if n is not None and vdot(n, info["normal"]) < 0:
                info["normal"] = vmul(info["normal"], -1.0)
    else:
        info["u"] = (ad.FirstUParameter(), ad.LastUParameter())
        info["v"] = (ad.FirstVParameter(), ad.LastVParameter())
    return info


def face_point_normal(face, u=None, v=None):
    """Point and outward (orientation-aware) normal at (u, v) (default mid-param)."""
    from OCP.BRepLProp import BRepLProp_SLProps
    ad = BRepAdaptor_Surface(face, True)
    if u is None:
        u = 0.5 * (ad.FirstUParameter() + ad.LastUParameter())
    if v is None:
        v = 0.5 * (ad.FirstVParameter() + ad.LastVParameter())
    props = BRepLProp_SLProps(ad, u, v, 1, 1e-6)
    p = props.Value()
    if not props.IsNormalDefined():
        return _p(p), None
    n = props.Normal()
    if face.Orientation() == TopAbs_REVERSED:
        n.Reverse()
    return _p(p), _d(n)


def face_sample_point(face):
    """A point guaranteed to lie on the face (uses BRepTools UV bounds + classifier)."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt2d
    from OCP.TopAbs import TopAbs_IN
    umin, umax, vmin, vmax = static(BRepTools, "UVBounds")(face)
    cls = BRepClass_FaceClassifier()
    for fu in (0.5, 0.25, 0.75, 0.1, 0.9):
        for fv in (0.5, 0.25, 0.75, 0.1, 0.9):
            u = umin + fu * (umax - umin)
            v = vmin + fv * (vmax - vmin)
            cls.Perform(face, gp_Pnt2d(u, v), 1e-7)
            if cls.State() == TopAbs_IN:
                return face_point_normal(face, u, v)
    return face_point_normal(face)


def edge_curve_type(edge) -> str:
    try:
        t = BRepAdaptor_Curve(edge).GetType()
    except Exception:
        return "other"
    return {GeomAbs_Line: "line", GeomAbs_Circle: "circle"}.get(t, "other")


def edge_continuity(edge, f1, f2):
    """Return GeomAbs_Shape continuity between two faces across an edge."""
    try:
        return static(BRep_Tool, "Continuity")(edge, f1, f2)
    except Exception:
        from OCP.GeomAbs import GeomAbs_C0
        return GeomAbs_C0


def dihedral_angle(edge, f1, f2) -> float | None:
    """Angle in degrees between outward normals of two faces at an edge midpoint."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    try:
        c = BRepAdaptor_Curve(edge)
        p = c.Value(0.5 * (c.FirstParameter() + c.LastParameter()))
        ns = []
        for f in (f1, f2):
            surf = static(BRep_Tool, "Surface")(f)
            proj = GeomAPI_ProjectPointOnSurf(p, surf)
            if proj.NbPoints() == 0:
                return None
            u, v = proj.LowerDistanceParameters()
            _, n = face_point_normal(f, u, v)
            if n is None:
                return None
            ns.append(n)
        d = max(-1.0, min(1.0, sum(a * b for a, b in zip(ns[0], ns[1]))))
        return math.degrees(math.acos(d))
    except Exception:
        return None


# ------------------------------------------------------------------ small vectors

def _p(p) -> tuple[float, float, float]:
    return (p.X(), p.Y(), p.Z())


def _d(d) -> tuple[float, float, float]:
    return (d.X(), d.Y(), d.Z())


def vsub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def vadd(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def vmul(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def vdot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def vcross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def vnorm(a):
    return math.sqrt(vdot(a, a))


def vunit(a):
    n = vnorm(a)
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-15 else (0.0, 0.0, 0.0)


def parallel(a, b, tol_deg: float = 2.0) -> bool:
    return abs(vdot(vunit(a), vunit(b))) >= math.cos(math.radians(tol_deg))


def point_line_distance(p, loc, direction) -> float:
    d = vunit(direction)
    w = vsub(p, loc)
    return vnorm(vcross(w, d))


def project_on_axis(p, loc, direction) -> float:
    return vdot(vsub(p, loc), vunit(direction))


# --------------------------------------------------------------------- transforms

def trsf_to_list(trsf: gp_Trsf) -> list[float]:
    """Serialise a gp_Trsf as 12 floats (3x4 row-major)."""
    return [trsf.Value(r, c) for r in (1, 2, 3) for c in (1, 2, 3, 4)]


def trsf_from_list(vals: list[float]) -> gp_Trsf:
    t = gp_Trsf()
    if vals:
        t.SetValues(*vals)
    return t


def transform_point(trsf: gp_Trsf, p):
    q = gp_Pnt(*p)
    q.Transform(trsf)
    return _p(q)


def transform_dir(trsf: gp_Trsf, d):
    v = gp_Vec(*d)
    v.Transform(trsf)
    return _d(v)


def is_valid(shape) -> bool:
    from OCP.BRepCheck import BRepCheck_Analyzer
    if shape is None or shape.IsNull():
        return False
    try:
        return BRepCheck_Analyzer(shape).IsValid()
    except Exception:
        return False


def shape_type_name(shape) -> str:
    names = {TopAbs_COMPOUND: "compound", TopAbs_COMPSOLID: "compsolid", TopAbs_SOLID: "solid",
             TopAbs_SHELL: "shell", TopAbs_FACE: "face", TopAbs_WIRE: "wire",
             TopAbs_EDGE: "edge", TopAbs_VERTEX: "vertex"}
    return names.get(shape.ShapeType(), "shape")


def located(shape, trsf: gp_Trsf):
    """Return the shape moved by a transformation (shares geometry)."""
    from OCP.TopLoc import TopLoc_Location
    return shape.Moved(TopLoc_Location(trsf))


def axis_from(loc, direction) -> gp_Ax1:
    return gp_Ax1(gp_Pnt(*loc), gp_Dir(*direction))


def algo_failed(algo) -> bool:
    """True if an OCCT algorithm did not complete (works across OCP versions)."""
    for name in ("HasErrors",):
        fn = getattr(algo, name, None)
        if fn is not None:
            try:
                if fn():
                    return True
            except Exception:
                pass
    try:
        if not algo.IsDone():
            return True
    except Exception:
        pass
    try:
        rep = algo.GetReport()
        from OCP.Message import Message_Fail
        if rep is not None and rep.GetAlerts(Message_Fail).Size() > 0:
            return True
    except Exception:
        pass
    return False
