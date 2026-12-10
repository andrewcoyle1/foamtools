"""Inlets (cht-steady 0.23.0, Flow Simulation's Inlet Velocity and Inlet Mass Flow):
the boundary conditions written, the outputs reported, what's refused. No solver here:
verification/forced_channel and forced_channel_mass run them."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from foamlib import FoamFieldFile

from foamtools.config.load import load_config
from foamtools.recipes import RecipeError, get_recipe

ROOT = Path(__file__).resolve().parents[1]
VELOCITY = ROOT / "verification" / "forced_channel"
MASS = ROOT / "verification" / "forced_channel_mass"
GIT = {"commit": "0" * 40, "dirty": False}


def _build(problem, tmp_path, change=None):
    cfg, base = load_config(problem / "case.yaml")
    cfg = copy.deepcopy(cfg)
    if change:
        change(cfg)
    return get_recipe("cht-steady").generate(cfg, tmp_path / "c", git=GIT, base_dir=base)


def _bc(case, field):
    return FoamFieldFile(case / "0.orig" / "channel" / field).boundary_field["inlet"]


def test_velocity_inlet_conditions(tmp_path):
    case = _build(VELOCITY, tmp_path)
    U = _bc(case, "U")
    assert U["type"] == "surfaceNormalFixedValue"
    assert float(U["refValue"]) == pytest.approx(-0.05)  # negative: into the domain
    assert _bc(case, "T")["type"] == "fixedValue"
    assert float(_bc(case, "T")["value"]) == 300.0
    assert _bc(case, "p_rgh")["type"] == "fixedFluxPressure"
    assert _bc(case, "p")["type"] == "calculated"


def test_mass_flow_inlet_conditions(tmp_path):
    case = _build(MASS, tmp_path)
    U = _bc(case, "U")
    assert U["type"] == "flowRateInletVelocity"
    assert "massFlowRate" in U
    text = (case / "0.orig" / "channel" / "U").read_text(encoding="utf-8")
    assert "massFlowRate    constant 2e-07;" in text or "massFlowRate constant 2e-07;" in text


def test_inlet_outputs_and_settle(tmp_path):
    recipe = get_recipe("cht-steady")
    cfg = recipe.validate(load_config(VELOCITY / "case.yaml")[0])
    outs = {o.name: o for o in recipe.outputs(cfg)}
    for name in ("m_inlet", "H_inlet", "H_amb_inlet", "Q_cond_inlet", "Q_inlet", "p_inlet"):
        assert name in outs, name
    assert outs["p_inlet"].unit == "Pa" and outs["p_inlet"].column == "areaAverage(p)"
    case = _build(VELOCITY, tmp_path)
    settle = (case / "system" / "settle").read_text(encoding="utf-8")
    assert "p_inlet" not in settle  # pressure isn't watched
    assert "T_inlet" not in settle  # fixed by the condition
    assert "H_inlet" in settle and "H_outlet" in settle
    control = (case / "system" / "controlDict").read_text(encoding="utf-8")
    assert "p_inlet" in control


def _no_open(cfg):
    cfg["boundaries"]["outlet"]["condition"] = {"type": "wall"}


def _radiating(cfg):
    cfg["physics"]["radiation"] = {"model": "fvDOM"}


@pytest.mark.parametrize(
    "change, message",
    [(_no_open, "needs an open boundary"), (_radiating, "radiation in the air")],
)
def test_inlets_refused(tmp_path, change, message):
    with pytest.raises((RecipeError, ValueError), match=message):
        _build(VELOCITY, tmp_path, change)


def test_inlet_on_a_solid_is_refused():
    raw, _ = load_config(ROOT / "verification" / "composite_wall" / "case.yaml")
    raw = copy.deepcopy(raw)
    name = next(iter(raw["boundaries"]))
    raw["boundaries"][name]["condition"] = {
        "type": "velocity_inlet", "speed_m_per_s": 1.0, "T_K": 300.0,
    }  # fmt: skip
    with pytest.raises((RecipeError, ValueError), match="needs a fluid region"):
        get_recipe("cht-steady").validate(raw)
