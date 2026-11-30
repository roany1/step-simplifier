import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(scope="session")
def demo_step(tmp_path_factory):
    from stepsimplifier.demo import write_demo_step
    p = tmp_path_factory.mktemp("demo") / "demo_enclosure.step"
    write_demo_step(str(p), "AP214")
    return str(p)


@pytest.fixture()
def model(demo_step):
    from stepsimplifier.core.io_cad import import_step
    return import_step(demo_step)


@pytest.fixture()
def part(model):
    def get(name):
        return next(p for p in model.parts() if p.name == name)
    return get
