"""cht-steady 0.14.0: sealed fluid regions in stl mode (an enclosure's internal air),
built from verification/sealed_cavity without OpenFOAM."""

from __future__ import annotations

import copy
import re
import subprocess
from pathlib import Path

import pytest
from foamlib import FoamFieldFile, FoamFile

from foamtools.config.load import load_config
from foamtools.recipes import RecipeError, get_recipe

ROOT = Path(__file__).resolve().parents[2]
PROBLEM = ROOT / "verification" / "sealed_cavity"
GIT = {"commit": "0" * 40, "dirty": False}


@pytest.fixture
def raw():
    return load_config(PROBLEM / "case.yaml")[0]


def build(raw, tmp_path, name="sc"):
    return get_recipe("cht-steady").generate(raw, tmp_path / name, git=GIT, base_dir=PROBLEM)


@pytest.fixture
def case(raw, tmp_path):
    return build(raw, tmp_path)


def test_both_fluids_are_fluid_regions_and_seeded(case):
    props = FoamFile(case / "constant" / "regionProperties")["regions"]
    assert list(props) == ["fluid", ["cavity", "outside"], "solid", ["cap", "wall"]]
    seeds = FoamFile(case / "system" / "snappyHexMeshDict")["castellatedMeshControls"][
        "locationsInMesh"
    ]
    assert sorted(name for _, name in seeds) == ["cap", "cavity", "outside", "wall"]


def test_open_face_skips_the_sealed_fluid(case):
    outside = FoamFieldFile(case / "0.orig/outside/p_rgh").boundary_field
    cavity = FoamFieldFile(case / "0.orig/cavity/p_rgh").boundary_field
    assert outside["top"]["type"] == "prghTotalPressure"
    assert cavity["top"]["type"] == "fixedFluxPressure"  # a wall: no pressure level
    assert FoamFieldFile(case / "0.orig/cavity/U").boundary_field["top"]["type"] == "noSlip"
    # domain faces that aren't open still apply to the sealed air
    T = FoamFieldFile(case / "0.orig/cavity/T").boundary_field
    assert T["cold"]["type"] == "fixedValue" and T["bottom"]["type"] == "zeroGradient"
    # the sealed air has its pressure reference, and no open-face set-up
    simple = FoamFile(case / "system/cavity/fvSolution")["SIMPLE"]
    assert simple["pRefCell"] == 0 and simple["pRefValue"] == 0
    assert not (case / "system/cavity/setExprBoundaryFieldsDict").exists()
    assert not (case / "system/cavity/setExprFieldsDict").exists()
    assert (case / "system/outside/setExprBoundaryFieldsDict").exists()


def test_open_face_outputs_belong_to_the_outside_air(raw):
    recipe = get_recipe("cht-steady")
    outs = {o.name: o for o in recipe.outputs(recipe.validate(raw))}
    assert outs["m_top"].region == "outside" and outs["H_top"].region == "outside"
    assert outs["Q_hot"].parts == ("Q_hot_wall", "Q_hot_cap", "Q_hot_cavity", "Q_hot_outside")


def test_allrun_checks_which_fluid_touches_the_open_face(case, raw, tmp_path):
    allrun = (case / "Allrun").read_text(encoding="utf-8")
    assert "regions.cavity is sealed but touches open boundary top" in allrun
    assert "regions.outside touches no open boundary" in allrun
    # after the region checks, before the open faces are set
    assert allrun.index("checkMesh -region outside") < allrun.index("patch_faces cavity top")
    assert allrun.index("patch_faces cavity top") < allrun.index("setExprBoundaryFields")
    # no sealed fluid: no check (and no change to such cases' Allrun)
    plain = copy.deepcopy(raw)
    del plain["regions"]["cavity"]["sealed"]
    del plain["regions"]["outside"]
    plain["boundaries"]["top"]["condition"] = {"type": "adiabatic"}
    other = build(plain, tmp_path, "plain")
    assert "patch_faces" not in (other / "Allrun").read_text(encoding="utf-8")


def test_validation(raw, tmp_path):
    both = copy.deepcopy(raw)
    del both["regions"]["cavity"]["sealed"]
    with pytest.raises(RecipeError, match="cavity, outside: stl mode takes one fluid"):
        build(both, tmp_path, "a")
    none = copy.deepcopy(raw)
    none["regions"]["outside"]["sealed"] = True
    with pytest.raises(RecipeError, match="boundaries.top: open boundaries, inlets and surfaces"):
        build(none, tmp_path, "b")
    solid = copy.deepcopy(raw)
    solid["regions"]["wall"]["sealed"] = True
    with pytest.raises(RecipeError, match="regions.wall.sealed: only a fluid"):
        build(solid, tmp_path, "c")


def test_sealed_is_for_stl_mode(tmp_path):
    raw = load_config(ROOT / "verification" / "heated_cavity" / "case.yaml")[0]
    fluid = next(n for n, r in raw["regions"].items() if r["type"] == "fluid")
    raw["regions"][fluid]["sealed"] = True
    with pytest.raises(RecipeError, match=rf"regions.{fluid}.sealed: for stl mode"):
        get_recipe("cht-steady").generate(raw, tmp_path / "hc", git=GIT)


BOUNDARY = """\
FoamFile {{ version 2.0; format ascii; class polyBoundaryMesh; object boundary; }}
3
(
    hot
    {{
        type            wall;
        inGroups        1(wall);
        nFaces          32;
        startFace       100;
    }}
    top
    {{
        type            {top_type};
        nFaces          {top};
        startFace       132;
    }}
    cold
    {{
        type            wall;
        nFaces          7;
        startFace       132;
    }}
)
"""


def _check_script(case: Path) -> str:
    """The Allrun's sealed-fluid check, on its own."""
    text = (case / "Allrun").read_text(encoding="utf-8")
    start = text.index("patch_faces() {")
    end = text.index("\nrunApplication", start)
    return text[start:end] + "\necho checked\n"


def _bash():
    from tests.test_settle import BASH  # a bash that works on Windows too

    return BASH


@pytest.mark.parametrize(
    ("cavity_top", "outside_top", "ok", "message"),
    [
        (0, 96, True, "checked"),
        (None, 96, True, "checked"),  # the patch isn't in the region at all
        (5, 96, False, "regions.cavity is sealed but touches open boundary top (5 faces)"),
        (0, 0, False, "regions.outside touches no open boundary"),
    ],
)
def test_sealed_check_reads_face_counts(case, tmp_path, cavity_top, outside_top, ok, message):
    bash = _bash()
    if bash is None:
        pytest.skip("needs bash")
    work = tmp_path / "run"
    for region, top in (("cavity", cavity_top), ("outside", outside_top)):
        mesh = work / "constant" / region / "polyMesh"
        mesh.mkdir(parents=True)
        text = BOUNDARY.format(top=top or 0, top_type="wall" if region == "cavity" else "patch")
        if top is None:
            text = re.sub(r"    top\n    \{[^}]*\}\n", "", text)
        (mesh / "boundary").write_text(text, encoding="utf-8", newline="\n")
    script = work / "check.sh"
    script.write_text(_check_script(case), encoding="utf-8", newline="\n")
    done = subprocess.run([bash, "check.sh"], cwd=work, capture_output=True, text=True)
    assert (done.returncode == 0) == ok, done.stdout + done.stderr
    assert message in done.stdout
