"""`open` boundaries (cht-steady 0.9.0): what the generated case contains (no OpenFOAM).

The physics is checked by verification/buoyant_channel; these pin the files.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from foamlib import FoamFile

from foamtools.config.load import load_config
from foamtools.recipes import RecipeError, get_recipe
from foamtools.recipes.cht_steady.outputs import settle_spec

ROOT = Path(__file__).resolve().parents[1]
GIT = {"commit": "0" * 40, "dirty": False}
RECIPE = get_recipe("cht-steady")


def build(problem: str, tmp_path: Path, edit=None) -> Path:
    raw, base = load_config(ROOT / "verification" / problem / "case.yaml")
    if edit is not None:
        edit(raw)
    return RECIPE.generate(raw, tmp_path / problem, git=GIT, base_dir=base)


def bc(case: Path, region: str, field: str, patch: str) -> dict:
    return dict(FoamFile(case / "0.orig" / region / field)["boundaryField", patch])


def test_open_faces_get_the_tutorial_conditions(tmp_path):
    case = build("buoyant_channel", tmp_path)
    for patch in ("inlet", "outlet"):
        assert bc(case, "channel", "p_rgh", patch)["type"] == "prghTotalPressure"
        assert bc(case, "channel", "U", patch)["type"] == "pressureInletOutletVelocity"
        t = bc(case, "channel", "T", patch)
        assert t["type"] == "inletOutlet"
        assert t["inletValue"] == 300.0  # the ambient
        assert bc(case, "channel", "p", patch)["type"] == "calculated"
    assert bc(case, "channel", "p_rgh", "walls")["type"] == "fixedFluxPressure"


def p0_expressions(case: Path, region: str) -> dict[str, str]:
    d = FoamFile(case / "system" / region / "setExprBoundaryFieldsDict")["ambientPressure"]
    assert d["field"] == "p_rgh"
    found = {}
    for e in d["expressions"]:
        assert e["target"] == "p0"
        found[e["patch"]] = e["expression"]
    return found


def test_open_faces_get_the_ambient_hydrostatic_pressure(tmp_path):
    # p0 = rho_a g.x on every open face, set after meshing: rho_a at 300 K, 1e5 Pa
    case = build("buoyant_channel", tmp_path)
    rho_a = 1e5 * 28.96 / (8314.46261815324 * 300.0)
    expected = f'"{rho_a!r}*((-9.81)*pos().y())"'
    assert p0_expressions(case, "channel") == {"inlet": expected, "outlet": expected}
    allrun = (case / "Allrun").read_text(encoding="utf-8")
    step = "setExprBoundaryFields -region channel -time 0"
    assert allrun.index("restore0Dir") < allrun.index(step) < allrun.index("getApplication")
    assert not (case / "constant/channel/hRef").exists()  # gh = g.x, as without open


def test_ambient_pressure_follows_gravity(tmp_path):
    def edit(raw):
        raw["physics"]["gravity_m_per_s2"] = [0, 9.81, -1.0]

    case = build("buoyant_channel", tmp_path, edit)
    assert p0_expressions(case, "channel")["inlet"].endswith(
        '*((9.81)*pos().y() + (-1.0)*pos().z())"'
    )


def test_air_with_open_faces_starts_hydrostatic(tmp_path):
    # 0.12.1: initial p = rho_a g.x in every cell, the same expression as the faces' p0,
    # so p_rgh starts at 0 inside as on the open faces (a uniform p = 0 blew up a run)
    case = build("buoyant_channel", tmp_path)
    (name, entry) = FoamFile(case / "system/channel/setExprFieldsDict")["expressions"][0]
    assert name == "hydrostatic" and entry["field"] == "p"
    assert entry["expression"] == p0_expressions(case, "channel")["inlet"]
    assert "keepPatches" not in entry  # patch types and values are kept either way
    allrun = (case / "Allrun").read_text(encoding="utf-8")
    step = "runApplication -s channel setExprFields -region channel -time 0 || exit 1"
    assert step in allrun
    assert allrun.index("restore0Dir") < allrun.index(step) < allrun.index("getApplication")


def test_cases_without_open_faces_are_unchanged(tmp_path):
    case = build("heated_cavity", tmp_path)
    assert not (case / "system/cavity/setExprBoundaryFieldsDict").exists()
    assert not (case / "system/cavity/setExprFieldsDict").exists()
    assert "setExprBoundaryFields" not in (case / "Allrun").read_text(encoding="utf-8")
    assert "setExprFields" not in (case / "Allrun").read_text(encoding="utf-8")


def test_open_boundary_heat_includes_what_the_air_carries():
    raw, base = load_config(ROOT / "verification/buoyant_channel/case.yaml")
    cfg = RECIPE.Config.model_validate(raw)
    outs = {o.name: o for o in RECIPE.outputs(cfg)}
    assert outs["Q_inlet"].parts == ("Q_cond_inlet", "H_inlet", "H_amb_inlet")
    # H_amb = h_a sum(phi): with H, the heat carried relative to ambient air (0.13.0)
    amb = outs["H_amb_inlet"]
    assert (amb.file, amb.column) == (outs["m_inlet"].file, "sum(phi)")
    assert amb.scale == pytest.approx(1007.0 * (300.0 - 298.15))
    assert all(outs[n].steady_mean for n in ("m_inlet", "H_inlet", "H_amb_inlet"))
    assert not outs["Q_cond_inlet"].steady_mean  # wallHeatFlux: write times only
    assert outs["H_inlet"].scale == -1.0  # sum(phi h) is outwards; Q is inwards
    assert outs["m_outlet"].column == "sum(phi)"
    assert outs["Q_walls"].parts == ()  # walls as before
    spec = settle_spec(cfg, list(outs.values()))
    assert "postProcessing/channel/H_outlet/0/surfaceFieldValue.dat - 2" in spec
    assert "m_outlet" not in spec  # watched through H
    q = [line for line in spec.splitlines() if "wallHeatFlux" in line]
    assert all(line.endswith(" mean") for line in q if " inlet " in line or " outlet " in line)
    assert any(" walls " in line and not line.endswith(" mean") for line in q)


def test_open_domain_face_in_stl_mode(tmp_path):
    def edit(raw):  # heated_cube: a solid cube in air; open the top of the box
        raw["boundaries"]["walls"]["where"]["domain"] = ["x-", "x+", "y-", "y+", "z-"]
        raw["boundaries"]["top"] = {"where": {"domain": "z+"}, "condition": {"type": "open"}}
        raw["physics"]["gravity_m_per_s2"] = [0, 0, -9.81]
        raw["physics"]["ambient"] = {"T_K": 300.0}

    case = build("heated_cube", tmp_path, edit)
    assert bc(case, "air", "p_rgh", "top")["type"] == "prghTotalPressure"
    assert bc(case, "cube", "T", "top")["type"] == "zeroGradient"  # a solid's piece
    assert list(p0_expressions(case, "air")) == ["top"]
    assert not (case / "system/cube/setExprBoundaryFieldsDict").exists()
    assert (case / "system/air/setExprFieldsDict").exists()
    assert not (case / "system/cube/setExprFieldsDict").exists()


def test_open_needs_an_ambient(tmp_path):
    def edit(raw):
        del raw["physics"]["ambient"]

    with pytest.raises(RecipeError, match="physics.ambient"):
        build("buoyant_channel", tmp_path, edit)


def test_open_on_a_solid_is_rejected(tmp_path):
    def edit(raw):
        raw["boundaries"]["hot"]["condition"] = {"type": "open"}

    with pytest.raises(RecipeError, match=r"boundaries\.hot\.condition: open needs a fluid"):
        build("conjugate_cavity", tmp_path, edit)


def test_open_domain_face_in_stl_mode_is_watched(tmp_path):
    # 0.13.3: stl domain faces may not exist after meshing, so they're marked optional
    # (no file: settled) instead of left out; the flows through them are means
    def edit(raw):
        raw["boundaries"]["walls"]["where"]["domain"] = ["x-", "x+", "y-", "y+", "z-"]
        raw["boundaries"]["top"] = {"where": {"domain": "z+"}, "condition": {"type": "open"}}
        raw["physics"]["gravity_m_per_s2"] = [0, 0, -9.81]
        raw["physics"]["ambient"] = {"T_K": 300.0}
        raw["run"]["convergence"]["stop_when_settled"] = {"T_K": 0.01, "Q_W": 0.02}

    case = build("heated_cube", tmp_path, edit)
    lines = (case / "system/settle").read_text().splitlines()
    assert "postProcessing/air/H_top/0/surfaceFieldValue.dat - 2 0.02 mean optional" in lines
    # the heat conducted through it too (0.14.1): it swings with the plume
    assert "postProcessing/air/Q_air/0/wallHeatFlux.dat top 5 0.02 mean optional" in lines
    assert "postProcessing/air/T_top_air/0/surfaceFieldValue.dat - 2 0.01 optional" in lines
    assert not any("m_top" in line for line in lines)  # watched through H
    # a boundary whose name starts with m is a surface, not a region's max or mean
    raw, base = load_config(ROOT / "verification/heated_cube/case.yaml")
    edit(raw)
    raw["boundaries"]["mounting"] = raw["boundaries"].pop("walls")
    raw["boundaries"]["mounting"]["condition"] = {"type": "adiabatic"}
    case = RECIPE.generate(raw, tmp_path / "m", git=GIT, base_dir=base)
    spec = (case / "system/settle").read_text()
    assert "T_mounting_air/0/surfaceFieldValue.dat - 2 0.01 optional" in spec
    assert not any("_to_" in line for line in lines)  # interfaces: the regions' T cover them
