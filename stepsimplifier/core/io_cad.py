"""CAD import / export.

Import keeps the assembly structure through the OCAF/XCAF document
(names, colours, instance placements). Export rebuilds a fresh XCAF document
from the in-memory tree so that the hierarchy, names, colours and placements
survive a round trip. Geometry is always the real B-Rep, never a mesh, except
for the STL / OBJ exporters which tessellate on purpose.
"""
from __future__ import annotations

import os
import re
from typing import Callable, Optional

from OCP.BRep import BRep_Builder
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.IFSelect import IFSelect_RetDone
from OCP.Interface import Interface_Static
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.STEPCAFControl import STEPCAFControl_Reader, STEPCAFControl_Writer
from OCP.STEPControl import STEPControl_AsIs
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDF import TDF_Label
from OCP.TDataStd import TDataStd_Name
from OCP.TDocStd import TDocStd_Document
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Shape
from OCP.XCAFApp import XCAFApp_Application
from OCP.XCAFDoc import (XCAFDoc_DocumentTool, XCAFDoc_ColorSurf, XCAFDoc_ColorGen,
                         XCAFDoc_ShapeTool)

from . import occ
from .model import Model, Node

Progress = Optional[Callable[[float, str], None]]

IMPORT_FILTERS = "CAD (*.step *.stp *.STEP *.STP *.iges *.igs *.IGES *.IGS *.brep *.brp *.BREP)"
STEP_SCHEMAS = {"AP203": 3, "AP214": 4, "AP242": 5}
EXPORT_FORMATS = ["STEP AP242", "STEP AP214", "STEP AP203", "BREP", "IGES", "STL", "OBJ"]


class CadIOError(RuntimeError):
    pass


# ============================================================== XCAF helpers

def _new_doc() -> TDocStd_Document:
    doc = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
    occ.static(XCAFApp_Application, "GetApplication")().InitDocument(doc)
    try:
        occ.static(XCAFDoc_DocumentTool, "SetLengthUnit")(doc, 0.001)  # millimetres
    except Exception:
        pass
    return doc


def _label_name(label: TDF_Label) -> str:
    attr = TDataStd_Name()
    if label.FindAttribute(occ.static(TDataStd_Name, "GetID")(), attr):
        try:
            return attr.Get().ToExtString()
        except Exception:
            return str(attr.Get())
    return ""


def _label_color(ctool, label: TDF_Label, shape: TopoDS_Shape | None = None):
    col = Quantity_Color()
    for kind in (XCAFDoc_ColorSurf, XCAFDoc_ColorGen):
        try:
            if ctool.GetColor(label, kind, col):
                return (col.Red(), col.Green(), col.Blue())
        except Exception:
            pass
        if shape is not None:
            try:
                if ctool.GetColor(shape, kind, col):
                    return (col.Red(), col.Green(), col.Blue())
            except Exception:
                pass
    return None


def _first_subshape_color(ctool, shape):
    """Colours are often stored on solids/faces rather than the part label."""
    col = Quantity_Color()
    for s in occ.solids(shape)[:1] + occ.faces(shape)[:3]:
        for kind in (XCAFDoc_ColorSurf, XCAFDoc_ColorGen):
            try:
                if ctool.GetColor(s, kind, col):
                    return (col.Red(), col.Green(), col.Blue())
            except Exception:
                pass
    return None


def label_entry(label: TDF_Label) -> str:
    from OCP.TCollection import TCollection_AsciiString
    from OCP.TDF import TDF_Tool
    s = TCollection_AsciiString()
    occ.static(TDF_Tool, "Entry")(label, s)
    return s.ToCString()


def quiet_occt() -> None:
    """Silence the OCCT transfer statistics printed on stdout."""
    try:
        from OCP.Message import Message
        msgr = occ.static(Message, "DefaultMessenger")()
        msgr.ChangePrinters().Clear()
    except Exception:
        pass


def _init_step_controller():
    from OCP.STEPControl import STEPControl_Controller
    try:
        occ.static(STEPControl_Controller, "Init")()
    except Exception:
        pass


quiet_occt()


# ================================================================== import

