"""Radiation in fluid regions (cht-steady 0.12.0): fvDOM in the air, emissivities per
patch, the radiative flux across coupled walls, and open faces' radiation outputs."""

from __future__ import annotations

import copy
import importlib.util
import re
import sys
from pathlib import Path

import pytest
from foamlib import FoamFile

from foamtools.config.load import load_config, read_yaml
from foamtools.recipes import RecipeError, get_recipe

ROOT = Path(__file__).resolve().parents[1]
GAP = ROOT / "verification" / "radiating_gap"
CHANNEL = ROOT / "verification" / "radiating_channel"
RERADIATING = ROOT / "verification" / "reradiating_walls"
GIT = {"commit": "0" * 40, "dirty": False}


def raw_of(problem: Path) -> dict:
    return copy.deepcopy(load_config(problem / "case.yaml")[0])


def build(raw: dict, tmp_path: Path) -> Path:
    return get_recipe("cht-steady").generate(raw, tmp_path / raw["name"], git=GIT)


def analytic(problem: Path):
    name = f"analytic_{problem.name}_test"
    spec = importlib.util.spec_from_file_location(name, problem / "analytic.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    return module


def test_gap_case_writes_fvdom_in_the_air_only(tmp_path):
    case = build(raw_of(GAP), tmp_path)
    props = FoamFile(case / "constant/gap/radiationProperties")
    assert props["radiation"] is True
    assert props["radiationModel"] == "fvDOM"
    assert props["fvDOMCoeffs"]["nPhi"] == 3 and props["fvDOMCoeffs"]["nTheta"] == 5
    assert props["solverFreq"] == 10
    assert props["absorptionEmissionModel"] == "none"  # transparent air
    assert not (case / "constant/wall_a/radiationProperties").exists()
    brp = FoamFile(case / "constant/gap/boundaryRadiationProperties")
    assert brp["gap_to_wall_a"]["emissivity"] == 0.8
    assert brp["gap_to_wall_b"]["emissivity"] == 0.6
    assert brp["gap_to_wall_a"]["type"] == "lookup"
    assert brp["gap_to_wall_a"]["absorptivity"] == brp["gap_to_wall_a"]["emissivity"]
    assert "sides_gap" not in brp  # empty patches don't radiate


def test_coupled_walls_carry_qr_from_the_fluid_side(tmp_path):
    case = build(raw_of(GAP), tmp_path)
    fluid = FoamFile(case / "0.orig/gap/T")["boundaryField"]["gap_to_wall_a"]
    solid = FoamFile(case / "0.orig/wall_a/T")["boundaryField"]["wall_a_to_gap"]
    assert (fluid["qr"], fluid["qrNbr"]) == ("qr", "none")
    assert (solid["qr"], solid["qrNbr"]) == ("none", "qr")
    intensity = FoamFile(case / "0.orig/gap/IDefault")["boundaryField"]
    assert intensity["gap_to_wall_a"]["type"] == "greyDiffusiveRadiation"
    assert intensity["sides_gap"]["type"] == "empty"
    assert not (case / "0.orig/wall_a/IDefault").exists()


def test_fluid_solution_and_schemes_gain_the_intensity_entries(tmp_path):
    case = build(raw_of(GAP), tmp_path)
    solution = FoamFile(case / "system/gap/fvSolution")
    assert solution["solvers"]["Ii"]["solver"] == "GAMG"
    assert solution["solvers"]["Ii"]["maxIter"] == 5
    # 0.13.0: residual x 1e-2 (radiating_gap: 1e-8), not the tutorial's 1e-4, at which
    # rays froze unconverged
    assert solution["solvers"]["Ii"]["tolerance"] == pytest.approx(1e-10)
    assert solution["relaxationFactors"]["equations"]['"ILambda.*"'] == 0.7
    div = FoamFile(case / "system/gap/fvSchemes")["divSchemes"]
    assert div["div(Ji,Ii_h)"] == ("bounded", "Gauss", "linearUpwind", "grad(Ii_h)")


def test_radiation_off_leaves_cases_as_before(tmp_path):
    raw = raw_of(GAP)
    raw["physics"]["radiation"] = {"model": "off"}
    case = build(raw, tmp_path)
    assert not (case / "constant/gap/radiationProperties").exists()
    assert not (case / "0.orig/gap/IDefault").exists()
    fluid = FoamFile(case / "0.orig/gap/T")["boundaryField"]["gap_to_wall_a"]
    assert (fluid["qr"], fluid["qrNbr"]) == ("none", "none")


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda r: r["regions"]["wall_a"].pop("emissivity"), "regions.wall_a.emissivity"),
        (lambda r: r["physics"]["radiation"].update(model="viewFactor"), "viewFactor"),
        (
            lambda r: r["physics"]["radiation"].update(environment_T_K=310.0),
            "environment temperature",
        ),
    ],
)
def test_radiation_needs_what_it_uses(tmp_path, change, message):
    raw = raw_of(GAP)
    change(raw)
    with pytest.raises(RecipeError, match=message):
        build(raw, tmp_path)


