"""mesh.refinement_offset / refinement_ratio: what refined cases contain (no OpenFOAM).

The rule (cht-steady 0.7.0): offset k refines by ratio**k (ratio 2 when not given).
Blocks mode multiplies every region's cell counts; stl mode divides the background
cell size. Axes one cell thick (2D and 1D cases) stay one cell. Offset 0 builds the
given mesh exactly, which tests/test_build_fingerprints.py checks byte for byte.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from foamlib import FoamFile

from foamtools.config.load import load_config
from foamtools.provenance import read_provenance
from foamtools.recipes import RecipeError, get_recipe

ROOT = Path(__file__).resolve().parents[1]
GIT = {"commit": "0" * 40, "dirty": False}


def build(problem: str, tmp_path: Path, offset: int, ratio: float | None) -> Path:
    raw, base = load_config(ROOT / "verification" / problem / "case.yaml")
    raw.setdefault("mesh", {})["refinement_offset"] = offset
    if ratio is not None:
        raw["mesh"]["refinement_ratio"] = ratio
    out = tmp_path / f"{problem}_{offset}_{ratio}"
    return get_recipe("cht-steady").generate(raw, out, git=GIT, base_dir=base)


def block_cells(case: Path, mesh_dict: str = "system/blockMeshDict") -> dict[str, list[int]]:
    """{zone: cell counts} from a blockMeshDict's blocks list."""
    blocks = FoamFile(case / mesh_dict)["blocks"]
    found = {}
    for i, item in enumerate(blocks):
        if item == "hex":
            found[blocks[i + 2]] = list(blocks[i + 3])
    return found


def background_cells(case: Path) -> list[int]:
    blocks = FoamFile(case / "system/blockMeshDict")["blocks"]
    return list(blocks[2])


# -- blocks mode ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ratio", "offset", "cavity", "solid"),
    [
        (1.5, -1, [53, 53, 1], [11, 53, 1]),  # 80 / 1.5 = 53.3, 16 / 1.5 = 10.7
        (1.5, 0, [80, 80, 1], [16, 80, 1]),
        (1.5, 1, [120, 120, 1], [24, 120, 1]),
        (1.5, 2, [180, 180, 1], [36, 180, 1]),
        (2.0, -1, [40, 40, 1], [8, 40, 1]),
        (2.0, 0, [80, 80, 1], [16, 80, 1]),
        (2.0, 1, [160, 160, 1], [32, 160, 1]),
        (2.0, 2, [320, 320, 1], [64, 320, 1]),
        (None, 1, [160, 160, 1], [32, 160, 1]),  # no ratio given: 2
    ],
)
def test_blocks_counts_scale_and_the_thin_axis_stays_one_cell(
    tmp_path, ratio, offset, cavity, solid
):
    # conjugate_cavity: a solid wall beside the air cavity, sharing the x face
    case = build("conjugate_cavity", tmp_path, offset, ratio)
    cells = block_cells(case)
    assert sorted(cells.values()) == sorted([cavity, solid])
    # the shared face still has matching counts along y and z
    assert len({tuple(c[1:]) for c in cells.values()}) == 1


@pytest.mark.parametrize(("offset", "expected"), [(-1, [5, 27, 8]), (1, [12, 60, 18])])
def test_1d_blocks_case_keeps_two_thin_axes(tmp_path, offset, expected):
    # air_gap: three regions in a row, [8|40|12] x 1 x 1
    case = build("air_gap", tmp_path, offset, 1.5)
    cells = block_cells(case)
    assert sorted(c[0] for c in cells.values()) == sorted(expected)
    assert all(c[1:] == [1, 1] for c in cells.values())


def test_single_region_blocks_case_refines_its_own_mesh_dict(tmp_path):
    case = build("convective_slab", tmp_path, 1, 1.5)
    assert block_cells(case, "system/slab/blockMeshDict") == {"slab": [60, 1, 1]}


def test_coarsening_below_two_cells_is_rejected(tmp_path):
    with pytest.raises(RecipeError, match="fewer than 2 cells"):
        build("air_gap", tmp_path, -3, 2.0)  # 8 / 8 = 1 cell in the first region


