"""Two-resistor components (cht-steady 0.21.0, Flow Simulation's compact chip model):
the top and bottom face groups carry theta_jc and theta_jb as resistance layers, every
other face of the component is adiabatic. No solver here: the built case is re-read;
verification/two_resistor_stack runs it."""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path

import pytest
from foamlib import FoamFieldFile

from foamtools.config.load import load_config
from foamtools.recipes import RecipeError, get_recipe
from foamtools.results.read import read_outputs

ROOT = Path(__file__).resolve().parents[1]
PROBLEM = ROOT / "verification" / "two_resistor_stack"
GIT = {"commit": "0" * 40, "dirty": False}


@pytest.fixture
def raw():
    return load_config(PROBLEM / "case.yaml")


def _build(raw, tmp_path, name="c"):
    cfg, base = raw
    return get_recipe("cht-steady").generate(
        copy.deepcopy(cfg), tmp_path / name, git=GIT, base_dir=base
    )


@pytest.fixture
def case(raw, tmp_path):
    return _build(raw, tmp_path)


def _analytic():
    spec = importlib.util.spec_from_file_location("tr_analytic", PROBLEM / "analytic.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["tr_analytic"] = mod
    spec.loader.exec_module(mod)
    return mod


def _T(case, region):
    return FoamFieldFile(case / "0.orig" / region / "T").boundary_field


def test_groups_carry_theta_times_area(case):
    p = _analytic().Params()
    for region, nbr in (("chip", "lid"), ("lid", "chip")):
        bc = _T(case, region)
        top = bc[f"chip_top_{region}_to_{nbr}"]
        assert top["type"] == "compressible::turbulentTemperatureRadCoupledMixed"
        assert list(top["thicknessLayers"]) == pytest.approx([p.R_jc])  # 400 K/W x 2.5e-6 m2
        assert list(top["kappaLayers"]) == [1.0]
    for region, nbr in (("chip", "board"), ("board", "chip")):
        bottom = _T(case, region)[f"chip_bottom_{region}_to_{nbr}"]
        assert list(bottom["thicknessLayers"]) == pytest.approx([p.R_jb])


def test_other_faces_are_adiabatic_on_both_sides(case):
    for region, nbr in (("chip", "filler"), ("filler", "chip"), ("chip", "lid"),
                        ("lid", "chip"), ("chip", "board"), ("board", "chip")):  # fmt: skip
        assert _T(case, region)[f"{region}_to_{nbr}"]["type"] == "zeroGradient"
    # interfaces not touching the component stay coupled
    assert _T(case, "filler")["filler_to_lid"]["type"].endswith("CoupledMixed")
    assert "thicknessLayers" not in _T(case, "filler")["filler_to_lid"]


def test_problem_values_match_the_config(raw):
    cfg = get_recipe("cht-steady").validate(raw[0])
    p = _analytic().Params()
    tr = cfg.regions["chip"].two_resistor
    assert tr.theta_jc_K_per_W == pytest.approx(p.theta_jc)
    assert tr.theta_jb_K_per_W == pytest.approx(p.theta_jb)
    assert cfg.regions["chip"].power_W == pytest.approx(p.power)
    assert cfg.materials["junction"].k_W_per_mK == p.k_j


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda c: c["regions"]["chip"].pop("faces"), "not in this region's faces"),
        (lambda c: c["regions"]["chip"]["two_resistor"].update(bottom="top"), "two different"),
        (
            lambda c: c.setdefault("interfaces", []).append(
                {"between": ["chip", "lid"], "contact": {"R_m2K_per_W": 1e-4}}
            ),
            "would add",
        ),
        (lambda c: c["materials"]["junction"].update(k_W_per_mK=[1, 2, 3]), "isotropic"),
        (
            lambda c: c["regions"]["lid"].update(two_resistor=c["regions"]["chip"]["two_resistor"]),
            "not in this region's faces",
        ),  # fmt: skip
    ],
)
def test_bad_two_resistor_settings_are_rejected(tmp_path, change, message):
    import yaml

    data = yaml.safe_load((PROBLEM / "case.yaml").read_text())
    change(data)
    path = PROBLEM / "case.yaml"
    bad = tmp_path / "case.yaml"
    bad.write_text(yaml.safe_dump(data))
    for f in (PROBLEM / "geometry").iterdir():
        (tmp_path / "geometry").mkdir(exist_ok=True)
        (tmp_path / "geometry" / f.name).write_bytes(f.read_bytes())
    assert path.exists()
    with pytest.raises((RecipeError, ValueError), match=message):
        cfg, base = load_config(bad)
        get_recipe("cht-steady").generate(cfg, tmp_path / "out", git=GIT, base_dir=base)


def test_recorded_run_gives_the_exact_answer():
    run = ROOT / "tests" / "data" / "two_resistor_stack_run"
    recipe = get_recipe("cht-steady")
    cfg = recipe.validate(load_config(PROBLEM / "case.yaml")[0])
    values = read_outputs(run, recipe.outputs(cfg))
    exact = _analytic().solve()
    assert values["T_max_chip"] == pytest.approx(exact["Tj_max"], abs=1e-3)
    assert -values["Q_chip_to_filler"] == pytest.approx(0.0, abs=1e-12)
    assert -values["Q_chip_to_lid"] == pytest.approx(exact["Q_top"], abs=1e-7)
