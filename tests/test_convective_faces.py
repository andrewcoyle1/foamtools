"""Heat transfer coefficients (cht-steady 0.22.0, Flow Simulation's outer wall with a
heat transfer coefficient): convective stl domain faces on fluids and solids, and face
groups with h_W_per_m2K / T_ambient_K (their solid loses heat there, the other side is
adiabatic). No solver here: the built case is re-read; verification/convective_faces
runs it."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml
from foamlib import FoamFieldFile

from foamtools.config.load import load_config
from foamtools.recipes import RecipeError, get_recipe
from foamtools.results import energy_balance
from foamtools.results.read import read_outputs

ROOT = Path(__file__).resolve().parents[1]
PROBLEM = ROOT / "verification" / "convective_faces"
GIT = {"commit": "0" * 40, "dirty": False}


@pytest.fixture
def case(tmp_path):
    cfg, base = load_config(PROBLEM / "case.yaml")
    return get_recipe("cht-steady").generate(
        copy.deepcopy(cfg), tmp_path / "c", git=GIT, base_dir=base
    )


def _T(case, region):
    return FoamFieldFile(case / "0.orig" / region / "T").boundary_field


def test_domain_faces_take_each_regions_conductivity(case):
    for region, method in (("air", "fluidThermo"), ("slab", "solidThermo"), ("cap", "solidThermo")):
        top = _T(case, region)["top"]
        assert top["type"] == "externalWallHeatFluxTemperature"
        assert top["mode"] == "coefficient"
        assert top["kappaMethod"] == method


def test_cooled_group_loses_heat_on_its_side_only(case):
    for nbr in ("cap", "air"):
        mine = _T(case, "slab")[f"slab_cooled_slab_to_{nbr}"]
        assert mine["type"] == "externalWallHeatFluxTemperature"
        assert mine["mode"] == "coefficient"
        assert mine["kappaMethod"] == "solidThermo"
        assert _T(case, nbr)[f"slab_cooled_{nbr}_to_slab"]["type"] == "zeroGradient"
    # the rest of the interface stays coupled
    assert _T(case, "slab")["slab_to_cap"]["type"].endswith("CoupledMixed")


def test_cooled_group_has_outputs_and_leaves_the_interface(case):
    recipe = get_recipe("cht-steady")
    cfg = recipe.validate(load_config(PROBLEM / "case.yaml")[0])
    outs = {o.name: o for o in recipe.outputs(cfg)}
    q = outs["Q_slab_cooled"]
    assert {q.patch, *q.pieces} == {"slab_cooled_slab_to_cap", "slab_cooled_slab_to_air"}
    assert q.missing_value == 0.0
    assert "slab_cooled_slab_to_cap" not in outs["Q_slab_to_cap"].pieces
    assert "slab_cooled_cap_to_slab" in outs["Q_cap_to_slab"].pieces  # adiabatic, 0 W
    settle = (
        (case / "system" / "settle").read_text() if (case / "system" / "settle").exists() else ""
    )
    assert settle == ""  # this case doesn't stop itself; see test_settle_watches_cooled_groups


def test_settle_watches_cooled_groups(tmp_path):
    cfg, base = load_config(PROBLEM / "case.yaml")
    cfg = copy.deepcopy(cfg)
    cfg["run"]["convergence"]["stop_when_settled"] = {"T_K": 0.001, "Q_W": 1e-7}
    case = get_recipe("cht-steady").generate(cfg, tmp_path / "s", git=GIT, base_dir=base)
    lines = (case / "system" / "settle").read_text().splitlines()
    for nbr in ("cap", "air"):
        assert any(f"Q_slab/0/wallHeatFlux.dat slab_cooled_slab_to_{nbr} 5 1e-07 optional" in x
                   for x in lines)  # fmt: skip


def _data():
    return yaml.safe_load((PROBLEM / "case.yaml").read_text())


def _generate(tmp_path, data):
    bad = tmp_path / "case.yaml"
    bad.write_text(yaml.safe_dump(data))
    (tmp_path / "geometry").mkdir(exist_ok=True)
    for f in (PROBLEM / "geometry").iterdir():
        (tmp_path / "geometry" / f.name).write_bytes(f.read_bytes())
    cfg, base = load_config(bad)
    return get_recipe("cht-steady").generate(cfg, tmp_path / "out", git=GIT, base_dir=base)


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda c: c["regions"]["slab"]["faces"]["cooled"].pop("T_ambient_K"), "go together"),
        (lambda c: c["materials"]["slab_k"].update(k_W_per_mK=[1, 2, 3]), "orthotropic"),
        (lambda c: c["physics"].update(radiation={"model": "fvDOM"}), "convective domain face"),
        (
            lambda c: c["boundaries"]["ends"].update(
                condition={"type": "heat_flux", "q_W_per_m2": 1.0}
            ),
            "can't go on a domain face",
        ),
    ],
)
def test_bad_settings_are_rejected(tmp_path, change, message):
    data = _data()
    change(data)
    with pytest.raises((RecipeError, ValueError), match=message):
        _generate(tmp_path, data)


def test_ambient_in_degC(tmp_path):
    data = _data()
    data["regions"]["slab"]["faces"]["cooled"] = {"h_W_per_m2K": 30.0, "T_ambient_degC": 26.85}
    case = _generate(tmp_path, data)
    assert _T(case, "slab")["slab_cooled_slab_to_cap"]["Ta"][1] == pytest.approx(300.0)


def test_recorded_run_gives_the_exact_answer_and_balances():
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location("cf_analytic", PROBLEM / "analytic.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["cf_analytic"] = mod
    spec.loader.exec_module(mod)
    run = ROOT / "tests" / "data" / "convective_faces_run"
    recipe = get_recipe("cht-steady")
    cfg = recipe.validate(load_config(PROBLEM / "case.yaml")[0])
    values = read_outputs(run, recipe.outputs(cfg))
    exact = mod.solve()
    assert -values["Q_slab_cooled"] == pytest.approx(exact["Q_up"], abs=1e-9)
    assert values["T_slab_cooled"] == pytest.approx(exact["T_cooled"], abs=1e-5)
    balance = energy_balance(cfg, values)
    assert balance.out_W == pytest.approx(0.0015, rel=1e-6)
    assert balance.rel_error < 1e-6
