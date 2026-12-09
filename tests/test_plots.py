"""Cut plots (cht-steady 0.19.0): planes sampled at the end of the run (one surfaces
function object per region), read back from legacy VTK and drawn as PNGs. The recorded
composite_wall_stl run holds two planes, checked here against the exact solution."""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest
from foamlib import FoamFile
from typer.testing import CliRunner

from foamtools.cli import app
from foamtools.config.load import load_config
from foamtools.recipes import RecipeError, get_recipe
from foamtools.results.fixture import trim_case
from foamtools.results.plots import draw_planes, read_planes, read_vtk

ROOT = Path(__file__).resolve().parents[1]
PROBLEM = ROOT / "verification" / "composite_wall_stl"
RUN = ROOT / "tests" / "data" / "composite_wall_stl_run"
GIT = {"commit": "0" * 40, "dirty": False}
runner = CliRunner()


def _exact():
    path = ROOT / "verification" / "composite_wall" / "analytic.py"
    spec = importlib.util.spec_from_file_location("cw_for_plots", path)
    cw = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = cw  # its dataclass looks itself up there
    spec.loader.exec_module(cw)
    p = cw.Params()
    flux = p.q_vol * p.L_A
    t_bi = p.T0 + flux * p.L_B / p.k_B
    t_ai = t_bi + flux * p.R_contact

    def profile(x):
        heater = t_ai + p.q_vol / (2 * p.k_A) * (p.L_A**2 - x**2)
        return np.where(x < p.L_A, heater, p.T0 + flux * (p.L_A + p.L_B - x) / p.k_B)

    return profile


def _build(tmp_path, edit=None):
    raw, base = load_config(PROBLEM / "case.yaml")
    raw = copy.deepcopy(raw)
    if edit:
        edit(raw)
    return get_recipe("cht-steady").generate(raw, tmp_path / "c", git=GIT, base_dir=base)


def test_a_surfaces_function_object_per_region(tmp_path):
    functions = FoamFile(_build(tmp_path) / "system" / "controlDict")["functions"]
    assert {"plots_heater", "plots_spreader"} <= set(functions)
    fo = functions["plots_heater"]
    assert fo["type"] == "surfaces" and list(fo["libs"]) == ["sampling"]
    assert fo["region"] == "heater" and fo["writeControl"] == "onEnd"
    assert fo["surfaceFormat"] == "vtk" and list(fo["fields"]) == ["T"]
    assert fo["sampleScheme"] == "cell"
    vtk = fo["formatOptions"]["vtk"]
    assert vtk["format"] == "ascii" and vtk["legacy"] is True
    along = fo["surfaces"]["along"]
    assert along["type"] == "cuttingPlane" and along["interpolate"] is False
    assert list(along["normal"]) == [0, 1, 0]
    assert list(along["point"]) == pytest.approx([0.015, 0.00025, 0.00025])
    assert list(fo["surfaces"]["across"]["point"]) == pytest.approx([0.0101, 0.00025, 0.00025])


def test_no_plots_no_function_objects(tmp_path):
    case = _build(tmp_path, lambda raw: raw.pop("plots"))
    functions = FoamFile(case / "system" / "controlDict")["functions"]
    assert not any(name.startswith("plots_") for name in functions)


@pytest.mark.parametrize(
    "planes, message",
    [
        ([{"name": "a", "normal": "x", "at_m": 0.05}], "plots.planes.0.at_m: 0.05 m is outside"),
        ([{"name": "a", "normal": "y", "at_m": 1e-4}] * 2, "plots.planes.1.name: a twice"),
        ([{"name": "a", "normal": "w", "at_m": 0.01}], "plots.planes.0.normal"),
    ],
)
def test_bad_planes_are_rejected(tmp_path, planes, message):
    with pytest.raises(RecipeError) as err:
        _build(tmp_path, lambda raw: raw.update(plots={"planes": planes}))
    assert message in str(err.value)


def test_recorded_planes_match_the_exact_solution():
    """Along the wall every cut face holds its cell's T, at the face's own x (cells are
    cut through their centres): within the problem's 0.01 K. The plane across cuts one
    cell off its centre: its value is that cell's, the exact T at the cell centre
    (10.25 mm), half a cell's gradient from the exact T on the plane (10.1 mm)."""
    exact = _exact()
    planes = {p.name: p for p in read_planes(RUN)}
    assert set(planes) == {"along", "across"}
    along = planes["along"]
    assert sorted(p.region for p in along.pieces) == ["heater", "spreader"]
    for piece in along.pieces:
        x = piece.centroids()[:, 0]
        err = piece.values["T"] - exact(x)
        assert np.abs(err).max() < 2e-3, (piece.region, np.abs(err).max())
    covered = np.concatenate([p.centroids()[:, 0] for p in along.pieces])
    assert len(covered) == 60 and covered.min() == pytest.approx(0.00025, abs=1e-8)
    (piece,) = planes["across"].pieces
    assert piece.region == "spreader" and len(piece.polygons) == 1
    t = float(piece.values["T"][0])
    assert t == pytest.approx(float(exact(np.array(0.01025))), abs=1e-4)
    assert abs(t - float(exact(np.array(0.0101)))) > 0.04  # the cell's, not the plane's


def test_read_vtk_by_hand(tmp_path):
    f = tmp_path / "p.vtk"
    f.write_text(
        "# vtk DataFile Version 2.0\nx\nASCII\nDATASET POLYDATA\nFIELD FieldData 1\n"
        "TimeValue 1 1 float\n5\nPOINTS 5 float\n0 0 0 1 0 0 1 1 0 0 1 0 2 0 0\n"
        "POLYGONS 2 9\n4 0 1 2 3\n3 1 4 2\nCELL_DATA 2\nFIELD FieldData 1\nT 1 2 float\n"
        "300 310\n",
        encoding="utf-8",
    )
    points, polygons, fields = read_vtk(f)
    assert points.shape == (5, 3) and [list(p) for p in polygons] == [[0, 1, 2, 3], [1, 4, 2]]
    assert list(fields["T"]) == [300, 310]


def test_draw_and_the_plot_command(tmp_path):
    written = draw_planes(read_planes(RUN), {"along": ("y", 0.00025)}, tmp_path, "t")
    assert [p.name for p in written] == ["across.png", "along.png"]
    assert all(p.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" for p in written)
    result = runner.invoke(app, ["plot", str(RUN), "--out", str(tmp_path / "cli")])
    assert result.exit_code == 0, result.output
    assert "along.png  (60 faces, 50.07 to 62.65 degC)" in result.output
    empty = ROOT / "tests" / "data" / "face_source_wall_run"
    result = runner.invoke(app, ["plot", str(empty), "--out", str(tmp_path / "none")])
    assert result.exit_code == 1 and "the config has no plots: planes" in result.output


def test_fixtures_keep_the_planes(tmp_path):
    out = tmp_path / "f"
    written = trim_case(RUN, out, write_every=500)
    kept = sorted(p.relative_to(out).as_posix() for p in written if p.suffix == ".vtk")
    assert kept == [
        "postProcessing/plots_heater/2000/along.vtk",
        "postProcessing/plots_spreader/2000/across.vtk",
        "postProcessing/plots_spreader/2000/along.vtk",
    ]
