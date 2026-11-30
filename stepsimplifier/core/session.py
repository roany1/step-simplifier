"""Editing session: current model, original model, Undo/Redo, statistics and
all model-changing operations.

Every operation runs on a *clone* of the current model; the clone becomes the
new state only when the operation finishes. Parts whose geometry changed are
validated and, if they are not valid solids anymore, their original geometry
is restored automatically (automatic rollback).
"""
from __future__ import annotations

import fnmatch
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from . import occ
from .model import Model
from .validation import is_acceptable

Progress = Optional[Callable[[float, str], None]]


@dataclass
class OpResult:
    label: str
    stats: dict = field(default_factory=dict)
    messages: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    rolled_back: list[str] = field(default_factory=list)
    duration: float = 0.0
    changed: bool = True
    extra: dict = field(default_factory=dict)


@dataclass
class HistoryEntry:
    label: str
    model: Model
    result: Optional[OpResult] = None
    timestamp: float = field(default_factory=time.time)


STAT_KEYS = ["components_removed", "holes_closed", "holes_failed", "features_removed",
             "features_failed", "primitives_replaced", "faces_unified", "duplicates_removed",
             "parts_repaired", "parts_merged", "parts_split", "domains_created", "rollbacks"]


class Session:
    def __init__(self, model: Model, max_undo: int = 50):
        self.original = model.clone()
        self.model = model
        self.undo_stack: list[HistoryEntry] = []
        self.redo_stack: list[HistoryEntry] = []
        self.log: list[OpResult] = []
        self.max_undo = max_undo
        self.processing_time = 0.0
        self.auto_rollback = True
        self.original_counts = self.original.counts()

    # ------------------------------------------------------------ history
    def can_undo(self) -> bool:
        return bool(self.undo_stack)

    def can_redo(self) -> bool:
        return bool(self.redo_stack)

    def undo(self) -> Optional[str]:
        if not self.undo_stack:
            return None
        e = self.undo_stack.pop()
        self.redo_stack.append(HistoryEntry(e.label, self.model, e.result))
        self.model = e.model
        if e.result is not None and e.result in self.log:
            self.log.remove(e.result)
        return e.label

    def redo(self) -> Optional[str]:
        if not self.redo_stack:
            return None
        e = self.redo_stack.pop()
        self.undo_stack.append(HistoryEntry(e.label, self.model, e.result))
        self.model = e.model
        if e.result is not None:
            self.log.append(e.result)
        return e.label

    def history_labels(self) -> list[str]:
        return [e.label for e in self.undo_stack]

    # ---------------------------------------------------------------- run
    def run(self, label: str, func: Callable[[Model], OpResult], validate: bool = True) -> OpResult:
        """Run ``func`` on a clone of the model and commit the result."""
        t0 = time.time()
        work = self.model.clone()
        before = {p.uid: p.shape for p in self.model.parts()}
        res = func(work)
        res.label = res.label or label
        if validate and self.auto_rollback:
            for p in work.parts():
                old = before.get(p.uid)
                if old is None or p.shape is None or p.shape.IsSame(old):
                    continue
                ok, why = is_acceptable(p.shape, old)
                if not ok:
                    p.shape = old
                    p._props = None
                    p.status = "original" if p.status != "replaced" else p.status
                    res.rolled_back.append(f"{p.name}: {why}")
            if res.rolled_back:
                res.stats["rollbacks"] = res.stats.get("rollbacks", 0) + len(res.rolled_back)
        res.duration = time.time() - t0
        self.processing_time += res.duration
        if res.changed:
            self.undo_stack.append(HistoryEntry(label, self.model, res))
            if len(self.undo_stack) > self.max_undo:
                self.undo_stack.pop(0)
            self.redo_stack.clear()
            self.model = work
            self.log.append(res)
        return res

    def removed_fastener_axes(self) -> list[dict]:
        """World axes of the fasteners removed so far (for hole association)."""
        out = []
        for r in self.log:
            out += r.extra.get("fastener_axes", [])
        return out

    def totals(self) -> dict:
        t = {k: 0 for k in STAT_KEYS}
        for r in self.log:
            for k, v in r.stats.items():
                if isinstance(v, (int, float)):
                    t[k] = t.get(k, 0) + v
        return t