# -- stl mode ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ratio", "offset", "expected"),
    [
        (1.5, -1, [80, 80, 1]),
        (1.5, 0, [120, 120, 1]),
        (1.5, 1, [180, 180, 1]),
        (1.5, 2, [270, 270, 1]),
        (2.0, -1, [60, 60, 1]),
        (2.0, 0, [120, 120, 1]),
        (2.0, 1, [240, 240, 1]),
        (2.0, 2, [480, 480, 1]),
    ],
)
def test_stl_background_refines_and_the_2d_slab_stays_one_cell(tmp_path, ratio, offset, expected):
    case = build("annulus_conduction", tmp_path, offset, ratio)
    assert background_cells(case) == expected
    # still 2D: no feature edges, the slab's faces still empty
    assert not (case / "system/surfaceFeatureExtractDict").exists()
    boundary = dict(FoamFile(case / "system/blockMeshDict")["boundary"])
    assert boundary["sides"]["type"] == "empty"


@pytest.mark.parametrize(
    ("ratio", "offset", "n"),
    [(2.0, -1, 15), (2.0, 0, 30), (2.0, 1, 60), (2.0, 2, 120), (1.5, -1, 20), (1.5, 1, 45)],
)
def test_stl_3d_background_refines_on_every_axis(tmp_path, ratio, offset, n):
    case = build("heated_cube", tmp_path, offset, ratio)
    assert background_cells(case) == [n, n, n]


def test_stl_1d_case_keeps_two_thin_axes(tmp_path):
    # composite_wall_stl: 0.03 x 0.0005 x 0.0005 with 0.5 mm cells: thin in y and z
    case = build("composite_wall_stl", tmp_path, 2, 1.5)
    assert background_cells(case) == [135, 1, 1]


def test_snappy_levels_are_unchanged_by_refinement(tmp_path):
    # levels are relative to the background cell, so they refine with it
    a = FoamFile(build("heated_cube", tmp_path, 0, 2.0) / "system/snappyHexMeshDict")
    b = FoamFile(build("heated_cube", tmp_path, 1, 2.0) / "system/snappyHexMeshDict")
    key = ("castellatedMeshControls", "refinementSurfaces")
    assert a[key] == b[key]


# -- snappy levels in 2D (cht-steady 0.8.1) ---------------------------------------------


def build_with(problem: str, tmp_path: Path, edit) -> Path:
    raw, base = load_config(ROOT / "verification" / problem / "case.yaml")
    edit(raw)
    return get_recipe("cht-steady").generate(raw, tmp_path / problem, git=GIT, base_dir=base)


def test_surface_level_in_2d_is_rejected_at_build_time(tmp_path):
    # snappyHexMesh would split the one-cell slab; checkMesh then failed on the Mac
    def edit(raw):
        raw["geometry"]["surfaces"]["inner"]["level"] = [2, 2]

    with pytest.raises(RecipeError, match=r"geometry\.surfaces\.inner\.level: .*2D"):
        build_with("annulus_conduction", tmp_path, edit)


def test_region_level_in_2d_is_rejected_at_build_time(tmp_path):
    def edit(raw):  # heated_rod: an STL solid region in a 2D slab
        raw["regions"]["rod"]["mesh"] = {"level": [1, 1]}

    with pytest.raises(RecipeError, match=r"regions\.rod\.mesh\.level: .*2D"):
        build_with("heated_rod", tmp_path, edit)


def test_levels_in_3d_still_build(tmp_path):
    def edit(raw):  # heated_cube is 3D: levels are fine there
        raw["regions"]["cube"]["mesh"] = {"level": [1, 1]}

    case = build_with("heated_cube", tmp_path, edit)
    refine = FoamFile(case / "system/snappyHexMeshDict")[
        "castellatedMeshControls", "refinementSurfaces", "cube", "level"
    ]
    assert list(refine) == [1, 1]


# -- config and provenance --------------------------------------------------------------


def test_ratio_must_be_above_one(tmp_path):
    with pytest.raises(RecipeError, match="refinement_ratio"):
        build("heated_cavity", tmp_path, 1, 1.0)


def test_refinement_is_recorded_and_an_unset_ratio_stays_null(tmp_path):
    prov = read_provenance(build("heated_cavity", tmp_path, 2, 1.5))
    assert prov["config"]["mesh"]["refinement_offset"] == 2
    assert prov["config"]["mesh"]["refinement_ratio"] == 1.5
    # null, so verify (which ignores null keys) still matches cases recorded before
    # the field existed
    prov0 = read_provenance(build("heated_cavity", tmp_path, 0, None))
    assert prov0["config"]["mesh"]["refinement_ratio"] is None