def read_step_header(path: str) -> dict:
    """Parse the STEP HEADER section (schema, originating system, units)."""
    info: dict = {}
    try:
        with open(path, "r", errors="ignore") as fh:
            head = fh.read(20000)
    except OSError:
        return info
    m = re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']+)'", head, re.I)
    if m:
        schema = m.group(1).upper()
        info["schema_raw"] = m.group(1)
        if "AP242" in schema or "AP242" in head.upper() or "MANAGED_MODEL_BASED_3D" in schema:
            info["schema"] = "AP242"
        elif "AUTOMOTIVE_DESIGN" in schema or "AP214" in schema:
            info["schema"] = "AP214"
        elif "CONFIG_CONTROL" in schema or "AP203" in schema:
            info["schema"] = "AP203"
        else:
            info["schema"] = schema
    m = re.search(r"FILE_NAME\s*\((.*?)\);", head, re.S | re.I)
    if m:
        parts = re.findall(r"'([^']*)'", m.group(1))
        if parts:
            info["file_name"] = parts[0]
        if len(parts) > 1:
            info["timestamp"] = parts[1]
        if len(parts) >= 2:
            info["originating_system"] = parts[-2] if len(parts) >= 3 else ""
            info["preprocessor"] = parts[-3] if len(parts) >= 4 else ""
    m = re.search(r"FILE_DESCRIPTION\s*\(\s*\(\s*'([^']*)'", head, re.I)
    if m:
        info["description"] = m.group(1)
    # units: scan a bigger chunk for the length unit definition
    try:
        with open(path, "r", errors="ignore") as fh:
            body = fh.read(4_000_000)
        if re.search(r"CONVERSION_BASED_UNIT\s*\(\s*'INCH'", body, re.I):
            info["file_units"] = "inch"
        elif re.search(r"SI_UNIT\s*\(\s*\.MILLI\.\s*,\s*\.METRE\.", body, re.I):
            info["file_units"] = "mm"
        elif re.search(r"SI_UNIT\s*\(\s*\.CENTI\.\s*,\s*\.METRE\.", body, re.I):
            info["file_units"] = "cm"
        elif re.search(r"SI_UNIT\s*\(\s*\$\s*,\s*\.METRE\.", body, re.I):
            info["file_units"] = "m"
    except OSError:
        pass
    return info


def _walk_xcaf(stool, ctool, label: TDF_Label, parent: Node, proto_names: dict,
               split_bodies: bool, depth: int = 0, loc=None, inst_label: TDF_Label | None = None):
    """Recursively convert an XCAF label into Node objects."""
    name = _label_name(inst_label) if inst_label is not None else ""
    ref_name = _label_name(label)
    name = name or ref_name or "Component"
    proto = label_entry(label)
    trsf = loc.Transformation() if loc is not None else None

    part_number = ref_name or name
    if occ.static(XCAFDoc_ShapeTool, "IsAssembly")(label):
        node = Node(name, kind="assembly", prototype=proto)
        node.metadata["part_number"] = part_number
        if trsf is not None:
            node.trsf = trsf
        node.metadata["xcaf_entry"] = proto
        parent.add(node)
        comps = occ.new_label_sequence()
        occ.static(XCAFDoc_ShapeTool, "GetComponents")(label, comps, False)
        for comp in occ.iter_sequence(comps):
            ref = TDF_Label()
            if occ.static(XCAFDoc_ShapeTool, "GetReferredShape")(comp, ref):
                cloc = occ.static(XCAFDoc_ShapeTool, "GetLocation")(comp)
                child = _walk_xcaf(stool, ctool, ref, node, proto_names, split_bodies,
                                   depth + 1, cloc, comp)
                if child is not None:
                    col = _label_color(ctool, comp)
                    if col is not None and child.color is None:
                        child.color = col
        return node

    shape = occ.static(XCAFDoc_ShapeTool, "GetShape")(label)
    if shape is None or shape.IsNull():
        return None
    # The shape stored on a prototype label carries no instance location.
    color = _label_color(ctool, label, shape) or _first_subshape_color(ctool, shape)
    bodies = occ.solids(shape)
    if split_bodies and len(bodies) > 1:
        node = Node(name, kind="assembly", prototype=proto)
        node.metadata["part_number"] = part_number
        if trsf is not None:
            node.trsf = trsf
        parent.add(node)
        for i, b in enumerate(bodies, 1):
            bcol = _first_subshape_color(ctool, b) or color
            child = Node(f"{name}_body{i}", kind="part", shape=b, color=bcol,
                         prototype=f"{proto}#b{i}")
            child.metadata["body_index"] = i
            node.add(child)
        return node
    node = Node(name, kind="part", shape=shape, color=color, prototype=proto)
    node.metadata["part_number"] = part_number
    if trsf is not None:
        node.trsf = trsf
    node.metadata["xcaf_entry"] = proto
    parent.add(node)
    return node


