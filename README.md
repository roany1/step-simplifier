# STEP Simplifier & Defeaturing Tool

**Author: Roany Romano** · MIT License · [Versione italiana](README.it.md)

Desktop application (Windows 11, macOS Intel, macOS Apple Silicon, Linux) that
imports STEP / IGES / BREP assemblies, simplifies them on the **real B-Rep
geometry** (Open CASCADE kernel) and exports clean models ready for **thermal,
CFD, FEM and EMC** simulation in other programs.

Typical workflow: remove screws, nuts and washers → close the holes they leave
→ remove fillets, chamfers, engravings and text → replace PCBs and components
with equivalent blocks → extract the fluid domain → export a new STEP. The
original file is never modified: every change is made on an in-memory copy,
is undoable, and is validated before it is accepted.

📘 **[User manual (Italian)](docs/MANUALE.md)**

![Screenshot](docs/screenshot_en.png)

## Features

Status legend: ✅ implemented and covered by tests · ⚠️ implemented with a limit stated below.

| Area | What it does | Status |
|---|---|---|
| Import | STEP AP203 / AP214 / AP242, .stp, BREP, IGES; assemblies, sub-assemblies, instances, names, part numbers, colours, placements, header metadata (schema, originating system, file units); duplicate names made unique; multi-body parts split into bodies | ✅ |
| Assembly tree | expand / collapse branch or whole tree, search, recursive selection, sub-assembly volumes, part number and quantity, select same part number | ✅ |
| 3D viewer | rotate / pan / zoom, iso / top / bottom / front / back / left / right views, wireframe / shaded / shaded with edges, transparency, section plane with capping, axes, exploded view, single and multi selection of components, bodies, faces, edges, vertices; isolate / hide / show; colours for selected, candidate, modified, protected | ✅ |
| Measure | distance, diameter, radius, angle, length, area, volume | ✅ |
| Remove Fasteners | 13 independent categories + geometric threads; recognition by name, part number, ISO / DIN / UNI / EN / ASME standards, metric and imperial designations, size, volume, L/D ratio, cylindrical surfaces, symmetry, hex flats, bores; user keywords; candidate list with confidence, evidence and position before anything is removed | ✅ |
| Manual removal | selected, identical, same group, by name (contains / wildcard / regex), by volume, size, area, inside a region, hidden, keep only selected; **Protect Component** | ✅ |
| Automatic Hole Healing | holes of removed screws / bolts, through, blind, threaded, countersunk, counterbored, cylindrical, conical; **constant-profile openings: rectangular, square, elliptical, slot, Single-D, Double-D, D-SUB, anti-rotation, mixed arc-segment, irregular**; all openings of a selected face or only the picked ones; only checked holes, diameter range, max wall thickness, max opening size, keep vents, keep functional passages, protect holes; wall thickness preserved | ✅ |
| Geometry Simplification | fillets, chamfers, grooves, engravings, text and logos, threads, small bosses, small cavities, selected ribs, small edges, small faces, cosmetic details, coplanar-face unification, cylindrical-face unification, duplicates, surface repair, small gaps — each with thresholds and 3D preview | ✅ / ⚠️ |
| Size filters | volume, surface, characteristic length, diameter, thickness, % of total volume, combined with AND / OR | ✅ |
| Primitive replacement | box, cylinder, sphere, bounding box, oriented bounding box, volume-equivalent, surface-equivalent, custom box; preserve volume, surface, centre, position, envelope, mass (with user density) | ✅ |
| Simulation Preparation | protect heat sinks, fins, fans, vents, thermal interfaces, contact faces; simplify electronics; interferences, contacts, gaps; internal fluid volumes / cavities; external fluid domain with margins; close unwanted openings; merge and split solids | ✅ / ⚠️ |
| Presets | Manual, Light, Medium, Aggressive, Thermal, Internal CFD, External CFD, FEM Structural, EMC, Custom (saved as JSON) | ✅ |
| Quality control | BRepCheck validity, solids, open edges / shells, non-manifold edges, self-intersections (optional), tolerance gaps, negative volume, volume / area change; **Validate** and **Repair**; automatic rollback of invalid results | ✅ |
| Before / after | components, removed parts, closed holes, faces, edges, volume, area, file size, % simplification, time, residual errors; overlay of the original model | ✅ |
| Export | STEP AP203 / AP214 / AP242, BREP, IGES (exact B-Rep, hierarchy, names, colours, placements), STL, OBJ (+MTL); full model, selected parts, each part separately, original model, fluid domains; reports in PDF, CSV, JSON, HTML | ✅ |
| Projects | `.ssproj` file with current + original geometry, history and settings | ✅ |
| Other | Undo / Redo, background processing with progress bar, English and Italian UI, light and dark theme, fully offline, plug-in hook for AI/ML recognisers | ✅ |