def test_fluid_walls_need_an_emissivity(tmp_path):
    raw = raw_of(CHANNEL)
    del raw["boundaries"]["walls"]["condition"]["emissivity"]
    with pytest.raises(RecipeError, match="boundaries.walls.condition.emissivity"):
        build(raw, tmp_path)


def test_open_faces_are_black_and_report_their_radiation(tmp_path):
    raw = raw_of(CHANNEL)
    case = build(raw, tmp_path)
    brp = FoamFile(case / "constant/channel/boundaryRadiationProperties")
    assert brp["inlet"]["emissivity"] == 1.0 and brp["walls"]["emissivity"] == 1.0
    recipe = get_recipe("cht-steady")
    outs = {o.name: o for o in recipe.outputs(recipe.validate(raw))}
    rad = outs["Q_rad_inlet"]
    assert (rad.column, rad.scale) == ("areaIntegrate(qr)", -1.0)
    # wallHeatFlux (Q_cond_inlet) already includes qr: Q_rad_ isn't added again, but
    # (0.13.0) its value at the last write is swapped for its mean over the interval
    parts = ("Q_cond_inlet", "H_inlet", "H_amb_inlet", "Q_rad_last_inlet", "Q_rad_inlet")
    assert outs["Q_inlet"].parts == parts
    last = outs["Q_rad_last_inlet"]
    assert (last.file, last.column, last.scale) == (rad.file, rad.column, 1.0)
    assert rad.steady_mean and not last.steady_mean
    fo = FoamFile(case / "system/controlDict")["functions"]["Q_rad_inlet"]
    assert fo["type"] == "surfaceFieldValue" and fo["operation"] == "areaIntegrate"
    assert fo["fields"] == ["qr"] and fo["name"] == "inlet"
    settle = (case / "system/settle").read_text()
    assert "postProcessing/channel/Q_rad_inlet/0/surfaceFieldValue.dat - 2" in settle


def _constant_in(expression: str) -> float:
    (number,) = re.findall(r"\d\.\d{11}e-?\d+", expression)
    return float(number)


def test_measure_constants_match_the_analytic_solutions():
    gap = analytic(GAP).Params()
    measure = read_yaml(GAP / "measure.yaml")
    k_area_over_L = gap.k_air * gap.area / gap.L
    assert _constant_in(measure["Q_radiation"]) == pytest.approx(k_area_over_L, rel=1e-11)
    exact = analytic(CHANNEL).radiation_out_inlet()
    measure = read_yaml(CHANNEL / "measure.yaml")
    for key in ("rad_inlet_ratio", "rad_outlet_ratio"):
        assert _constant_in(measure[key]) == pytest.approx(exact, rel=1e-11)


