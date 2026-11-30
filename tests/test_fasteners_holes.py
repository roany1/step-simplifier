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
    assert sum(1 for h in hs if "irregular" not in h.tags) == 8
    assert any("counterbored" in k for k in kinds)
    assert any("countersunk" in k for k in kinds)
    assert any(k.startswith("blind") for k in kinds)
    d66 = [h for h in hs if abs(h.diameter - 6.6) < 1e-6]
    assert len(d66) == 6
    vents = [h for h in H.detect_part_holes(part("Top_Cover")) if h.vent]
    assert len(vents) == 12


def test_hole_healing_volume(part):
    plate = part("Base_Plate")
    hs = [h for h in H.detect_part_holes(plate) if "irregular" not in h.tags]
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
    assert not [h for h in H.detect_holes(new) if "irregular" not in h.tags]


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
    left = [h for h in H.detect_part_holes(plate) if "irregular" not in h.tags]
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
