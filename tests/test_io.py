import os

import pytest

from stepsimplifier.core import io_cad, occ
from stepsimplifier.demo import build_demo_model


def test_import_structure(model):
    names = [n.name for n in model.nodes()]
    assert "Fasteners" in names and "Electronics" in names
    assert len(model.parts()) == 20            # fan is split into 2 bodies
    plate = next(p for p in model.parts() if p.name == "Base_Plate")
    assert plate.color is not None and abs(plate.color[0] - 0.6) < 0.01
    screw = next(p for p in model.parts() if p.name == "ISO 4762 M6x22 - 2")
    t = occ.trsf_to_list(screw.world_trsf())
    assert abs(t[3] - 210) < 1e-6 and abs(t[7] - 10) < 1e-6
    assert model.metadata["schema"] == "AP214"


def test_instances_share_prototype(model):
    screws = [p for p in model.parts() if p.name.startswith("ISO 4762")]
    assert len({p.prototype for p in screws}) == 1


@pytest.mark.parametrize("schema", ["AP203", "AP214", "AP242"])
def test_step_schemas(tmp_path, schema):
    m = build_demo_model()
    p = str(tmp_path / f"x_{schema}.step")
    io_cad.export_step(m, p, schema)
    assert io_cad.read_step_header(p)["schema"] == schema
    m2 = io_cad.import_step(p)
    assert abs(m2.counts()["volume"] - m.counts()["volume"]) < 1e-3 * m.counts()["volume"]


@pytest.mark.parametrize("fmt,ext", [("IGES", ".igs"), ("BREP", ".brep"), ("STL", ".stl"),
                                     ("OBJ", ".obj")])
def test_other_formats(model, tmp_path, fmt, ext):
    p = str(tmp_path / f"out{ext}")
    io_cad.export_model(model, p, fmt)
    assert os.path.getsize(p) > 1000
    if fmt in ("IGES", "BREP"):
        m2 = io_cad.import_cad(p)
        assert m2.counts()["solids"] == model.counts()["solids"]


def test_export_selected(model, tmp_path):
    keep = {p.uid for p in model.parts() if p.name.startswith("DIN 934")}
    p = str(tmp_path / "nuts.step")
    io_cad.export_step(model, p, "AP242", keep)
    m2 = io_cad.import_step(p)
    assert len(m2.parts()) == 3


def test_never_overwrite_original(model):
    with pytest.raises(io_cad.CadIOError):
        io_cad.export_step(model, model.source_path)
    # explicit permission allows it (write to a copy to keep the fixture intact)
