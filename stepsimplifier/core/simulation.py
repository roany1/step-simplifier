"""Simulation preparation: interferences, contacts, gaps, fluid domains,
cavities, body merge / split and protection rules for thermal / CFD models."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.gp import gp_Pnt

from . import occ
from .model import Model, Node

HEATSINK_KW = ["heatsink", "heat sink", "heat-sink", "dissipatore", "radiator", "radiatore",
               "kühlkörper", "kuhlkorper", "cooler", "fin", "fins", "aletta", "alette",
               "cold plate", "coldplate", "heat spreader", "heatpipe", "heat pipe"]
FAN_KW = ["fan", "ventola", "ventilatore", "lüfter", "blower", "soffiante", "impeller"]
VENT_KW = ["vent", "grille", "griglia", "louver", "feritoia", "aerazione", "ventilation"]
TIM_KW = ["tim", "thermal pad", "gap pad", "pad termico", "thermal interface", "grease",
          "pasta termica", "gap filler"]


@dataclass
class PairResult:
    a: str
    b: str
    a_name: str
    b_name: str
    kind: str              # interference | contact | gap
    distance: float = 0.0
    volume: float = 0.0
    point: tuple = (0.0, 0.0, 0.0)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def candidate_pairs(bbs: list, margin: float, chunk: int = 2048) -> list[tuple[int, int]]:
    """Index pairs whose (enlarged) bounding boxes overlap.

    Vectorised with NumPy so that assemblies with thousands of parts are
    pre-filtered quickly before any exact (and expensive) B-Rep test.
    """
    import numpy as np
    idx = [i for i, b in enumerate(bbs) if b]
    if len(idx) < 2:
        return []
    B = np.array([bbs[i] for i in idx], dtype=float)
    lo, hi = B[:, :3] - margin, B[:, 3:] + margin
    out = []
    n = len(idx)
    for s in range(0, n, chunk):
        e = min(n, s + chunk)
        ov = np.all((lo[s:e, None, :] <= hi[None, :, :]) & (hi[s:e, None, :] >= lo[None, :, :]), axis=2)
        ii, jj = np.nonzero(ov)
        for a, b in zip(ii + s, jj):
            if a < b:
                out.append((idx[a], idx[b]))
    return out


def _bbox_overlap(a, b, m: float) -> bool:
    return all(a[i] - m <= b[i + 3] and a[i + 3] + m >= b[i] for i in range(3))


def analyse_pairs(model: Model, contact_tol: float = 0.01, gap_max: float = 1.0,
                  check_interference: bool = True, progress=None,
                  uids: Optional[set] = None) -> list[PairResult]:
    parts = [p for p in model.parts() if uids is None or p.uid in uids]
    ws = [p.world_shape() for p in parts]
    bbs = [occ.bbox(s) for s in ws]
    out: list[PairResult] = []
    pairs = candidate_pairs(bbs, gap_max)
    for k, (i, j) in enumerate(pairs):
        if progress and k % 10 == 0:
            progress(k / max(1, len(pairs)), f"{parts[i].name} / {parts[j].name}")
        a, b = ws[i], ws[j]
        if check_interference and occ.solids(a) and occ.solids(b) and _bbox_overlap(bbs[i], bbs[j], 0):
            try:
                com = BRepAlgoAPI_Common(a, b)
                if not occ.algo_failed(com):
                    v = occ.volume(com.Shape())
                    ref = min(abs(occ.volume(a)), abs(occ.volume(b)))
                    if v > max(1e-9, 1e-7 * ref):
                        c = occ.centroid(com.Shape())
                        out.append(PairResult(parts[i].uid, parts[j].uid, parts[i].name,
                                              parts[j].name, "interference", 0.0, v, c))
                        continue
            except Exception:
                pass
        try:
            d = BRepExtrema_DistShapeShape(a, b)
            if not d.IsDone():
                continue
            dist = d.Value()
        except Exception:
            continue
        p = d.PointOnShape1(1) if d.NbSolution() else gp_Pnt()
        pt = (p.X(), p.Y(), p.Z())
        if dist <= contact_tol:
            out.append(PairResult(parts[i].uid, parts[j].uid, parts[i].name, parts[j].name,
                                  "contact", dist, 0.0, pt))
        elif dist <= gap_max:
            out.append(PairResult(parts[i].uid, parts[j].uid, parts[i].name, parts[j].name,
                                  "gap", dist, 0.0, pt))
    return out


def contact_faces(node: Node, others: Iterable[Node], tol: float = 0.01) -> set[int]:
    """Indices (local) of the faces of node touching any other part."""
    ws = node.world_shape()
    bb = occ.bbox(ws)
    cand = [o.world_shape() for o in others if o is not node and o.shape is not None
            and _bbox_overlap(bb, occ.bbox(o.world_shape()) or bb, tol)]
    if not cand:
        return set()
    comp = occ.make_compound(cand)
    cbb = occ.bbox(comp)
    out = set()
    for i, f in enumerate(occ.faces(ws)):
        fb = occ.bbox(f)
        if fb is None or not _bbox_overlap(fb, cbb, tol):
            continue
        try:
            d = BRepExtrema_DistShapeShape(f, comp)
            if d.IsDone() and d.Value() <= tol:
                out.add(i)
        except Exception:
            pass
    return out


def _keyword_match(name: str, words: list[str]) -> bool:
    low = name.lower()
    for w in words:
        if len(w) <= 3:
            if re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", low):
                return True
        elif w in low:
            return True
    return False


def protection_candidates(model: Model, heatsinks=True, fins=True, fans=True, vents=True,
                          tims=True) -> dict[str, list[Node]]:
    """Parts that should be protected for thermal / CFD studies."""
    out: dict[str, list[Node]] = {"heatsink": [], "fan": [], "vent": [], "tim": []}
    for p in model.parts():
        names = p.name + " " + (p.parent.name if p.parent else "")
        if (heatsinks or fins) and (_keyword_match(names, HEATSINK_KW) or (fins and _looks_finned(p))):
            out["heatsink"].append(p)
        elif fans and _keyword_match(names, FAN_KW):
            out["fan"].append(p)
        elif vents and _keyword_match(names, VENT_KW):
            out["vent"].append(p)
        elif tims and _keyword_match(names, TIM_KW):
            out["tim"].append(p)
    return out


def _looks_finned(p: Node) -> bool:
    """Many parallel planar faces with large area/volume ratio -> finned part."""
    pr = p.props()
    if not pr or pr.get("solids", 0) == 0 or pr.get("volume", 0) <= 0:
        return False
    planes = pr["surf_count"].get("plane", 0)
    if planes < 20:
        return False
    dims = pr["obb_dims"]
    # specific surface much higher than the bounding box one
    box_ratio = 2 * (dims[0] * dims[1] + dims[1] * dims[2] + dims[0] * dims[2]) / max(
        dims[0] * dims[1] * dims[2], 1e-9)
    return pr["area"] / pr["volume"] > 2.0 * box_ratio


@dataclass
class FluidResult:
    external: Optional[object] = None
    cavities: list = field(default_factory=list)
    box: tuple = ()
    message: str = ""


def _solids_union_tools(model: Model, uids: Optional[set]):
    return [p.world_shape() for p in model.parts()
            if occ.solids(p.shape) and (uids is None or p.uid in uids)]


def fluid_domains(model: Model, margins=(0.5, 0.5, 0.5, 0.5, 0.5, 2.0), relative: bool = True,
                  uids: Optional[set] = None, fuzzy: float = 1e-4, progress=None) -> FluidResult:
    """Subtract all solids from an enclosing box.

    margins = (-x, +x, -y, +y, -z, +z), relative to the model size when
    ``relative`` is True, absolute millimetres otherwise. The resulting solid
    that touches the box boundary is the external domain; solids that do not
    are closed internal cavities (internal fluid volumes).
    """
    tools = _solids_union_tools(model, uids)
    if not tools:
        return FluidResult(message="no solids")
    bb = occ.bbox(occ.make_compound(tools))
    dims = occ.bbox_dims(bb)
    m = list(margins)
    if relative:
        m = [m[0] * dims[0], m[1] * dims[0], m[2] * dims[1], m[3] * dims[1], m[4] * dims[2],
             m[5] * dims[2]]
    box_min = (bb[0] - m[0], bb[1] - m[2], bb[2] - m[4])
    box_max = (bb[3] + m[1], bb[4] + m[3], bb[5] + m[5])
    box = BRepPrimAPI_MakeBox(gp_Pnt(*box_min), gp_Pnt(*box_max)).Shape()
    if progress:
        progress(0.2, "Boolean subtraction")
    cut = BRepAlgoAPI_Cut()
    cut.SetArguments(occ.shape_list([box]))
    cut.SetTools(occ.shape_list(tools))
    cut.SetFuzzyValue(fuzzy)
    cut.SetRunParallel(True)
    cut.Build()
    if occ.algo_failed(cut):
        return FluidResult(message="boolean failed")
    res = cut.Shape()
    ext, cav = None, []
    tol = 1e-6 * max(dims) + 1e-6
    for s in occ.solids(res):
        sb = occ.bbox(s)
        touches = any(abs(sb[k] - box_min[k]) < tol for k in range(3)) or \
            any(abs(sb[k + 3] - box_max[k]) < tol for k in range(3))
        if touches and ext is None:
            ext = s
        elif touches:
            ext = BRepAlgoAPI_Fuse(ext, s).Shape()
        else:
            cav.append(s)
    return FluidResult(ext, cav, box_min + box_max, "")


def internal_cavities(model: Model, uids: Optional[set] = None, progress=None) -> list:
    """Closed internal fluid volumes (air trapped inside the enclosure)."""
    r = fluid_domains(model, margins=(1.0, 1.0, 1.0, 1.0, 1.0, 1.0), relative=False, uids=uids,
                      progress=progress)
    return r.cavities


def merge_parts(model: Model, uids: list[str], name: str = "Merged") -> Optional[Node]:
    nodes = [model.find(u) for u in uids]
    nodes = [n for n in nodes if n is not None and n.is_part]
    if len(nodes) < 2:
        return None
    shapes = [n.world_shape() for n in nodes]
    fu = BRepAlgoAPI_Fuse()
    fu.SetArguments(occ.shape_list(shapes[:1]))
    fu.SetTools(occ.shape_list(shapes[1:]))
    fu.SetRunParallel(True)
    fu.Build()
    if occ.algo_failed(fu):
        return None
    from .repair import unify
    res = fu.Shape()
    try:
        res = unify(res)
    except Exception:
        pass
    parent = nodes[0].parent
    ptr = parent.world_trsf() if parent else None
    local = occ.located(res, ptr.Inverted()) if ptr is not None else res
    new = Node(name, shape=local, color=nodes[0].color)
    new.status = "modified"
    new.metadata["merged_from"] = [n.name for n in nodes]
    for n in nodes:
        model.remove(n.uid, force=True)
    if parent is None or model.find(parent.uid) is None:
        parent = model.root
    parent.add(new)
    return new


def split_part(model: Model, uid: str) -> list[Node]:
    n = model.find(uid)
    if n is None or not n.is_part:
        return []
    bodies = occ.solids(n.shape)
    if len(bodies) < 2:
        return []
    n.kind = "assembly"
    n.shape = None
    n._props = None
    out = []
    for i, b in enumerate(bodies, 1):
        c = Node(f"{n.name}_body{i}", shape=b, color=n.color)
        c.status = "modified"
        n.add(c)
        out.append(c)
    return out


def add_domain_nodes(model: Model, shapes: list, name: str, color=(0.3, 0.7, 1.0)) -> Node:
    grp = Node(name, kind="assembly")
    for i, s in enumerate(shapes, 1):
        c = Node(f"{name}_{i}", shape=s, color=color)
        c.metadata["fluid_domain"] = True
        c.status = "modified"
        grp.add(c)
    model.root.add(grp)
    return grp
