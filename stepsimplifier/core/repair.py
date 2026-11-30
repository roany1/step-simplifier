"""Geometry repair utilities (ShapeFix / sewing / unification)."""
from __future__ import annotations

from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing, BRepBuilderAPI_MakeSolid
from OCP.BRepLib import BRepLib
from OCP.ShapeFix import ShapeFix_Shape, ShapeFix_Solid, ShapeFix_Wireframe
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

from . import occ


def fix_shape(shape, precision: float = 1e-4, max_tol: float = 0.1):
    sf = ShapeFix_Shape(shape)
    sf.SetPrecision(precision)
    sf.SetMaxTolerance(max_tol)
    sf.Perform()
    return sf.Shape()


def fix_small_edges(shape, min_len: float):
    fw = ShapeFix_Wireframe(shape)
    fw.SetPrecision(min_len)
    fw.ModeDropSmallEdges = True
    fw.FixSmallEdges()
    fw.FixWireGaps()
    return fw.Shape()


def unify(shape, edges: bool = True, faces: bool = True, lin_tol: float = 1e-6,
          ang_tol: float = 1e-6, concat_bsplines: bool = False, safe_input: bool = True):
    u = ShapeUpgrade_UnifySameDomain(shape, edges, faces, concat_bsplines)
    try:
        u.SetSafeInputMode(safe_input)
    except Exception:
        pass
    u.SetLinearTolerance(lin_tol)
    u.SetAngularTolerance(ang_tol)
    u.Build()
    return u.Shape()


def sew(shape, tolerance: float = 1e-3):
    s = BRepBuilderAPI_Sewing(tolerance)
    s.Add(shape)
    s.Perform()
    return s.SewedShape()


def sew_to_solid(shape, tolerance: float = 1e-3):
    """Sew faces into closed shells and build solids. Returns None on failure."""
    sewn = sew(shape, tolerance)
    shells = occ.shells(sewn)
    if not shells:
        return None
    solids = []
    for sh in shells:
        if not sh.Closed() and not _closed(sh):
            continue
        ms = BRepBuilderAPI_MakeSolid(sh)
        if not ms.IsDone():
            continue
        so = ms.Solid()
        sfs = ShapeFix_Solid(so)
        sfs.Perform()
        so = sfs.Solid() if hasattr(sfs, "Solid") else sfs.Shape()
        try:
            occ.static(BRepLib, "OrientClosedSolid")(occ.cast(so))
        except Exception:
            pass
        solids.append(so)
    if not solids:
        return None
    return solids[0] if len(solids) == 1 else occ.make_compound(solids)


def _closed(shell) -> bool:
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    fb = ShapeAnalysis_FreeBounds(shell, 1e-6)
    return fb.GetClosedWires().IsNull() or not occ.edges(fb.GetClosedWires())


def close_small_gaps(shape, tolerance: float):
    """Sew with a gap tolerance; if all shells close, rebuild solids."""
    if occ.solids(shape) and occ.is_valid(shape):
        sewn = sew(shape, tolerance)
        if occ.solids(sewn) and occ.is_valid(sewn):
            return sewn
        return shape
    s = sew_to_solid(shape, tolerance)
    return s if s is not None else sew(shape, tolerance)


def repair_geometry(shape, precision: float = 1e-4, max_tol: float = 0.1,
                    sew_tol: float = 1e-3, do_unify: bool = False):
    """Generic repair pipeline used by the 'Repair Geometry' command."""
    out = fix_shape(shape, precision, max_tol)
    if not occ.solids(out) and occ.faces(out):
        s = sew_to_solid(out, sew_tol)
        if s is not None:
            out = s
    if occ.solids(out):
        for so in occ.solids(out):
            try:
                occ.static(BRepLib, "OrientClosedSolid")(so)
            except Exception:
                pass
    if do_unify:
        try:
            out = unify(out)
        except Exception:
            pass
    return out