def _doc_to_model(doc, path: str, split_bodies: bool) -> Model:
    stool = occ.static(XCAFDoc_DocumentTool, "ShapeTool")(doc.Main())
    ctool = occ.static(XCAFDoc_DocumentTool, "ColorTool")(doc.Main())
    root = Node(os.path.splitext(os.path.basename(path))[0] or "Model", kind="assembly")
    free = occ.new_label_sequence()
    stool.GetFreeShapes(free)
    for lab in occ.iter_sequence(free):
        _walk_xcaf(stool, ctool, lab, root, {}, split_bodies)
    # Collapse a single top-level assembly into the root for a cleaner tree.
    if len(root.children) == 1 and root.children[0].kind == "assembly":
        only = root.children[0]
        root.children = []
        root.name = only.name or root.name
        root.trsf = only.trsf
        for c in only.children:
            root.add(c)
    dedupe_names(root)
    return Model(root, source_path=path, units="mm")


def dedupe_names(root: Node) -> int:
    """Give unique names to siblings that share a name (CAD style 'Name:1', 'Name:2').

    The original name stays available as the part number in the metadata.
    Returns the number of renamed nodes.
    """
    renamed = 0
    for n in root.walk():
        counts: dict[str, int] = {}
        for c in n.children:
            counts[c.name] = counts.get(c.name, 0) + 1
        seen: dict[str, int] = {}
        for c in n.children:
            if counts[c.name] > 1:
                k = seen.get(c.name, 0) + 1
                seen[c.name] = k
                c.metadata.setdefault("part_number", c.name)
                c.metadata["original_name"] = c.name
                c.name = f"{c.name}:{k}"
                renamed += 1
    return renamed


def import_step(path: str, split_bodies: bool = True, progress: Progress = None) -> Model:
    if progress:
        progress(0.05, "Reading STEP file")
    doc = _new_doc()
    reader = STEPCAFControl_Reader()
    reader.SetColorMode(True)
    reader.SetNameMode(True)
    reader.SetLayerMode(True)
    try:
        reader.SetPropsMode(True)
    except Exception:
        pass
    status = reader.ReadFile(path)
    if status != IFSelect_RetDone:
        raise CadIOError(f"Cannot read STEP file: {path}")
    if progress:
        progress(0.35, "Transferring geometry")
    if not reader.Transfer(doc):
        raise CadIOError("STEP transfer failed")
    if progress:
        progress(0.8, "Building assembly tree")
    model = _doc_to_model(doc, path, split_bodies)
    model.metadata.update(read_step_header(path))
    model.metadata["format"] = "STEP"
    model.metadata["file_size"] = os.path.getsize(path)
    if progress:
        progress(1.0, "Done")
    return model


def import_iges(path: str, split_bodies: bool = True, progress: Progress = None) -> Model:
    from OCP.IGESCAFControl import IGESCAFControl_Reader
    if progress:
        progress(0.05, "Reading IGES file")
    doc = _new_doc()
    reader = IGESCAFControl_Reader()
    reader.SetColorMode(True)
    reader.SetNameMode(True)
    reader.SetLayerMode(True)
    if reader.ReadFile(path) != IFSelect_RetDone:
        raise CadIOError(f"Cannot read IGES file: {path}")
    if not reader.Transfer(doc):
        raise CadIOError("IGES transfer failed")
    model = _doc_to_model(doc, path, split_bodies)
    # IGES usually delivers trimmed surfaces: try to sew them into solids.
    from .repair import sew_to_solid
    for p in model.parts():
        if not occ.solids(p.shape) and occ.faces(p.shape):
            try:
                s = sew_to_solid(p.shape, 0.01)
                if s is not None:
                    p.shape = s
                    p.metadata["sewn_from_surfaces"] = True
                    p._props = None
            except Exception:
                pass
    if split_bodies:
        from .simulation import split_part
        for p in model.parts():
            if len(occ.solids(p.shape)) > 1:
                split_part(model, p.uid)
    model.metadata["format"] = "IGES"
    model.metadata["file_size"] = os.path.getsize(path)
    if progress:
        progress(1.0, "Done")
    return model


