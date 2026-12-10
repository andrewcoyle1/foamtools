"""Perforated plates (cht-steady 0.25.0, Flow Simulation's Perforated Plate): a porous baffle
(createBaffles, p_rgh porousBafflePressure) one cell inside an open face or a fan inlet. No
solver here: verification/perforated_column runs one."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from foamlib import FoamFile

from foamtools.config.load import load_config
from foamtools.recipes import RecipeError, get_recipe

ROOT = Path(__file__).resolve().parents[1]
COLUMN = ROOT / "verification" / "perforated_column"
FAN = ROOT / "verification" / "fan_channel"
SEALED = ROOT / "verification" / "sealed_cavity"
GIT = {"commit": "0" * 40, "dirty": False}


def _build(problem, tmp_path, change=None):
    cfg, base = load_config(problem / "case.yaml")
    cfg = copy.deepcopy(cfg)
    if change:
        change(cfg)
    return get_recipe("cht-steady").generate(cfg, tmp_path / "c", git=GIT, base_dir=base)


def _baffles(case, region):
    return FoamFile(case / "system" / region / "createBafflesDict")


def test_plate_on_an_open_face_is_a_porous_baffle(tmp_path):
    case = _build(COLUMN, tmp_path)
    d = _baffles(case, "column")
    assert d["internalFacesOnly"] is True
    b = d["baffles"]["outlet_plate_y_plus"]
    assert b["type"] == "searchableSurface" and b["surface"] == "plate"
    # one cell (1 m / 200) inside the y+ face, across the whole face
    assert list(b["origin"]) == pytest.approx([0.0, 0.995, 0.0])
    assert list(b["span"]) == pytest.approx([0.001, 0.0, 0.001])
    master, slave = b["patches"]["master"], b["patches"]["slave"]
    assert (master["name"], master["neighbourPatch"]) == (
        "outlet_plate_y_plus_half0",
        "outlet_plate_y_plus_half1",
    )
    assert master["type"] == slave["type"] == "cyclic"
    for half in (master, slave):
        jump = half["patchFields"]["p_rgh"]
        assert jump["type"] == "porousBafflePressure"
        assert jump["patchType"] == "cyclic"
        assert (jump["D"], jump["I"], jump["length"]) == (0, 2.5, 1.0)
        assert jump["uniformJump"] is False
    allrun = (case / "Allrun").read_text(encoding="utf-8")
    baffles = allrun.index("createBaffles -region column -overwrite")
    assert allrun.index("restore0Dir") < baffles < allrun.index("setExprBoundaryFields")
    assert "for p in outlet_plate_y_plus_half0; do" in allrun
    assert "has no faces" in allrun


def test_no_plate_no_baffles(tmp_path):
    case = _build(FAN, tmp_path)
    assert not (case / "system" / "channel" / "createBafflesDict").exists()
    assert "createBaffles" not in (case / "Allrun").read_text(encoding="utf-8")


def test_plate_on_a_fan_inlet(tmp_path):
    def change(cfg):
        cfg["boundaries"]["inlet"]["condition"]["perforated_plate"] = {"loss_coefficient": 4}

    case = _build(FAN, tmp_path, change)
    b = _baffles(case, "channel")["baffles"]["inlet_plate_y_minus"]
    cfg = load_config(FAN / "case.yaml")[0]
    (x0, y0, z0), (x1, y1, z1) = cfg["regions"]["channel"]["box_m"]
    ny = cfg["regions"]["channel"]["cells"][1]
    assert list(b["origin"]) == pytest.approx([x0, y0 + (y1 - y0) / ny, z0])
    assert b["patches"]["master"]["patchFields"]["p_rgh"]["I"] == 4


def test_plate_on_an_stl_domain_face_is_in_the_outside_air(tmp_path):
    def change(cfg):
        cfg["boundaries"]["top"]["condition"]["perforated_plate"] = {"loss_coefficient": 1.5}

    case = _build(SEALED, tmp_path, change)
    assert not (case / "system" / "cavity" / "createBafflesDict").exists()
    b = _baffles(case, "outside")["baffles"]["top_plate_y_plus"]
    assert list(b["origin"]) == pytest.approx([0.0, 0.08 - 0.000625, 0.0])
    assert list(b["span"]) == pytest.approx([0.06, 0.0, 0.000625])
    assert "createBaffles -region outside -overwrite" in (case / "Allrun").read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize(
    "plate, message",
    [
        ({"loss_coefficient": 0}, "greater than 0"),
        ({}, "loss_coefficient"),
        ({"loss_coefficient": 2, "free_area_ratio": 0.5}, "free_area_ratio"),
    ],
)
def test_bad_plates_are_refused(tmp_path, plate, message):
    def change(cfg):
        cfg["boundaries"]["outlet"]["condition"]["perforated_plate"] = plate

    with pytest.raises((RecipeError, ValueError), match=message):
        _build(COLUMN, tmp_path, change)


def test_plates_only_on_open_faces_and_fans(tmp_path):
    def change(cfg):
        cfg["boundaries"]["inlet"]["condition"] = {
            "type": "velocity_inlet",
            "speed_m_per_s": 2.0,
            "T_K": 310.0,
            "perforated_plate": {"loss_coefficient": 2},
        }

    with pytest.raises((RecipeError, ValueError), match="perforated_plate"):
        _build(COLUMN, tmp_path, change)
