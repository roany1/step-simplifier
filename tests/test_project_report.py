import json

from stepsimplifier.core import fasteners as F, presets, project, report, session as S


def test_project_roundtrip(model, tmp_path):
    ses = S.Session(model)
    c = F.recognize(ses.model)
    ses.run("f", S.op_remove_fasteners([x.uid for x in c], True))
    p = str(tmp_path / "x.ssproj")
    project.save_project(p, ses, {"k": 1})
    s2, settings = project.load_project(p)
    assert settings == {"k": 1}
    assert s2.model.counts() == ses.model.counts()
    assert s2.original.counts() == ses.original.counts()
    assert s2.totals()["holes_closed"] == ses.totals()["holes_closed"]


def test_reports(model, tmp_path):
    ses = S.Session(model)
    ses.run("rm", S.op_remove([ses.model.parts()[-1].uid]))
    rep = report.comparison(ses, estimate_file_size=True)
    assert rep["components_removed"] == 1 and rep["file_size_final"] > 0
    report.to_csv(rep, str(tmp_path / "r.csv"))
    report.to_json(rep, str(tmp_path / "r.json"))
    report.to_html_file(rep, str(tmp_path / "r.html"))
    assert json.load(open(tmp_path / "r.json"))["components_final"] == rep["components_final"]


def test_presets():
    allp = presets.all_presets()
    for name in presets.PRESET_NAMES:
        assert name in allp
    assert allp["thermal"]["simulation"]["protect_heatsinks"] is True
    assert allp["manual"]["fasteners"]["enabled"] is False


def test_i18n_complete():
    from stepsimplifier import i18n
    for k, (en, it) in i18n.S.items():
        assert en and it, k
