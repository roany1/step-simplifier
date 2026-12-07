import math

from stepsimplifier.core import fasteners as F, holes as H, occ, session as S


def test_name_evidence():
    assert F.name_evidence("ISO 4762 M6x20")[0] == "screw"
    assert F.name_evidence("DIN 934 - M8")[0] == "nut"
    assert F.name_evidence("UNI 6592 rondella 8")[0] == "washer"
    assert F.name_evidence("Seeger DIN 471 20")[0] == "circlip"
    assert F.name_evidence("grano M4x6")[0] == "set_screw"
    assert F.name_evidence("1/4-20 UNC x 1 SHCS")[0] == "screw"
    assert F.name_evidence("Bracket_left")[0] == ""
    assert F.name_evidence("PEM_FH-M3", ["pem"])[1] >= 0.95


def test_recognition(model):
    c = {x.name: x for x in F.recognize(model)}
    assert c["ISO 4762 M6x22 - 1"].category == "screw"
    assert c["DIN 934 M6 - 1"].category == "nut"
    assert c["ISO 7089 - 6 - 1"].category == "washer"
    assert c["ISO 8734 4x16"].category == "pin"
    # anonymous screw found by geometry only
    assert c["Part_4711"].category == "screw" and c["Part_4711"].name_score == 0
    assert "Base_Plate" not in c and "Top_Cover" not in c and "PCB_Main" not in c
    assert all(x.confidence >= 0.6 for x in c.values())


def test_hole_detection(part):
    hs = H.detect_part_holes(part("Base_Plate"))
    kinds = [h.kind for h in hs]
    assert sum(1 for h in hs if not h.profile_kind and "irregular" not in h.tags) == 8
    engr = [h for h in hs if h.profile_kind == "rectangular"]
    assert len(engr) == 5 and all("blind" in h.tags for h in engr)
    assert any("counterbored" in k for k in kinds)
    assert any("countersunk" in k for k in kinds)
    assert any(k.startswith("blind") for k in kinds)
    d66 = [h for h in hs if abs(h.diameter - 6.6) < 1e-6]
    assert len(d66) == 6
    vents = [h for h in H.detect_part_holes(part("Top_Cover")) if h.vent]
    assert len(vents) == 12


def test_hole_healing_volume(part):
    plate = part("Base_Plate")
    hs = [h for h in H.detect_part_holes(plate) if "irregular" not in h.tags and not h.profile_kind]
    v0 = occ.volume(plate.shape)
    new, res = H.heal_shape(plate.shape, hs, "defeature")
    assert all(r.ok for r in res)
    assert occ.is_valid(new)
    dv = occ.volume(new) - v0
    expected = 4 * math.pi * 3.3 ** 2 * 12 + math.pi * 2 ** 2 * 12           # 4 through + dowel
    expected += math.pi * 3.3 ** 2 * 6 + math.pi * 5.5 ** 2 * 6              # counterbore
    expected += math.pi * 3.3 ** 2 * 9 + math.pi * 3 / 3 * (3.3 ** 2 + 3.3 * 6.3 + 6.3 ** 2)  # csk
    expected += math.pi * 2.5 ** 2 * 8 + math.pi * 2.5 ** 2 * 1.44 / 3      # blind + tip
    assert abs(dv - expected) / expected < 0.01
    assert not [h for h in H.detect_holes(new) if "irregular" not in h.tags and not h.profile_kind]


def test_fill_method_matches(part):
    plate = part("Base_Plate")
    hs = [h for h in H.detect_part_holes(plate) if h.kind.startswith("through, cyl")]
    a, _ = H.heal_shape(plate.shape, hs, "defeature")
    b, _ = H.heal_shape(plate.shape, hs, "fill")
    assert abs(occ.volume(a) - occ.volume(b)) < 1e-3


def test_remove_fasteners_and_heal(model):
    ses = S.Session(model)
    c = F.recognize(ses.model)
    flt = H.HoleFilter(max_diameter=20)
    r = ses.run("f", S.op_remove_fasteners([x.uid for x in c], True, flt))
    assert r.stats["components_removed"] == 11
    assert r.stats["holes_closed"] == 5     # 4 screw holes + dowel hole
    assert not r.rolled_back
    plate = next(p for p in ses.model.parts() if p.name == "Base_Plate")
    left = [h for h in H.detect_part_holes(plate) if "irregular" not in h.tags and not h.profile_kind]
    assert len(left) == 3                    # counterbore, countersink, blind are not occupied
    assert plate.status == "modified"
    # the original model is untouched
    oplate = next(p for p in ses.original.parts() if p.name == "Base_Plate")
    assert len(occ.faces(oplate.shape)) > len(occ.faces(plate.shape))


def test_hole_filter():
    h = H.Hole("p:h1", "p", [0], {"through", "cylindrical"}, diameter=5, max_diameter=5, depth=3)
    assert H.HoleFilter().accepts(h)
    assert not H.HoleFilter(max_diameter=4).accepts(h)
    assert not H.HoleFilter(types={"blind", "cylindrical"}).accepts(h)
    h.vent = True
    assert not H.HoleFilter(keep_vents=True).accepts(h)
    assert not H.HoleFilter(keep_vents=False, protected_ids={"p:h1"}).accepts(h)


def test_recognizer_plugin(model):
    def ai(node):
        return ("spacer", 0.97, ["ml-model"]) if node.name == "CAP_C12" else None
    F.register_recognizer(ai)
    try:
        c = {x.name: x for x in F.recognize(model)}
        assert c["CAP_C12"].category == "spacer" and "ml-model" in c["CAP_C12"].reasons
    finally:
        F.unregister_recognizer(ai)


