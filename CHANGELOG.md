# Changelog

## 1.1.1 — 2026-12-07
- Holes, openings, fillets and chamfers are now recognised on files whose faces are
  exported as B-spline / revolution surfaces (canonical recognition of planes, cylinders,
  cones, spheres and tori within 0.0001 mm; lines and arcs recognised on free-form edges).
  Before, such files showed no holes at all.
- Precise volume (adaptive integration) in properties and in the healing checks; exact
  bounding box in the wall-thickness check (no false rejections on B-spline parts).
- New selection mode "Holes / openings": a click on a hole wall highlights the whole hole and
  lists it in Hole Healing; Ctrl+click adds more.
- Known: closing a hole on B-spline geometry takes about 1-2 s (about 0.05 s on analytic geometry).

## 1.1.0 — 2026-12-07
- Advanced Hole Healing for constant-profile openings: rectangular, square, elliptical, slot,
  Single-D, Double-D, D-SUB, anti-rotation (keyed), mixed arc-segment and irregular openings,
  through or blind; the profile is classified from the contour (arcs on the same circle and
  collinear segments merged, B-spline ellipses recognised by conic fitting).
- Openings are closed by face removal or by an exact extrusion of the contour: the added volume
  equals profile area × wall thickness and the part envelope is checked (wall thickness kept).
- New limits: max wall thickness and max opening size; ventilation arrays stay open.
- Close all openings of a selected face, or only the openings picked in 3D (face, contour or edge);
  new "Contours" selection mode.
- Concave blends are no longer mistaken for holes (hole walls must close around their axis).
- Assembly tree: expand / collapse branch and whole tree, search by name or part number,
  recursive selection of children, sub-assembly volumes, part number and quantity columns,
  select same part number; duplicate sibling names made unique on import (Name:1, Name:2).
- Bounding boxes no longer depend on the display tessellation (stable sizes and recognition).
- Faster node lookup for large assemblies (cached index).
- Demo model: rear connector panel with every opening type.

## 1.0.0 — 2026-11-30
First release by Roany Romano.
- STEP AP203/AP214/AP242, IGES, BREP import with assembly structure, names, colours, placements.
- Remove Fasteners (13 categories, name/standard/geometry recognition, AI plug-in hook).
- Automatic Hole Healing (defeaturing or volumetric filling, validation and rollback).
- Geometry Simplification (fillets, chamfers, grooves, engravings, text, threads, bosses, cavities, ribs, small faces/edges, unification, duplicates, repair, gaps).
- Size filters (AND/OR), primitive replacement, Simulation Preparation (protections, interferences, contacts, gaps, fluid domains, merge/split).
- Presets, Validate/Repair, before/after comparison, PDF/CSV/JSON/HTML reports.
- Export STEP AP203/AP214/AP242, IGES, BREP, STL, OBJ; projects (.ssproj); Undo/Redo.
- English/Italian UI, light/dark theme; Windows and macOS (Intel + Apple Silicon) builds via GitHub Actions.