### How hole healing works

1. Holes are recognised on the part B-Rep: seed = cylindrical face whose normal
   points to its axis; growth through coaxial cylinders / cones, counter-bore
   steps, blind bottoms and spline thread faces.
2. A removed fastener is associated with the holes whose axis is parallel and
   within the association distance, and whose axial extent overlaps it.
3. Closing:
   * **Remove faces + extend / intersect adjacent surfaces** — OCCT
     `BRepAlgoAPI_Defeaturing` deletes the hole faces and rebuilds the solid by
     extending the neighbouring (planar, cylindrical or curved) surfaces
     (methods 1, 2 and 3 of the specification);
   * **Volumetric filling** — a plug matching the hole envelope (or the
     extruded opening profile) is fused with a Boolean and coplanar faces are
     unified (method 4);
   * every result goes through `ShapeFix` (method 5) and is accepted only if it
     is a valid solid, the number of solids is unchanged and the volume grew by
     no more than the hole volume (method 6). Otherwise the original geometry is
     kept and the hole is reported.

Plate thicknesses and outer dimensions are not changed: only the hole volume is added.

## Install and run from source

Requires Python **3.11, 3.12 or 3.13** (64-bit). The `cadquery-ocp` wheels
contain Open CASCADE 8.0 for Windows x64, macOS x86_64, macOS arm64 and Linux.

```bash
git clone https://github.com/<your-user>/step-simplifier.git
cd step-simplifier
python -m venv .venv
# Windows:  .venv\Scripts\activate      macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
python -m stepsimplifier                 # or: python -m stepsimplifier model.step
```

*Help › Create demo model* writes a demo enclosure STEP (named and anonymous
fasteners, every hole type, fillets, chamfers, text, vents, PCB, heat sink, fan)
to try every function.

Command-line checks: `python -m stepsimplifier --version`, `python -m stepsimplifier --selftest`.

## Tests

```bash
pip install pytest
QT_QPA_PLATFORM=offscreen pytest -q        # Windows PowerShell: $env:QT_QPA_PLATFORM="offscreen"; pytest -q
```

41 tests cover import / export for all formats and STEP schemas, fastener
recognition, hole detection and healing (with the exact volume check), feature
removal, size filters, primitives, interferences / contacts, fluid domains,
Undo / Redo / automatic rollback, protection, projects, reports, presets,
translations and a GUI workflow in English and Italian.

## Build the executables

| Target | How |
|---|---|
| Windows 11 x64 | `packaging\build_windows.bat` → `dist\STEPSimplifier\STEPSimplifier.exe` and a zip; optional installer with Inno Setup (`packaging\installer.iss`) |
| macOS Apple Silicon | `bash packaging/build_macos.sh` on an M-series Mac → `dist/STEPSimplifier-macos-arm64.dmg` |
| macOS Intel | `bash packaging/build_macos.sh` on an Intel Mac → `dist/STEPSimplifier-macos-x86_64.dmg` |
| Linux x86_64 | `pyinstaller packaging/stepsimplifier.spec --noconfirm` → `dist/STEPSimplifier/STEPSimplifier` |
| All three automatically | push a tag `v1.0.0` to GitHub: `.github/workflows/build.yml` runs the tests, builds Windows (`windows-latest`), macOS Intel (`macos-15-intel`) and macOS Apple Silicon (`macos-15`), runs `--selftest` on each bundle and attaches zip / dmg files to the GitHub release |

