"""Selection of components by size with AND / OR combinations."""
from __future__ import annotations

from dataclasses import dataclass, field

from .model import Model, Node

FIELDS = {
    "volume": "mm³",
    "area": "mm²",
    "char_length": "mm",     # bounding-box diagonal
    "diameter": "mm",        # largest cylinder diameter, else middle OBB size
    "thickness": "mm",       # smallest OBB size
    "max_size": "mm",        # largest OBB size
    "volume_percent": "%",   # share of the total assembly volume
}
OPS = ["<", "<=", ">", ">=", "="]


@dataclass
class Rule:
    field: str
    op: str
    value: float
    enabled: bool = True

    def test(self, node: Node, total_volume: float) -> bool:
        v = value_of(node, self.field, total_volume)
        x = self.value
        if self.op == "<":
            return v < x
        if self.op == "<=":
            return v <= x
        if self.op == ">":
            return v > x
        if self.op == ">=":
            return v >= x
        return abs(v - x) <= 1e-6 * max(1.0, abs(x))


@dataclass
class SizeFilter:
    rules: list[Rule] = field(default_factory=list)
    combine: str = "AND"            # AND | OR

    def matches(self, node: Node, total_volume: float) -> bool:
        active = [r for r in self.rules if r.enabled]
        if not active:
            return False
        res = [r.test(node, total_volume) for r in active]
        return all(res) if self.combine.upper() == "AND" else any(res)

    def to_dict(self) -> dict:
        return {"combine": self.combine, "rules": [r.__dict__ for r in self.rules]}

    @classmethod
    def from_dict(cls, d: dict) -> "SizeFilter":
        return cls([Rule(**r) for r in d.get("rules", [])], d.get("combine", "AND"))


def value_of(node: Node, fld: str, total_volume: float) -> float:
    p = node.props()
    if fld == "volume_percent":
        return 100.0 * p.get("volume", 0.0) / total_volume if total_volume > 0 else 0.0
    if fld == "max_size":
        od = p.get("obb_dims") or [0.0]
        return od[0]
    return float(p.get(fld, 0.0))


def select(model: Model, flt: SizeFilter, exclude_protected: bool = True) -> list[Node]:
    parts = model.parts()
    total = sum(p.props().get("volume", 0.0) for p in parts)
    return [p for p in parts
            if not (exclude_protected and p.is_effectively_protected()) and flt.matches(p, total)]