def import_brep(path: str, split_bodies: bool = True, progress: Progress = None) -> Model:
    shape = TopoDS_Shape()
    builder = BRep_Builder()
    ok = occ.static(BRepTools, "Read")(shape, path, builder)
    if not ok or shape.IsNull():
        raise CadIOError(f"Cannot read BREP file: {path}")
    name = os.path.splitext(os.path.basename(path))[0]
    root = Node(name, kind="assembly")
    bodies = occ.solids(shape)
    if split_bodies and len(bodies) > 1:
        for i, b in enumerate(bodies, 1):
            root.add(Node(f"{name}_body{i}", shape=b, prototype=f"brep#{i}"))
    else:
        root.add(Node(name, shape=shape, prototype="brep#1"))
    m = Model(root, source_path=path)
    m.metadata.update(format="BREP", file_size=os.path.getsize(path))
    return m


def import_cad(path: str, split_bodies: bool = True, progress: Progress = None) -> Model:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".step", ".stp", ".p21"):
        return import_step(path, split_bodies, progress)
    if ext in (".iges", ".igs"):
        return import_iges(path, split_bodies, progress)
    if ext in (".brep", ".brp"):
        return import_brep(path, split_bodies, progress)
    raise CadIOError(f"Unsupported format: {ext}")


# ================================================================== export

def _filter_tree(node: Node, keep: Optional[set[str]]) -> Optional[Node]:
    """Return a cloned sub-tree that only contains parts whose uid is in keep."""
    if keep is None:
        return node.clone()
    if node.is_part:
        return node.clone() if node.uid in keep else None
    kids = [k for k in (_filter_tree(c, keep) for c in node.children) if k is not None]
    if not kids:
        return None
    n = node.clone()
    n.children = []
    for k in kids:
        n.add(k)
    return n


def model_to_doc(root: Node) -> TDocStd_Document:
    doc = _new_doc()
    stool = occ.static(XCAFDoc_DocumentTool, "ShapeTool")(doc.Main())
    ctool = occ.static(XCAFDoc_DocumentTool, "ColorTool")(doc.Main())
    set_name = occ.static(TDataStd_Name, "Set")
    proto_labels: dict[str, TDF_Label] = {}

    def color_of(c):
        return Quantity_Color(c[0], c[1], c[2], Quantity_TOC_RGB)

    def build(node: Node) -> Optional[TDF_Label]:
        if node.is_part:
            if node.shape is None or node.shape.IsNull():
                return None
            key = node.prototype or node.uid
            lab = proto_labels.get(key)
            if lab is None:
                lab = stool.AddShape(node.shape, False, False)
                set_name(lab, TCollection_ExtendedString(node.name))
                if node.color is not None:
                    ctool.SetColor(lab, color_of(node.color), XCAFDoc_ColorSurf)
                proto_labels[key] = lab
            return lab
        asm = stool.NewShape()
        set_name(asm, TCollection_ExtendedString(node.name))
        for c in node.children:
            clab = build(c)
            if clab is None:
                continue
            comp = stool.AddComponent(asm, clab, TopLoc_Location(c.trsf))
            set_name(comp, TCollection_ExtendedString(c.name))
            if c.color is not None and c.is_part:
                try:
                    ctool.SetColor(comp, color_of(c.color), XCAFDoc_ColorSurf)
                except Exception:
                    pass
        return asm

    top = build(root)
    if top is not None and not root.is_part and root.trsf.Form() != 0:
        pass  # root location is applied by the components already
    stool.UpdateAssemblies()
    return doc