The bundle is large (about 1 GB unpacked, mostly Open CASCADE and the VTK
libraries it links against). macOS builds are signed ad-hoc only: on first launch
right-click › Open, or run `xattr -dr com.apple.quarantine "/Applications/STEP Simplifier.app"`.
For public distribution sign and notarise with an Apple Developer ID.

## Publish on GitHub

```bash
cd step-simplifier
git remote add origin https://github.com/<your-user>/step-simplifier.git
git push -u origin main
git tag v1.0.0 && git push origin v1.0.0     # triggers the release builds
```

## Project structure

```
stepsimplifier/
  core/            geometry, no GUI dependency
    occ.py           OCP compatibility layer and topology helpers
    model.py         assembly tree (Node / Model)
    io_cad.py        STEP / IGES / BREP import; STEP / IGES / BREP / STL / OBJ export
    properties.py    volumes, areas, boxes, signatures, principal axes
    fasteners.py     fastener recognition (+ plug-in hook for AI recognisers)
    holes.py         hole recognition, association and healing
    defeaturing.py   fillets, chamfers, small features, text, threads, unification, duplicates
    size_filter.py   AND / OR size rules
    primitives.py    replacement with primitives
    simulation.py    interferences, contacts, gaps, fluid domains, protections, merge / split
    validation.py    quality checks
    repair.py        ShapeFix, sewing, gap closing
    session.py       operations, Undo / Redo, automatic rollback, statistics
    project.py       .ssproj files
    report.py        comparison and PDF / CSV / JSON / HTML reports
    presets.py       presets
  gui/             PySide6 interface (main window, OCC viewer, panels, dialogs, worker thread)
  i18n.py          English / Italian strings
  demo.py          procedural demo assembly
tests/             pytest suite
packaging/         PyInstaller spec, build scripts, Inno Setup installer
.github/workflows/ CI: tests + Windows / macOS Intel / macOS Apple Silicon builds
```

## Limitations (stated explicitly)

* **Kernel-limited operations.** Hole closing and feature removal rely on
  `BRepAlgoAPI_Defeaturing`, which works when the adjacent faces can be extended
  to close the gap. Holes that cross fillets or free-form surfaces, and features
  sitting on blends, can fail: they are reported and the part is left unchanged.
* **Fastener recognition is heuristic.** It is reliable with standard names and
  with typical geometry, but always review the candidate list (nothing is removed
  without confirmation). Recognisers based on machine learning can be added via
  `fasteners.register_recognizer`.
* **Threads.** Modelled helical threads (B-spline faces) often cannot be removed
  by the kernel; cosmetic threads have no geometry to remove.
* **Grooves, text and logos** are recognised when they are bounded by a closed
  loop on a face; open slots that run off an edge are not detected (remove them
  as selected faces / ribs).
* **Internal fluid volumes** exist only if the enclosure is watertight: close
  vents and gaps first. Contact faces are detected by distance; the contact
  *area* is not computed.
* **Material interfaces / mass.** STEP files rarely carry materials: interfaces
  are protected through contact faces and thermal-interface names, and mass
  preservation needs a density entered by the user.
* **Units.** Geometry is converted to millimetres on import; file units are shown
  in the properties.
* **Large assemblies.** The code avoids quadratic work (NumPy bounding-box
  pre-filters, recognition cached per part definition, presentations reused in
  the viewer), but performance has been measured only on models of tens of parts;
  memory use grows with the number of B-Rep faces.
* **Platforms.** The geometry core and the GUI (including the real OpenGL 3D view)
  were tested on Linux. Windows and macOS bundles are built and self-tested by the
  GitHub workflow; the viewer uses the native window classes of Open CASCADE on
  each platform.

## Credits

Roany Romano — design and development.
Built on Open CASCADE Technology (via the OCP bindings of the CadQuery project),
Qt for Python (PySide6) and NumPy.
