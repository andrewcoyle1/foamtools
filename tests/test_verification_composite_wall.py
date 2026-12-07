"""The composite-wall reference values: expected.yaml matches the exact solution,
and the solution satisfies its own physics (energy balance, monotonic profile)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

PROBLEM = Path(__file__).resolve().parents[1] / "verification" / "composite_wall"


@pytest.fixture(scope="module")
def analytic():
    name = "composite_wall_analytic"
    spec = importlib.util.spec_from_file_location(name, PROBLEM / "analytic.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses need the module registered
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.modules.pop(name, None)


def test_expected_yaml_is_up_to_date(analytic):
    """expected.yaml must be exactly what analytic.py generates."""
    on_disk = (PROBLEM / "expected.yaml").read_text(encoding="utf-8")
    assert on_disk == analytic.expected_yaml(), "rerun: python analytic.py --write"


def test_expected_values_match_solution(analytic):
    expected = yaml.safe_load((PROBLEM / "expected.yaml").read_text(encoding="utf-8"))
    solution = analytic.solve()
    assert set(expected["quantities"]) == set(solution)
    for name, entry in expected["quantities"].items():
        assert entry["value"] == pytest.approx(solution[name], abs=1e-6), name
        assert entry["tolerance"] > 0, name


def test_energy_balance_closes(analytic):
    s = analytic.solve()
    assert s["Q_cold_face"] == pytest.approx(s["Q_source"], rel=1e-12)


def test_profile_is_ordered(analytic):
    s = analytic.solve()
    order = ["T_adiabatic_face", "T_A_interface", "T_B_interface", "T_cold_face"]
    temps = [s[k] for k in order]
    assert temps == sorted(temps, reverse=True)
    assert s["contact_jump"] == pytest.approx(s["T_A_interface"] - s["T_B_interface"])


def test_contact_jump_is_flux_times_resistance(analytic):
    p = analytic.Params()
    assert analytic.solve(p)["contact_jump"] == pytest.approx(p.q_vol * p.L_A * p.R_contact)


def test_means_lie_between_face_values(analytic):
    s = analytic.solve()
    assert s["T_A_interface"] < s["T_mean_A"] < s["T_adiabatic_face"]
    assert s["T_cold_face"] < s["T_mean_B"] < s["T_B_interface"]
