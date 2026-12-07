"""Solid regions without an STL (cht-steady 0.10.0): the space around point_inside_m
that the other regions' STLs and the domain enclose (no OpenFOAM).

The physics is checked by verification/composite_wall_fill; these pin the files and
the config checks.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from foamlib import FoamFile

from foamtools.config.load import load_config
from foamtools.recipes import RecipeError, get_recipe

ROOT = Path(__file__).resolve().parents[1]
GIT = {"commit": "0" * 40, "dirty": False}
RECIPE = get_recipe("cht-steady")


def build(tmp_path: Path, edit=None) -> Path:
    raw, base = load_config(ROOT / "verification/composite_wall_fill/case.yaml")
    if edit is not None:
        edit(raw)
    return RECIPE.generate(raw, tmp_path / "case", git=GIT, base_dir=base)


def test_the_region_is_seeded_by_its_point_and_has_no_surface(tmp_path):
    case = build(tmp_path)
    snappy = FoamFile(case / "system/snappyHexMeshDict")
    seeds = {name: list(p) for p, name in snappy["castellatedMeshControls", "locationsInMesh"]}
    assert seeds["gap"] == [0.01125, 0.00025, 0.00025]  # as given, not computed
    assert set(seeds) == {"heater", "gap", "spreader"}
    assert "gap.stl" not in snappy["geometry"]
    assert "gap" not in snappy["castellatedMeshControls", "refinementSurfaces"]
    assert not (case / "constant/triSurface/gap.stl").exists()
    regions = FoamFile(case / "constant/regionProperties")["regions"]
    assert sorted(regions[3]) == ["gap", "heater", "spreader"]
    # a solid like any other once split: thermo, coupled walls to both neighbours
    T = FoamFile(case / "0.orig/gap/T")["boundaryField"]
    assert "gap_to_heater" in T and "gap_to_spreader" in T


def test_3d_feature_edges_only_for_stl_bodies(tmp_path):
    def edit(raw):  # 4 cells across in y and z: 3D, so feature edges are extracted
        raw["geometry"]["domain"]["max_m"] = [0.03, 0.002, 0.002]
        raw["regions"]["gap"]["point_inside_m"] = [0.01125, 0.00075, 0.00075]
        raw["boundaries"]["sides"]["condition"] = {"type": "adiabatic"}

    case = build(tmp_path, edit)
    extract = FoamFile(case / "system/surfaceFeatureExtractDict")
    assert set(extract.keys()) == {"heater.stl", "spreader.stl"}


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda r: r["regions"]["gap"].pop("point_inside_m"), r"regions\.gap: .*stl .*or"),
        (
            lambda r: r["regions"]["heater"].__setitem__(
                "point_inside_m", [0.005, 0.00025, 0.00025]
            ),
            r"regions\.heater: .*not both",
        ),
        (
            lambda r: r["regions"]["gap"].__setitem__("point_inside_m", [0.05, 0.00025, 0.00025]),
            r"regions\.gap\.point_inside_m: outside geometry\.domain",
        ),
        (
            lambda r: r["regions"]["gap"].__setitem__("mesh", {"level": [1, 1]}),
            r"regions\.gap\.mesh: refinement levels need an STL",
        ),
    ],
)
def test_config_errors_name_the_key(tmp_path, edit, message):
    with pytest.raises(RecipeError, match=message):
        build(tmp_path, edit)


def test_max_cells_sets_snappys_limits(tmp_path):
    """mesh.max_cells (0.10.0): snappyHexMesh's cell limit; 2 000 000 when not given."""
    default = FoamFile(build(tmp_path / "a") / "system/snappyHexMeshDict")
    assert default["castellatedMeshControls", "maxGlobalCells"] == 2000000

    def edit(raw):
        raw["mesh"]["max_cells"] = 3500000

    c = FoamFile(build(tmp_path / "b", edit) / "system/snappyHexMeshDict")
    assert c["castellatedMeshControls", "maxGlobalCells"] == 3500000
    assert c["castellatedMeshControls", "maxLocalCells"] == 3500000


def test_every_region_has_an_entry_for_each_stl_solids_patch(tmp_path):
    """0.10.1: snappy can leave a patch named after an STL solid inside another region
    (a sliver of the solid lost in castellation); every region needs an entry for it."""
    case = build(tmp_path)
    for region in ("heater", "gap", "spreader"):
        T = FoamFile(case / f"0.orig/{region}/T")["boundaryField"]
        for stl_solid in ("heater", "spreader"):
            assert T[stl_solid]["type"] == "zeroGradient"
        assert "gap" not in T  # no STL, so no surface patch
