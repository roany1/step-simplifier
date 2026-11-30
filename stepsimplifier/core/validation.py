"""Geometry quality control."""
from __future__ import annotations

from dataclasses import dataclass, field

from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds, ShapeAnalysis_ShapeTolerance

from . import occ


@dataclass
class ValidationReport:
    uid: str = ""
    name: str = ""
    valid: bool = True
    solids: int = 0
    open_shells: int = 0
    free_edges: int = 0
    non_manifold_edges: int = 0
    self_intersections: int = -1     # -1 = not checked
    max_tolerance: float = 0.0
    negative_volume: bool = False
    volume: float = 0.0
    area: float = 0.0
    issues: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues

    def as_dict(self) -> dict:
        d = self.__dict__.copy()
        d["ok"] = self.ok
        return d


def free_edge_count(shape) -> int:
    fb = ShapeAnalysis_FreeBounds(shape, 1e-6)
    n = 0
    for w in (fb.GetOpenWires(), fb.GetClosedWires()):
        if w is not None and not w.IsNull():
            n += len(occ.edges(w))
    return n


def non_manifold_edges(shape) -> int:
    m = occ.edge_face_map(shape)
    n = 0
    for i in range(1, m.Extent() + 1):
        uniq = []
        for f in occ.iter_list(m.FindFromIndex(i)):
            if not any(f.IsSame(u) for u in uniq):
                uniq.append(f)
        if len(uniq) > 2:
            n += 1
    return n


def self_intersections(shape, fuzzy: float = 0.0) -> int:
    from OCP.BOPAlgo import BOPAlgo_ArgumentAnalyzer
    a = BOPAlgo_ArgumentAnalyzer()
    a.SetShape1(shape)
    a.SelfInterMode = True
    a.ArgumentTypeMode = False
    a.SmallEdgeMode = False
    a.RebuildFaceMode = False
    a.TangentMode = False
    a.MergeVertexMode = False
    a.MergeEdgeMode = False
    a.ContinuityMode = False
    a.CurveOnSurfaceMode = False
    try:
        a.SetFuzzyValue(fuzzy)
    except Exception:
        pass
    a.Perform()
    if not a.HasFaulty():
        return 0
    try:
        return max(1, a.GetCheckResult().Size())
    except Exception:
        return 1


def validate_shape(shape, uid: str = "", name: str = "", check_self_inter: bool = False,
                   gap_tolerance: float = 1e-3) -> ValidationReport:
    r = ValidationReport(uid=uid, name=name)
    if shape is None or shape.IsNull():
        r.valid = False
        r.issues.append("null_shape")
        return r
    try:
        r.valid = BRepCheck_Analyzer(shape).IsValid()
    except Exception:
        r.valid = False
    if not r.valid:
        r.issues.append("invalid_brep")
    sl = occ.solids(shape)
    r.solids = len(sl)
    if not sl:
        r.issues.append("no_solid")
    r.free_edges = free_edge_count(shape) if sl else 0
    if r.free_edges:
        r.issues.append("open_edges")
    r.open_shells = sum(1 for sh in occ.shells(shape) if not sh.Closed()) if sl else 0
    if r.open_shells:
        r.issues.append("open_shell")
    r.non_manifold_edges = non_manifold_edges(shape)
    if r.non_manifold_edges:
        r.issues.append("non_manifold")
    try:
        r.max_tolerance = ShapeAnalysis_ShapeTolerance().Tolerance(shape, 1)
    except Exception:
        r.max_tolerance = 0.0
    if r.max_tolerance > gap_tolerance:
        r.issues.append("gaps")
    if sl:
        v = occ.volume(shape)
        r.volume = v
        if v < 0:
            r.negative_volume = True
            r.issues.append("negative_volume")
    r.area = occ.area(shape)
    if check_self_inter:
        try:
            r.self_intersections = self_intersections(shape)
        except Exception:
            r.self_intersections = -1
        if r.self_intersections > 0:
            r.issues.append("self_intersection")
    return r


def is_acceptable(shape, reference=None, max_volume_loss: float = 0.5) -> tuple[bool, str]:
    """Quick acceptance test used by the automatic rollback.

    A modified part is accepted if it is a valid B-Rep containing solids and its
    volume did not collapse compared with the reference.
    """
    if shape is None or shape.IsNull():
        return False, "null"
    if not occ.is_valid(shape):
        return False, "invalid_brep"
    if reference is not None and occ.solids(reference):
        if not occ.solids(shape):
            return False, "solid_lost"
        v0 = abs(occ.volume(reference))
        v1 = occ.volume(shape)
        if v1 <= 0:
            return False, "negative_volume"
        if v0 > 0 and v1 < v0 * (1 - max_volume_loss):
            return False, "volume_collapse"
    return True, ""


def validate_model(model, check_self_inter: bool = False, progress=None) -> list[ValidationReport]:
    parts = model.parts()
    out = []
    for i, p in enumerate(parts):
        if progress:
            progress(i / max(1, len(parts)), p.name)
        out.append(validate_shape(p.shape, p.uid, p.name, check_self_inter))
    return out