# ====================================================================== ops
# Each op_* returns a function Model -> OpResult, to be passed to Session.run.

def _remove(model: Model, uids: Iterable[str], force: bool = False) -> tuple[int, list[str]]:
    n, skipped = 0, []
    for u in list(uids):
        node = model.find(u)
        if node is None:
            continue
        if node.is_effectively_protected() and not force:
            skipped.append(node.name)
            continue
        cnt = sum(1 for _ in node.parts())
        if model.remove(u, force=force):
            n += cnt
    return n, skipped


def op_remove(uids: Iterable[str], label: str = "Remove components"):
    uids = list(uids)

    def f(m: Model) -> OpResult:
        n, skipped = _remove(m, uids)
        r = OpResult(label, {"components_removed": n})
        if skipped:
            r.warnings.append("protected, not removed: " + ", ".join(skipped))
        r.changed = n > 0
        return r
    return f


def identical_uids(model: Model, uid: str, geometric: bool = True) -> list[str]:
    ref = model.find(uid)
    if ref is None or not ref.is_part:
        return []
    out = []
    sig = ref.props().get("signature") if geometric else None
    for p in model.parts():
        if (ref.prototype and p.prototype == ref.prototype) or \
                (sig is not None and p.props().get("signature") == sig):
            out.append(p.uid)
    return out


def same_group_uids(model: Model, uid: str) -> list[str]:
    n = model.find(uid)
    if n is None or n.parent is None:
        return []
    return [p.uid for p in n.parent.parts()]


def name_match_uids(model: Model, pattern: str, mode: str = "contains",
                    case: bool = False) -> list[str]:
    out = []
    flags = 0 if case else re.IGNORECASE
    for p in model.parts():
        name = p.name if case else p.name.lower()
        pat = pattern if case else pattern.lower()
        if mode == "regex":
            ok = re.search(pattern, p.name, flags) is not None
        elif mode == "wildcard":
            ok = fnmatch.fnmatch(name, pat)
        elif mode == "exact":
            ok = name == pat
        else:
            ok = pat in name
        if ok:
            out.append(p.uid)
    return out


def region_uids(model: Model, box: tuple, fully_inside: bool = True) -> list[str]:
    out = []
    for p in model.parts():
        bb = occ.bbox(p.world_shape())
        if bb is None:
            continue
        if fully_inside:
            ok = all(bb[i] >= box[i] for i in range(3)) and all(bb[i + 3] <= box[i + 3] for i in range(3))
        else:
            c = [(bb[i] + bb[i + 3]) / 2 for i in range(3)]
            ok = all(box[i] <= c[i] <= box[i + 3] for i in range(3))
        if ok:
            out.append(p.uid)
    return out


def hidden_uids(model: Model) -> list[str]:
    return [p.uid for p in model.parts() if p.is_effectively_hidden()]


def op_keep_only(uids: Iterable[str]):
    keep = set(uids)

    def f(m: Model) -> OpResult:
        # keep also every part below a kept assembly
        kept = set()
        for u in keep:
            n = m.find(u)
            if n is not None:
                kept |= {p.uid for p in n.parts()}
        rm = [p.uid for p in m.parts() if p.uid not in kept]
        n, skipped = _remove(m, rm)
        r = OpResult("Keep only selected", {"components_removed": n})
        if skipped:
            r.warnings.append("protected, kept: " + ", ".join(skipped))
        r.changed = n > 0
        return r
    return f


def op_protect(uids: Iterable[str], value: bool = True):
    uids = list(uids)

    def f(m: Model) -> OpResult:
        for u in uids:
            n = m.find(u)
            if n is not None:
                n.protected = value
        return OpResult("Protect" if value else "Unprotect", {})
    return f


def op_set_hidden(uids: Iterable[str], value: bool):
    uids = list(uids)

    def f(m: Model) -> OpResult:
        for u in uids:
            n = m.find(u)
            if n is not None:
                n.hidden = value
        return OpResult("Hide" if value else "Show", {})
    return f


