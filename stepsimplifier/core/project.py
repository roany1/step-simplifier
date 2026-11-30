"""Project files (*.ssproj): a zip with the tree (JSON), the geometry of the
current and original models (OCCT binary B-Rep, sharing preserved) and the
user settings."""
from __future__ import annotations

import io
import json
import time
import zipfile
from typing import Optional

from OCP.BinTools import BinTools
from OCP.TopoDS import TopoDS_Iterator, TopoDS_Shape

from . import occ
from .model import Model, Node

FORMAT_VERSION = 1


def _json_safe(v):
    try:
        json.dumps(v)
        return v
    except TypeError:
        return str(v)


def _collect(model: Model, shapes: list) -> dict:
    def find_idx(s):
        for i, t in enumerate(shapes):
            if t.IsEqual(s):
                return i
        shapes.append(s)
        return len(shapes) - 1

    def ser(n: Node) -> dict:
        return {
            "uid": n.uid, "name": n.name, "kind": n.kind,
            "trsf": occ.trsf_to_list(n.trsf), "color": n.color, "prototype": n.prototype,
            "metadata": {k: _json_safe(v) for k, v in n.metadata.items()},
            "protected": n.protected, "hidden": n.hidden, "status": n.status,
            "shape": find_idx(n.shape) if n.shape is not None else None,
            "children": [ser(c) for c in n.children],
        }
    return {"root": ser(model.root), "source_path": model.source_path, "units": model.units,
            "metadata": {k: _json_safe(v) for k, v in model.metadata.items()}}


def _bin(shapes: list) -> bytes:
    buf = io.BytesIO()
    occ.static(BinTools, "Write")(occ.make_compound(shapes), buf)
    return buf.getvalue()


def _unbin(data: bytes) -> list:
    s = TopoDS_Shape()
    occ.static(BinTools, "Read")(s, io.BytesIO(data))
    out = []
    it = TopoDS_Iterator(s)
    while it.More():
        out.append(it.Value())
        it.Next()
    return out


def _deser(d: dict, shapes: list, parent: Optional[Node] = None) -> Node:
    n = Node(name=d["name"], kind=d["kind"], trsf=occ.trsf_from_list(d["trsf"]),
             color=tuple(d["color"]) if d.get("color") else None, uid=d["uid"],
             prototype=d.get("prototype", ""), metadata=d.get("metadata", {}),
             protected=d.get("protected", False), hidden=d.get("hidden", False),
             status=d.get("status", "original"))
    if d.get("shape") is not None:
        n.shape = shapes[d["shape"]]
    n.parent = parent
    n.children = [_deser(c, shapes, n) for c in d.get("children", [])]
    return n


def save_project(path: str, session, settings: Optional[dict] = None) -> str:
    cur_shapes: list = []
    org_shapes: list = []
    cur = _collect(session.model, cur_shapes)
    org = _collect(session.original, org_shapes)
    meta = {
        "format": "STEP Simplifier project", "version": FORMAT_VERSION,
        "saved": time.strftime("%Y-%m-%d %H:%M:%S"), "author_app": "STEP Simplifier - Roany Romano",
        "history": session.history_labels(), "stats": session.totals(),
        "processing_time": session.processing_time,
        "log": [{"label": r.label, "stats": r.stats, "messages": r.messages,
                 "warnings": r.warnings, "rolled_back": r.rolled_back,
                 "duration": r.duration} for r in session.log],
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("project.json", json.dumps(meta, indent=2))
        z.writestr("current.json", json.dumps(cur))
        z.writestr("original.json", json.dumps(org))
        z.writestr("current.bin", _bin(cur_shapes))
        z.writestr("original.bin", _bin(org_shapes))
        z.writestr("settings.json", json.dumps(settings or {}, indent=2))
    return path


def load_project(path: str):
    from .session import Session, OpResult
    with zipfile.ZipFile(path) as z:
        meta = json.loads(z.read("project.json"))
        cur = json.loads(z.read("current.json"))
        org = json.loads(z.read("original.json"))
        cur_shapes = _unbin(z.read("current.bin"))
        org_shapes = _unbin(z.read("original.bin"))
        settings = json.loads(z.read("settings.json")) if "settings.json" in z.namelist() else {}

    def to_model(d, shapes):
        return Model(_deser(d["root"], shapes), d.get("source_path", ""), d.get("units", "mm"),
                     d.get("metadata", {}))
    original = to_model(org, org_shapes)
    current = to_model(cur, cur_shapes)
    s = Session(original)
    s.model = current
    s.processing_time = meta.get("processing_time", 0.0)
    for e in meta.get("log", []):
        r = OpResult(e["label"], e.get("stats", {}), e.get("messages", []), e.get("warnings", []),
                     e.get("rolled_back", []), e.get("duration", 0.0))
        s.log.append(r)
    return s, settings