EXPECTED_PANEL = ["single_d", "double_d", "dsub", "slot", "rectangular", "rectangular", "square",
                  "elliptical", "anti_rotation", "mixed"]


def test_connector_panel_profiles(part):
    hs = H.detect_part_holes(part("Rear_Connector_Panel"))
    prof = sorted((h for h in hs if h.profile_kind), key=lambda h: h.axis_point[0])
    assert [h.profile_kind for h in prof] == EXPECTED_PANEL
    assert all("through" in h.tags and abs(h.depth - 2.0) < 1e-6 for h in prof)
    vents = [h for h in hs if h.vent]
    assert len(vents) == 8


def test_connector_panel_healing_keeps_thickness(part):
    import pytest
    panel = part("Rear_Connector_Panel")
    hs = [h for h in H.detect_part_holes(panel) if h.profile_kind]
    v0 = occ.volume(panel.shape)
    bb0 = occ.bbox(panel.shape)
    for method in ("defeature", "fill"):
        new, res = H.heal_shape(panel.shape, hs, method)
        assert all(r.ok for r in res), method
        assert occ.is_valid(new)
        assert occ.volume(new) - v0 == pytest.approx(sum(h.area * h.depth for h in hs), rel=1e-4)
        assert occ.bbox(new) == pytest.approx(bb0, abs=1e-6)      # wall thickness unchanged
        assert not [h for h in H.detect_holes(new) if h.profile_kind]


def test_profile_filter_and_vents(part):
    hs = H.detect_part_holes(part("Rear_Connector_Panel"))
    f = H.HoleFilter(types={"through", "dsub", "single_d", "double_d"})
    kinds = sorted(h.profile_kind for h in hs if f.accepts(h))
    assert kinds == ["double_d", "dsub", "single_d"]
    assert not [h for h in hs if h.vent and H.HoleFilter(keep_vents=True).accepts(h)]
    assert len([h for h in hs if H.HoleFilter(max_size=10.5).accepts(h) and h.profile_kind]) == 5
    assert not [h for h in hs if h.profile_kind and H.HoleFilter(max_wall=1.5).accepts(h)]


def test_classify_profile_unit():
    from stepsimplifier.demo import profile, PANEL_CUTOUTS
    from OCP.BRepTools import BRepTools
    expect = dict(zip(PANEL_CUTOUTS, EXPECTED_PANEL))
    for kind in PANEL_CUTOUTS:
        w = occ.static(BRepTools, "OuterWire")(occ.faces(profile(kind, 0, 0))[0])
        assert H.classify_profile(w)[0] == expect[kind], kind


def test_sizes_do_not_depend_on_display_mesh(model):
    """A displayed (tessellated) part must give the same sizes and candidates."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    before = [(c.name, c.category) for c in F.recognize(model)]
    panel = next(p for p in model.parts() if p.name == "Rear_Connector_Panel")
    s0 = [h.size for h in H.detect_part_holes(panel) if h.profile_kind]
    for p in model.parts():
        BRepMesh_IncrementalMesh(p.shape, 0.5, False, 0.5, True)
        p._props = None
    assert [(c.name, c.category) for c in F.recognize(model)] == before
    assert [h.size for h in H.detect_part_holes(panel) if h.profile_kind] == s0


def _nurbs(shape):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert
    return BRepBuilderAPI_NurbsConvert(shape, True).Shape()


def test_holes_on_bspline_geometry():
    """STEP files often carry holes as B-spline / revolution surfaces."""
    import pytest
    from collections import Counter
    from stepsimplifier.demo import base_plate, connector_panel
    for make in (base_plate, connector_panel):
        p, n = make(), _nurbs(make())
        assert Counter(h.kind for h in H.detect_holes(p)) == Counter(h.kind for h in H.detect_holes(n))
    # closing all holes of the plate gives the same volume as on analytic geometry
    p, n = base_plate(), _nurbs(base_plate())
    hp = [h for h in H.detect_holes(p) if "irregular" not in h.tags]
    hn = [h for h in H.detect_holes(n) if "irregular" not in h.tags]
    a, _ = H.heal_shape(p, hp, "auto")
    b, res = H.heal_shape(n, hn, "auto")
    assert all(r.ok for r in res) and occ.is_valid(b)
    assert occ.volume_precise(b) - occ.volume_precise(n) == pytest.approx(
        occ.volume_precise(a) - occ.volume_precise(p), rel=1e-4)
    # single openings of the NURBS connector panel (as picked in 3D)
    n = _nurbs(connector_panel())
    for h in [h for h in H.detect_holes(n) if h.profile_kind in ("single_d", "dsub", "elliptical")]:
        new, res = H.heal_shape(n, [h], "auto")
        assert res[0].ok, (h.kind, res[0].message)


def test_features_on_bspline_geometry():
    from collections import Counter
    from stepsimplifier.demo import base_plate
    from stepsimplifier.core import defeaturing as D
    from stepsimplifier.core.model import Node
    n = _nurbs(base_plate())
    fs = D.find_features(Node("x", shape=n), {"fillet", "chamfer", "text", "boss"},
                         D.DefeatureSettings(fillet_max_radius=6))
    assert Counter(f.kind for f in fs) == {"fillet": 4, "chamfer": 4, "text": 5, "boss": 1}
