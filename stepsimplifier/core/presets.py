"""Simplification presets (fully editable by the user and stored as JSON)."""
from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

from .fasteners import CATEGORIES
from .holes import HOLE_TYPES

PRESET_NAMES = ["manual", "light", "medium", "aggressive", "thermal", "cfd_internal",
                "cfd_external", "fem", "emc", "custom"]

BASE: dict = {
    "fasteners": {"enabled": False, "categories": list(CATEGORIES), "use_names": True,
                  "use_geometry": True, "keywords": [], "max_size": 80.0,
                  "max_volume_fraction": 0.02, "min_confidence": 0.6, "heal_holes": True},
    "holes": {"enabled": False, "types": [t for t in HOLE_TYPES if t != "irregular"],
              "max_wall": 10.0, "max_size": 50.0,
              "min_diameter": 0.0, "max_diameter": 30.0, "min_depth": 0.0, "max_depth": 1000.0,
              "tolerance": 0.001, "assoc_distance": 1.0, "keep_vents": True,
              "keep_functional": True, "functional_min_diameter": 20.0, "method": "auto",
              "vent_min_count": 6, "vent_max_depth": 5.0},
    "defeature": {"kinds": [], "fillet_max_radius": 2.0, "chamfer_max_width": 1.5,
                  "small_face_max_area": 0.5, "feature_max_size": 8.0,
                  "feature_max_height": 3.0, "engraving_max_depth": 1.0,
                  "small_edge_max_length": 0.05, "max_volume_change": 0.05,
                  "unify_planar": False, "unify_cylindrical": False, "remove_duplicates": False,
                  "repair": False, "close_gaps": False, "gap_tolerance": 0.01,
                  "remove_small_edges": False, "protect_contact_faces": True},
    "size_filter": {"enabled": False, "combine": "OR",
                    "rules": [{"field": "volume", "op": "<", "value": 1.0, "enabled": True},
                              {"field": "max_size", "op": "<", "value": 2.0, "enabled": False}]},
    "primitives": {"enabled": False, "kind": "obb", "preserve_volume": False,
                   "preserve_area": False, "preserve_center": True, "electronics_only": True},
    "simulation": {"protect_heatsinks": False, "protect_fins": False, "protect_fans": False,
                   "protect_vents": False, "protect_tims": False, "protect_contacts": False,
                   "simplify_electronics": False, "interferences": False, "contacts": False,
                   "gaps": False, "contact_tolerance": 0.01, "gap_max": 1.0,
                   "fluid_internal": False, "fluid_external": False,
                   "margins": [0.5, 0.5, 0.5, 0.5, 0.5, 2.0]},
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


COSMETIC = ["fillet", "chamfer", "engraving", "text", "small_face"]

BUILTIN: dict[str, dict] = {
    "manual": {},
    "light": {
        "fasteners": {"enabled": True, "min_confidence": 0.85, "heal_holes": False},
        "defeature": {"kinds": ["engraving", "text", "small_face"], "repair": True},
    },
    "medium": {
        "fasteners": {"enabled": True, "min_confidence": 0.7},
        "holes": {"enabled": True, "max_diameter": 12.0},
        "defeature": {"kinds": COSMETIC + ["boss", "cavity"], "fillet_max_radius": 2.0,
                      "unify_planar": True, "repair": True, "remove_duplicates": True},
    },
    "aggressive": {
        "fasteners": {"enabled": True, "min_confidence": 0.55},
        "holes": {"enabled": True, "max_diameter": 30.0, "keep_vents": False,
                  "types": list(HOLE_TYPES)},
        "defeature": {"kinds": COSMETIC + ["boss", "cavity", "groove", "thread"],
                      "fillet_max_radius": 5.0, "chamfer_max_width": 3.0,
                      "feature_max_size": 15.0, "unify_planar": True, "unify_cylindrical": True,
                      "remove_duplicates": True, "repair": True, "close_gaps": True,
                      "remove_small_edges": True, "max_volume_change": 0.1},
        "size_filter": {"enabled": True},
        "primitives": {"enabled": True, "electronics_only": True},
    },
    "thermal": {
        "fasteners": {"enabled": True, "min_confidence": 0.7},
        "holes": {"enabled": True, "max_diameter": 12.0, "keep_vents": True},
        "defeature": {"kinds": COSMETIC, "fillet_max_radius": 2.0, "unify_planar": True,
                      "repair": True, "protect_contact_faces": True},
        "primitives": {"enabled": True, "kind": "obb", "preserve_volume": True,
                       "electronics_only": True},
        "simulation": {"protect_heatsinks": True, "protect_fins": True, "protect_fans": True,
                       "protect_vents": True, "protect_tims": True, "protect_contacts": True,
                       "simplify_electronics": True, "interferences": True, "contacts": True,
                       "gaps": True},
    },
    "cfd_internal": {
        "fasteners": {"enabled": True, "min_confidence": 0.65},
        "holes": {"enabled": True, "max_diameter": 10.0, "keep_vents": True,
                  "keep_functional": True},
        "defeature": {"kinds": COSMETIC + ["boss", "cavity"], "fillet_max_radius": 3.0,
                      "unify_planar": True, "repair": True, "close_gaps": True},
        "primitives": {"enabled": True, "kind": "obb", "electronics_only": True},
        "simulation": {"protect_heatsinks": True, "protect_fins": True, "protect_fans": True,
                       "protect_vents": True, "simplify_electronics": True,
                       "interferences": True, "gaps": True, "fluid_internal": True},
    },
    "cfd_external": {
        "fasteners": {"enabled": True, "min_confidence": 0.6},
        "holes": {"enabled": True, "max_diameter": 30.0, "keep_vents": False,
                  "types": list(HOLE_TYPES)},
        "defeature": {"kinds": COSMETIC + ["boss", "cavity", "groove"], "fillet_max_radius": 3.0,
                      "unify_planar": True, "unify_cylindrical": True, "repair": True,
                      "close_gaps": True},
        "size_filter": {"enabled": True},
        "simulation": {"protect_fans": True, "interferences": True, "fluid_external": True},
    },
    "fem": {
        "fasteners": {"enabled": True, "min_confidence": 0.7},
        "holes": {"enabled": True, "max_diameter": 8.0, "keep_functional": True},
        "defeature": {"kinds": ["fillet", "chamfer", "engraving", "text", "small_face"],
                      "fillet_max_radius": 1.0, "chamfer_max_width": 1.0, "repair": True,
                      "remove_small_edges": True, "unify_planar": True,
                      "max_volume_change": 0.02},
        "simulation": {"interferences": True, "contacts": True},
    },
    "emc": {
        "fasteners": {"enabled": True, "min_confidence": 0.8, "heal_holes": False},
        "holes": {"enabled": False},
        "defeature": {"kinds": ["fillet", "chamfer", "engraving", "text"],
                      "fillet_max_radius": 1.0, "repair": True},
        "primitives": {"enabled": True, "electronics_only": True},
        "simulation": {"protect_vents": True, "gaps": True, "contacts": True},
    },
    "custom": {},
}


def preset(name: str) -> dict:
    return _merge(BASE, BUILTIN.get(name, {}))


def config_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home()))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    d = base / "STEPSimplifier"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_user_presets() -> dict:
    p = config_dir() / "presets.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_user_preset(name: str, settings: dict) -> None:
    data = load_user_presets()
    data[name] = settings
    (config_dir() / "presets.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


def all_presets() -> dict:
    out = {n: preset(n) for n in PRESET_NAMES}
    for k, v in load_user_presets().items():
        out[k] = _merge(BASE, v)
    return out