def op_rename(uid: str, name: str):
    def f(m: Model) -> OpResult:
        n = m.find(uid)
        if n is not None:
            n.name = name
        return OpResult(f"Rename to {name}", {})
    return f


# ------------------------------------------------------- fasteners + holes

def op_remove_fasteners(fastener_uids: Iterable[str], heal_holes: bool = False,
                        hole_filter=None, assoc_distance: float = 1.0, method: str = "auto",
                        progress: Progress = None, categories: Optional[dict] = None):
    """Remove fasteners; optionally close the holes they occupied."""
    from . import holes as H
    from .fasteners import fastener_world_axis
    fastener_uids = list(fastener_uids)

    def f(m: Model) -> OpResult:
        r = OpResult("Remove fasteners")
        axes = []
        for u in fastener_uids:
            node = m.find(u)
            if node is None or node.is_effectively_protected():
                continue
            try:
                a = fastener_world_axis(m, u)
            except Exception:
                a = None
            if a:
                a["uid"] = u
                a["name"] = node.name
                a["category"] = (categories or {}).get(u, "generic")
                axes.append(a)
        r.extra["fastener_axes"] = axes
        n, skipped = _remove(m, fastener_uids)
        r.stats["components_removed"] = n
        if skipped:
            r.warnings.append("protected, not removed: " + ", ".join(skipped))
        if heal_holes and axes:
            if progress:
                progress(0.3, "Associating holes")
            hs = H.associate(m, axes, assoc_distance)
            if hole_filter is not None:
                hs = [h for h in hs if hole_filter.accepts(h)]
            sub = _heal(m, hs, method, progress)
            for k, v in sub.stats.items():
                r.stats[k] = r.stats.get(k, 0) + v
            r.messages += sub.messages
            r.warnings += sub.warnings
        return r
    return f


def _heal(m: Model, hs, method: str, progress: Progress = None) -> OpResult:
    from . import holes as H
    r = OpResult("Close holes", {"holes_closed": 0, "holes_failed": 0})
    by_part: dict[str, list] = {}
    for h in hs:
        by_part.setdefault(h.part_uid, []).append(h)
    for k, (uid, lst) in enumerate(by_part.items()):
        node = m.find(uid)
        if node is None or node.shape is None:
            continue
        if node.is_effectively_protected():
            r.warnings.append(f"{node.name}: protected, holes kept")
            continue
        if progress:
            progress(0.3 + 0.7 * k / max(1, len(by_part)), node.name)
        new, results = H.heal_shape(node.shape, lst, method)
        okc = sum(1 for x in results if x.ok)
        if okc:
            node.set_shape(new)
        r.stats["holes_closed"] += okc
        r.stats["holes_failed"] += len(results) - okc
        for x in results:
            if not x.ok:
                r.warnings.append(f"{node.name} {x.hole_id.split(':')[-1]}: {x.message}"
                                  " - original geometry kept")
        if okc:
            r.messages.append(f"{node.name}: {okc} hole(s) closed")
    return r


def op_heal_holes(holes_list, method: str = "auto", progress: Progress = None):
    hs = list(holes_list)

    def f(m: Model) -> OpResult:
        res = _heal(m, hs, method, progress)
        res.label = "Hole healing"
        res.changed = res.stats.get("holes_closed", 0) > 0
        return res
    return f


# -------------------------------------------------------------- defeature