def _check_overwrite(path: str, source_path: str, allow_overwrite: bool):
    if source_path and os.path.exists(path) and os.path.exists(source_path):
        try:
            same = os.path.samefile(path, source_path)
        except OSError:
            same = os.path.abspath(path) == os.path.abspath(source_path)
        if same and not allow_overwrite:
            raise CadIOError("Refusing to overwrite the original file without explicit permission")


def export_step(model: Model, path: str, schema: str = "AP242", keep: Optional[set[str]] = None,
                allow_overwrite: bool = False, progress: Progress = None) -> str:
    _check_overwrite(path, model.source_path, allow_overwrite)
    root = _filter_tree(model.root, keep)
    if root is None:
        raise CadIOError("Nothing to export")
    if progress:
        progress(0.1, "Building XCAF document")
    doc = model_to_doc(root)
    _init_step_controller()
    writer = STEPCAFControl_Writer()  # created first: its init resets the statics
    occ.static(Interface_Static, "SetIVal")("write.step.schema", STEP_SCHEMAS.get(schema, 5))
    occ.static(Interface_Static, "SetCVal")("write.step.unit", "MM")
    try:
        occ.static(Interface_Static, "SetIVal")("write.step.assembly", 1)
    except Exception:
        pass
    writer.SetColorMode(True)
    writer.SetNameMode(True)
    writer.SetLayerMode(True)
    if progress:
        progress(0.4, "Transferring")
    if not writer.Transfer(doc, STEPControl_AsIs):
        raise CadIOError("STEP transfer failed")
    if progress:
        progress(0.8, "Writing file")
    if writer.Write(path) != IFSelect_RetDone:
        raise CadIOError(f"Cannot write {path}")
    if progress:
        progress(1.0, "Done")
    return path


def export_iges(model: Model, path: str, keep: Optional[set[str]] = None,
                allow_overwrite: bool = False, progress: Progress = None) -> str:
    from OCP.IGESCAFControl import IGESCAFControl_Writer
    _check_overwrite(path, model.source_path, allow_overwrite)
    root = _filter_tree(model.root, keep)
    if root is None:
        raise CadIOError("Nothing to export")
    doc = model_to_doc(root)
    occ.static(Interface_Static, "SetCVal")("write.iges.unit", "MM")
    occ.static(Interface_Static, "SetIVal")("write.iges.brep.mode", 1)
    w = IGESCAFControl_Writer()
    if not w.Transfer(doc):
        raise CadIOError("IGES transfer failed")
    if not w.Write(path):
        raise CadIOError(f"Cannot write {path}")
    return path


def _world_shapes(model: Model, keep: Optional[set[str]]):
    out = []
    for p in model.parts():
        if keep is None or p.uid in keep:
            out.append((p, p.world_shape()))
    return out


def export_brep(model: Model, path: str, keep: Optional[set[str]] = None,
                allow_overwrite: bool = False, progress: Progress = None) -> str:
    _check_overwrite(path, model.source_path, allow_overwrite)
    comp = occ.make_compound(s for _, s in _world_shapes(model, keep))
    if not occ.static(BRepTools, "Write")(comp, path):
        raise CadIOError(f"Cannot write {path}")
    return path


def _mesh(shape, lin_defl: float, ang_defl: float):
    BRepMesh_IncrementalMesh(shape, lin_defl, False, ang_defl, True)


def _auto_deflection(model: Model, keep) -> float:
    bb = occ.bbox(occ.make_compound(s for _, s in _world_shapes(model, keep)))
    if bb is None:
        return 0.1
    diag = sum(d * d for d in occ.bbox_dims(bb)) ** 0.5
    return max(diag * 5e-4, 1e-3)


def export_stl(model: Model, path: str, keep: Optional[set[str]] = None, ascii: bool = False,
               linear_deflection: float | None = None, angular_deflection: float = 0.3,
               allow_overwrite: bool = False, progress: Progress = None) -> str:
    from OCP.StlAPI import StlAPI_Writer
    _check_overwrite(path, model.source_path, allow_overwrite)
    ld = linear_deflection or _auto_deflection(model, keep)
    comp = occ.make_compound(s for _, s in _world_shapes(model, keep))
    _mesh(comp, ld, angular_deflection)
    w = StlAPI_Writer()
    w.ASCIIMode = ascii
    if not w.Write(comp, path):
        raise CadIOError(f"Cannot write {path}")
    return path


