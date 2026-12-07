"""In-memory assembly model.

The model is a tree of :class:`Node` objects. Leaf nodes (``kind == "part"``)
hold a B-Rep shape expressed in the *part local frame*; every node carries the
location relative to its parent, so the world placement of a part is the
product of the locations on its path. Shapes are OCCT handles: copying the tree
is cheap (geometry is shared, never mutated in place), which is what makes
snapshot-based Undo/Redo affordable for large assemblies.
"""
from __future__ import annotations

import itertools
import uuid
from dataclasses import dataclass, field
from typing import Callable, Iterator, Optional

from OCP.TopoDS import TopoDS_Shape
from OCP.gp import gp_Trsf

from . import occ

_counter = itertools.count(1)


def new_uid() -> str:
    return f"n{next(_counter)}_{uuid.uuid4().hex[:6]}"


@dataclass
class Node:
    name: str
    kind: str = "part"                     # "assembly" | "part"
    shape: Optional[TopoDS_Shape] = None   # part-local geometry (parts only)
    trsf: gp_Trsf = field(default_factory=gp_Trsf)  # relative to parent
    color: Optional[tuple[float, float, float]] = None
    children: list["Node"] = field(default_factory=list)
    uid: str = field(default_factory=new_uid)
    prototype: str = ""                    # shared id for instances of the same part
    metadata: dict = field(default_factory=dict)
    protected: bool = False
    hidden: bool = False
    status: str = "original"               # original | modified | replaced | candidate
    parent: Optional["Node"] = field(default=None, repr=False, compare=False)
    _props: Optional[dict] = field(default=None, repr=False, compare=False)

    # ------------------------------------------------------------------ tree
    @property
    def is_part(self) -> bool:
        return self.kind == "part"

    def add(self, child: "Node") -> "Node":
        child.parent = self
        self.children.append(child)
        return child

    def remove_child(self, child: "Node") -> None:
        self.children = [c for c in self.children if c is not child]
        child.parent = None

    def walk(self) -> Iterator["Node"]:
        yield self
        for c in self.children:
            yield from c.walk()

    def parts(self) -> Iterator["Node"]:
        for n in self.walk():
            if n.is_part and n.shape is not None:
                yield n

    def path(self) -> str:
        names = []
        n: Optional[Node] = self
        while n is not None:
            names.append(n.name)
            n = n.parent
        return "/".join(reversed(names))

    def depth(self) -> int:
        d, n = 0, self.parent
        while n is not None:
            d, n = d + 1, n.parent
        return d

    def world_trsf(self) -> gp_Trsf:
        chain = []
        n: Optional[Node] = self
        while n is not None:
            chain.append(n.trsf)
            n = n.parent
        t = gp_Trsf()
        for tr in reversed(chain):
            t = t.Multiplied(tr)
        return t

    def world_shape(self) -> Optional[TopoDS_Shape]:
        if self.shape is None:
            return None
        return occ.located(self.shape, self.world_trsf())

    def is_effectively_protected(self) -> bool:
        n: Optional[Node] = self
        while n is not None:
            if n.protected:
                return True
            n = n.parent
        return False

    def is_effectively_hidden(self) -> bool:
        n: Optional[Node] = self
        while n is not None:
            if n.hidden:
                return True
            n = n.parent
        return False

    # ------------------------------------------------------------ geometry
    def set_shape(self, shape: TopoDS_Shape, status: str = "modified") -> None:
        self.shape = shape
        self._props = None
        self.status = status
        # A modified instance is no longer identical to its siblings.
        if status in ("modified", "replaced"):
            self.prototype = self.prototype + "~" + self.uid if self.prototype else self.uid

    def props(self) -> dict:
        """Cached mass/size properties of the part (local frame)."""
        if self._props is None:
            from .properties import compute_properties
            self._props = compute_properties(self.shape) if self.shape is not None else {}
        return self._props

    # --------------------------------------------------------------- cloning
    def clone(self, parent: Optional["Node"] = None) -> "Node":
        n = Node(name=self.name, kind=self.kind, shape=self.shape, trsf=self.trsf.Multiplied(gp_Trsf()),
                 color=self.color, uid=self.uid, prototype=self.prototype,
                 metadata=dict(self.metadata), protected=self.protected, hidden=self.hidden,
                 status=self.status)
        n._props = self._props
        n.parent = parent
        n.children = [c.clone(n) for c in self.children]
        return n


class Model:
    """Container of the assembly tree plus document-level information."""

    def __init__(self, root: Optional[Node] = None, source_path: str = "", units: str = "mm",
                 metadata: Optional[dict] = None):
        self.root = root or Node("Model", kind="assembly")
        self.source_path = source_path
        self.units = units
        self.metadata = metadata or {}
        self._index: dict = {}

    def clone(self) -> "Model":
        return Model(self.root.clone(), self.source_path, self.units, dict(self.metadata))

    # ----------------------------------------------------------------- query
    def nodes(self) -> Iterator[Node]:
        return self.root.walk()

    def parts(self) -> list[Node]:
        return list(self.root.parts())

    def find(self, uid: str) -> Optional[Node]:
        """Node by uid (cached index, rebuilt when the tree changed)."""
        n = self._index.get(uid)
        if n is not None and self._attached(n):
            return n
        self._index = {x.uid: x for x in self.root.walk()}
        return self._index.get(uid)

    def _attached(self, n: Node) -> bool:
        while n.parent is not None:
            if n not in n.parent.children:
                return False
            n = n.parent
        return n is self.root

    def index(self) -> dict[str, Node]:
        return {n.uid: n for n in self.root.walk()}

    def select(self, pred: Callable[[Node], bool]) -> list[Node]:
        return [n for n in self.root.walk() if pred(n)]

    # ---------------------------------------------------------------- update
    def remove(self, uid: str, force: bool = False) -> bool:
        n = self.find(uid)
        if n is None or n.parent is None:
            return False
        if n.is_effectively_protected() and not force:
            return False
        n.parent.remove_child(n)
        self._prune_empty(n.parent)
        return True

    def _prune_empty(self, n: Optional[Node]) -> None:
        while n is not None and n.parent is not None and n.kind == "assembly" and not n.children:
            p = n.parent
            p.remove_child(n)
            n = p

    def world_compound(self, include_hidden: bool = True):
        shapes = [p.world_shape() for p in self.parts()
                  if include_hidden or not p.is_effectively_hidden()]
        return occ.make_compound(shapes)

    def assembly_volume(self, node: Node) -> float:
        return sum(p.props().get("volume", 0.0) for p in node.parts())

    def same_part_number(self, uid: str) -> list[Node]:
        ref = self.find(uid)
        if ref is None:
            return []
        pn = ref.metadata.get("part_number") or ref.name
        return [p for p in self.root.walk() if p.kind == ref.kind and
                ((ref.prototype and p.prototype == ref.prototype) or
                 (p.metadata.get("part_number") or p.name) == pn)]

    def counts(self) -> dict:
        parts = self.parts()
        nf = ne = ns = 0
        for p in parts:
            pr = p.props()
            nf += pr.get("faces", 0)
            ne += pr.get("edges", 0)
            ns += pr.get("solids", 0)
        return {"components": len(parts), "faces": nf, "edges": ne, "solids": ns,
                "volume": sum(p.props().get("volume", 0.0) for p in parts),
                "area": sum(p.props().get("area", 0.0) for p in parts)}