def op_remove_features(features, max_rel_volume: float = 0.05, progress: Progress = None):
    from .defeaturing import remove_features
    feats = list(features)

    def f(m: Model) -> OpResult:
        r = OpResult("Geometry simplification", {"features_removed": 0, "features_failed": 0})
        by_part: dict[str, list] = {}
        for ft in feats:
            by_part.setdefault(ft.part_uid, []).append(ft)
        for k, (uid, lst) in enumerate(by_part.items()):
            node = m.find(uid)
            if node is None or node.is_effectively_protected():
                continue
            if progress:
                progress(k / max(1, len(by_part)), node.name)
            nf0 = len(occ.faces(node.shape))
            new, results = remove_features(node.shape, lst, max_rel_volume)
            okc = sum(1 for x in results if x.ok)
            if okc:
                node.set_shape(new)
                r.messages.append(f"{node.name}: {okc} feature(s), faces {nf0} -> "
                                  f"{len(occ.faces(new))}")
            r.stats["features_removed"] += okc
            r.stats["features_failed"] += len(results) - okc
            for x in results:
                if not x.ok:
                    r.warnings.append(f"{node.name} {x.feature_id.split(':')[-1]}: {x.message}")
        r.changed = r.stats["features_removed"] > 0
        return r
    return f


def op_shape_tool(uids: Iterable[str], label: str, func: Callable, stat: str,
                  progress: Progress = None):
    """Apply a shape -> shape function to the selected parts."""
    uids = list(uids)

    def f(m: Model) -> OpResult:
        r = OpResult(label, {stat: 0})
        for k, u in enumerate(uids):
            node = m.find(u)
            if node is None or node.shape is None or node.is_effectively_protected():
                continue
            if progress:
                progress(k / max(1, len(uids)), node.name)
            try:
                nf0 = len(occ.faces(node.shape))
                new = func(node.shape)
            except Exception as exc:
                r.warnings.append(f"{node.name}: {exc}")
                continue
            if new is None or new.IsNull() or new.IsSame(node.shape):
                continue
            nf1 = len(occ.faces(new))
            node.set_shape(new)
            r.stats[stat] += (nf0 - nf1) if stat == "faces_unified" else 1
            r.messages.append(f"{node.name}: faces {nf0} -> {nf1}")
        return r
    return f


def op_remove_duplicates(tol: float = 1e-3):
    from .defeaturing import find_duplicates

    def f(m: Model) -> OpResult:
        groups = find_duplicates(m, tol)
        rm = [n.uid for g in groups for n in g[1:]]
        n, skipped = _remove(m, rm)
        r = OpResult("Remove duplicates", {"duplicates_removed": n, "components_removed": n})
        r.changed = n > 0
        return r
    return f


# ------------------------------------------------------------- primitives

def op_replace_primitives(uids: Iterable[str], options):
    from .primitives import replace_with_primitive
    uids = list(uids)

    def f(m: Model) -> OpResult:
        r = OpResult("Replace with primitives", {"primitives_replaced": 0})
        for u in uids:
            node = m.find(u)
            if node is None or not node.is_part or node.is_effectively_protected():
                continue
            try:
                info = replace_with_primitive(node, options)
            except Exception as exc:
                r.warnings.append(f"{node.name}: {exc}")
                continue
            r.stats["primitives_replaced"] += 1
            b, a = info["before"], info["after"]
            r.messages.append(f"{node.name}: V {b['volume']:.1f} -> {a['volume']:.1f} mm3, "
                              f"A {b['area']:.1f} -> {a['area']:.1f} mm2")
        r.changed = r.stats["primitives_replaced"] > 0
        return r
    return f


# ------------------------------------------------------------- simulation

def op_merge(uids: Iterable[str], name: str = "Merged"):
    from .simulation import merge_parts
    uids = list(uids)

    def f(m: Model) -> OpResult:
        n = merge_parts(m, uids, name)
        r = OpResult("Merge bodies", {"parts_merged": len(uids) if n else 0})
        r.changed = n is not None
        if n is None:
            r.warnings.append("merge failed or fewer than two parts")
        return r
    return f


def op_split(uids: Iterable[str]):
    from .simulation import split_part
    uids = list(uids)

    def f(m: Model) -> OpResult:
        c = 0
        for u in uids:
            c += len(split_part(m, u))
        r = OpResult("Split bodies", {"parts_split": c})
        r.changed = c > 0
        return r
    return f


def op_add_domains(shapes: list, name: str):
    from .simulation import add_domain_nodes

    def f(m: Model) -> OpResult:
        add_domain_nodes(m, shapes, name)
        return OpResult(f"Add {name}", {"domains_created": len(shapes)})
    return f