def triangulate(shape, lin_defl: float = 0.1, ang_defl: float = 0.3):
    """Return (vertices Nx3 list, triangles Mx3 list) in world coordinates."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_REVERSED
    _mesh(shape, lin_defl, ang_defl)
    verts: list = []
    tris: list = []
    from OCP.TopAbs import TopAbs_FACE
    for f in occ.explore(shape, TopAbs_FACE, unique=False):
        loc = TopLoc_Location()
        tri = occ.static(BRep_Tool, "Triangulation")(f, loc)
        if tri is None:
            continue
        tr = loc.Transformation()
        base = len(verts)
        for i in range(1, tri.NbNodes() + 1):
            p = tri.Node(i).Transformed(tr)
            verts.append((p.X(), p.Y(), p.Z()))
        rev = f.Orientation() == TopAbs_REVERSED
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(i).Get()
            if rev:
                b, c = c, b
            tris.append((base + a - 1, base + b - 1, base + c - 1))
    return verts, tris


def export_obj(model: Model, path: str, keep: Optional[set[str]] = None,
               linear_deflection: float | None = None, angular_deflection: float = 0.3,
               allow_overwrite: bool = False, progress: Progress = None) -> str:
    """Wavefront OBJ with one object per component and an MTL file for colours."""
    _check_overwrite(path, model.source_path, allow_overwrite)
    ld = linear_deflection or _auto_deflection(model, keep)
    mtl_path = os.path.splitext(path)[0] + ".mtl"
    items = _world_shapes(model, keep)
    offset = 1
    with open(path, "w", encoding="utf-8") as fo, open(mtl_path, "w", encoding="utf-8") as fm:
        fo.write("# Exported by STEP Simplifier - Roany Romano\n")
        fo.write(f"mtllib {os.path.basename(mtl_path)}\n")
        for k, (node, shape) in enumerate(items):
            if progress:
                progress(k / max(1, len(items)), node.name)
            verts, tris = triangulate(shape, ld, angular_deflection)
            safe = re.sub(r"\s+", "_", node.name) or f"part{k}"
            col = node.color or (0.7, 0.7, 0.7)
            fm.write(f"newmtl m{k}\nKd {col[0]:.4f} {col[1]:.4f} {col[2]:.4f}\n\n")
            fo.write(f"o {safe}\nusemtl m{k}\n")
            for v in verts:
                fo.write(f"v {v[0]:.6f} {v[1]:.6f} {v[2]:.6f}\n")
            for t in tris:
                fo.write(f"f {t[0] + offset} {t[1] + offset} {t[2] + offset}\n")
            offset += len(verts)
    return path


def export_model(model: Model, path: str, fmt: str, keep: Optional[set[str]] = None,
                 allow_overwrite: bool = False, progress: Progress = None, **kw) -> str:
    fmt_u = fmt.upper()
    if fmt_u.startswith("STEP") or fmt_u == "STP":
        schema = fmt_u.split()[-1] if " " in fmt_u else "AP242"
        return export_step(model, path, schema, keep, allow_overwrite, progress)
    if fmt_u == "IGES":
        return export_iges(model, path, keep, allow_overwrite, progress)
    if fmt_u == "BREP":
        return export_brep(model, path, keep, allow_overwrite, progress)
    if fmt_u == "STL":
        return export_stl(model, path, keep, allow_overwrite=allow_overwrite, progress=progress, **kw)
    if fmt_u == "OBJ":
        return export_obj(model, path, keep, allow_overwrite=allow_overwrite, progress=progress, **kw)
    raise CadIOError(f"Unknown export format {fmt}")


def export_shape(shape, path: str, fmt: str = "STEP AP242", name: str = "Shape") -> str:
    """Export a stand-alone shape (e.g. an extracted fluid domain)."""
    root = Node(name, kind="assembly")
    for i, s in enumerate(occ.solids(shape) or [shape], 1):
        root.add(Node(f"{name}_{i}", shape=s, prototype=f"{name}{i}"))
    return export_model(Model(root), path, fmt)