def test_gap_case_matches_its_parameters():
    p = analytic(GAP).Params()
    cfg = get_recipe("cht-steady").validate(raw_of(GAP))
    assert cfg.regions["wall_a"].emissivity == p.eps_a
    assert cfg.regions["wall_b"].emissivity == p.eps_b
    (lo, hi) = cfg.regions["gap"].box_m
    assert hi[0] - lo[0] == pytest.approx(p.L)
    assert cfg.boundaries["hot"].condition.T_K == p.T_hot
    assert cfg.boundaries["cold"].condition.T_K == p.T_cold
    assert cfg.materials["wall_mat"].k_W_per_mK == p.k_a == p.k_b


def test_adiabatic_fluid_walls_give_back_what_they_absorb(tmp_path):
    # 0.13.0: kappa dT/dn = q + qr with q = 0 (cpuCabinet's adiabatic walls plus qr)
    case = build(raw_of(RERADIATING), tmp_path)
    for patch in ("top", "bottom"):
        bc = FoamFile(case / "0.orig/cavity/T")["boundaryField"][patch]
        assert bc["type"] == "externalWallHeatFluxTemperature"
        assert (bc["mode"], bc["kappaMethod"], bc["qr"]) == ("flux", "fluidThermo", "qr")
        assert bc["q"] == 0.0
        assert bc["qrRelaxation"] == 0.002  # 0.13.2: damps the lagged qr (coarse cells)
    assert FoamFile(case / "0.orig/cavity/T")["boundaryField"]["hot"]["type"] == "fixedValue"


def test_adiabatic_walls_without_radiation_stay_zero_gradient(tmp_path):
    raw = raw_of(RERADIATING)
    raw["physics"]["radiation"] = {"model": "off"}
    case = build(raw, tmp_path)
    assert FoamFile(case / "0.orig/cavity/T")["boundaryField"]["top"]["type"] == "zeroGradient"


def test_solid_walls_are_unchanged_by_radiation(tmp_path):
    case = build(raw_of(GAP), tmp_path)  # solids only have fixed or coupled walls here
    assert FoamFile(case / "0.orig/wall_a/T")["boundaryField"]["hot"]["type"] == "fixedValue"


@pytest.mark.parametrize("problem", [CHANNEL, RERADIATING])
def test_rays_start_at_the_black_body_intensity_of_the_initial_temperature(tmp_path, problem):
    # 0.13.1: a dark start (the tutorials' 0) left walls emitting more than they receive
    # for ~40 iterations, which 0.13.0's adiabatic walls drew out of the air.
    case = build(raw_of(problem), tmp_path)
    fluid = next(p.name for p in (case / "0.orig").iterdir() if (p / "IDefault").exists())
    T0 = FoamFile(case / f"0.orig/{fluid}/T")["internalField"]
    intensity = FoamFile(case / f"0.orig/{fluid}/IDefault")
    expected = 5.670374419e-8 * T0**4 / 3.141592653589793
    assert intensity["internalField"] == pytest.approx(expected, rel=1e-12)
    values = [
        bc["value"]
        for bc in intensity["boundaryField"].values()
        if bc["type"] == "greyDiffusiveRadiation"
    ]
    assert values and all(v == pytest.approx(expected, rel=1e-12) for v in values)


def test_adiabatic_walls_of_a_radiating_fluid_are_watched(tmp_path):
    # their heat isn't fixed at zero: the damped qr settles slowly (0.13.2)
    settle = (build(raw_of(RERADIATING), tmp_path) / "system/settle").read_text()
    assert "postProcessing/cavity/Q_cavity/0/wallHeatFlux.dat top 5 1e-07" in settle
    assert " hot 5 " in settle and "T_hot" not in settle  # fixed T: its heat moves


def test_adiabatic_walls_without_radiation_are_not_watched(tmp_path):
    raw = raw_of(RERADIATING)
    raw["physics"]["radiation"] = {"model": "off"}
    for name in ("top", "bottom", "hot", "cold"):
        del raw["boundaries"][name]["condition"]["emissivity"]
    settle = (build(raw, tmp_path) / "system/settle").read_text()
    assert " top 5 " not in settle and "T_top" in settle and " hot 5 " in settle
