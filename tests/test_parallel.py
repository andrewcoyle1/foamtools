"""run.parallel: what cht-steady builds for a parallel run."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from foamlib import FoamFile

from foamtools.config.load import load_config
from foamtools.recipes import RecipeError, get_recipe

ROOT = Path(__file__).resolve().parents[1]
GIT = {"commit": "0" * 40, "dirty": False}


def build(problem: str, tmp_path: Path, processes: int | None) -> Path:
    raw, base = load_config(ROOT / "verification" / problem / "case.yaml")
    raw = copy.deepcopy(raw)
    raw["run"].pop("parallel", None)
    if processes is not None:
        raw["run"]["parallel"] = {"processes": processes}
    return get_recipe("cht-steady").generate(raw, tmp_path / problem, git=GIT, base_dir=base)


@pytest.mark.parametrize("problem", ["composite_wall", "heated_cavity", "conjugate_cavity_stl"])
def test_every_region_gets_a_decomposition(problem, tmp_path):
    case = build(problem, tmp_path, 4)
    regions = [r for r in FoamFile(case / "constant/regionProperties")["regions"][1::2]]
    names = [n for group in regions for n in group]
    for folder in ["", *names]:  # decomposePar -allRegions reads each region's own
        d = FoamFile(case / "system" / folder / "decomposeParDict")
        assert d["numberOfSubdomains"] == 4 and d["method"] == "scotch"


def test_allrun_decomposes_solves_and_reconstructs(tmp_path):
    lines = (build("composite_wall", tmp_path, 4) / "Allrun").read_text().splitlines()
    steps = [line for line in lines if line.startswith(("runApplication", "runParallel"))]
    assert steps[-3:] == [
        "runApplication decomposePar -allRegions -force || exit 1",
        "runParallel $(getApplication) || exit 1",
        "runApplication reconstructPar -allRegions || exit 1",
    ]


def test_serial_has_no_decomposition(tmp_path):
    case = build("composite_wall", tmp_path, None)
    assert not list(case.glob("system/**/decomposeParDict"))
    assert "runApplication $(getApplication) || exit 1" in (case / "Allrun").read_text()
    assert "runParallel" not in (case / "Allrun").read_text()


def test_one_process_is_not_parallel(tmp_path):
    with pytest.raises(RecipeError, match="at least 2"):
        build("composite_wall", tmp_path, 1)
