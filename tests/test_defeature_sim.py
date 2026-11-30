from stepsimplifier.core import (defeaturing as D, occ, primitives as P, session as S,
                                simulation as SIM, size_filter as SF, validation)


def test_feature_detection(part):
    fs = D.find_features(part("Base_Plate"), {"fillet", "chamfer", "text", "boss", "engraving"},
                         D.DefeatureSettings(fillet_max_radius=6))
    kinds = [f.kind for f in fs]
    assert kinds.count("fillet") == 4
    assert kinds.count("chamfer") == 4
    assert kinds.count("text") == 5
    assert kinds.count("boss") == 1


def test_feature_removal(part):
    plate = part("Base_Plate")
    fs = D.find_features(plate, {"fillet", "chamfer", "text", "boss"}, D.DefeatureSettings(fillet_max_radius=6))
    new, res = D.remove_features(plate.shape, fs)
    assert all(r.ok for r in res)
    assert occ.is_valid(new)
    assert len(occ.faces(new)) < len(occ.faces(plate.shape))
    v0 = occ.volume(plate.shape)
    assert abs(occ.volume(new) - v0) / v0 < 0.01


def test_volume_guard(part):
    screw = part("ISO 4762 M6x22 - 1")
    fs = D.find_features(screw, {"cavity"}, D.DefeatureSettings())
    assert fs                      # hex socket
    new, res = D.remove_features(screw.shape, fs, max_rel_volume=0.01)
    assert not res[0].ok and new is screw.shape


def test_unify_after_heal(part):
    from stepsimplifier.core import holes as H
    plate = part("Base_Plate")
    hs = [h for h in H.detect_part_holes(plate) if "irregular" not in h.tags]
    healed, _ = H.heal_shape(plate.shape, hs, "fill")
    u = D.unify_faces(healed)
    assert len(occ.faces(u)) <= len(occ.faces(healed))
    assert occ.is_valid(u)


def test_size_filter(model):
    f = SF.SizeFilter([SF.Rule("volume", "<", 300), SF.Rule("max_size", "<", 13)], "AND")
    names = {n.name for n in SF.select(model, f)}
    assert names == {"ISO 7089 - 6 - 1", "ISO 7089 - 6 - 2", "ISO 7089 - 6 - 3",
                     "DIN 934 M6 - 1", "DIN 934 M6 - 2", "DIN 934 M6 - 3", "CAP_C12"}
    f.combine = "OR"
    assert len(SF.select(model, f)) > len(names)


def test_primitives_preserve(part):
    fan = part("Fan_40mm_body2")
    v = occ.volume(fan.shape)
    for k in ("cylinder", "sphere", "volume_equivalent", "obb", "bbox"):
        s = P.make_primitive(fan.shape, P.PrimitiveOptions(kind=k, preserve_volume=True))
        assert occ.is_valid(s)
        assert abs(occ.volume(s) - v) / v < 1e-6
        c0, c1 = occ.centroid(fan.shape), occ.centroid(s)
        assert occ.vnorm(occ.vsub(c0, c1)) < 1e-6
    a = P.make_primitive(fan.shape, P.PrimitiveOptions(kind="area_equivalent"))
    assert abs(occ.area(a) - occ.area(fan.shape)) / occ.area(fan.shape) < 1e-6


def test_pairs_and_fluid(model):
    pairs = SIM.analyse_pairs(model, 0.01, 1.0)
    kinds = {p.kind for p in pairs}
    assert "contact" in kinds
    assert not [p for p in pairs if p.kind == "interference"]
    r = SIM.fluid_domains(model)
    assert r.external is not None and occ.is_valid(r.external)
    # the annular gaps around the 3 bolted shanks are closed cavities
    assert len(r.cavities) == 3


def test_protection(model):
    c = SIM.protection_candidates(model)
    assert [n.name for n in c["heatsink"]] == ["Heatsink_CPU"]
    assert len(c["fan"]) == 2


def test_session_undo_redo_rollback(model):
    ses = S.Session(model)
    n0 = len(ses.model.parts())
    ses.run("rm", S.op_remove([ses.model.parts()[0].uid]))
    assert len(ses.model.parts()) == n0 - 1
    ses.undo()
    assert len(ses.model.parts()) == n0
    ses.redo()
    assert len(ses.model.parts()) == n0 - 1
    # an operation producing an invalid shape is rolled back automatically
    target = ses.model.parts()[0].uid

    def bad(m):
        m.find(target).set_shape(occ.make_compound([]))
        return S.OpResult("bad")
    r = ses.run("bad", bad)
    assert r.rolled_back and occ.solids(ses.model.find(target).shape)


def test_protect(model):
    ses = S.Session(model)
    uid = ses.model.parts()[0].uid
    ses.run("p", S.op_protect([uid]))
    r = ses.run("rm", S.op_remove([uid]))
    assert ses.model.find(uid) is not None and r.warnings


def test_validation(model):
    reps = validation.validate_model(model)
    assert all(r.ok for r in reps)
