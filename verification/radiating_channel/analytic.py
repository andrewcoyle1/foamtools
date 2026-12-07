"""Exact solution for radiating_channel: buoyant_channel with black walls radiating.

buoyant_channel (see its analytic.py and README) with radiation on: walls black at
T_w, open ends black at their face temperature. The air is transparent and the walls
are held at T_w, so the flow and the heat it carries are buoyant_channel's exactly.
Every ray reaching the inlet comes from a wall (black, T_w) or from the outlet, where
the air leaves at T_w; the inlet itself is ambient air entering at T_a. So the net
radiation out through the inlet is exactly
    Q_rad_in = sigma (T_w^4 - T_a^4) b D
whatever the view factors, and through the outlet zero (black at T_w facing T_w).

Run ``python analytic.py`` to print expected.yaml, ``--write`` to overwrite it.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from dataclasses import asdict
from pathlib import Path

from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent
SIGMA = 5.670374419e-8  # W/(m2 K4), CODATA 2018 (OpenFOAM's physicoChemical::sigma)


def _channel():
    name = "analytic_buoyant_channel_for_radiating_channel"
    spec = importlib.util.spec_from_file_location(name, HERE.parent / "buoyant_channel/analytic.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look their module up while defining
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    return module


_base = _channel()
Params = _base.Params
# The radiation is checked as ratios to the exact inlet value (unit "1"): in W it
# would share Q_carried's absolute tolerance, 7.5 % of its 3.2e-4 W.
UNITS = {**_base.UNITS, "rad_inlet_ratio": "1", "rad_outlet_ratio": "1"}


def radiation_out_inlet(p=None) -> float:
    """sigma (T_w^4 - T_a^4) b D, W: the exact net radiation out through the inlet."""
    p = p or Params()
    return SIGMA * (p.T_w**4 - p.T_a**4) * p.b * p.depth


def solve(p=None) -> dict[str, float]:
    p = p or Params()
    return {**_base.solve(p), "rad_inlet_ratio": 1.0, "rad_outlet_ratio": 0.0}


def tolerance(p=None) -> dict[str, float]:
    """buoyant_channel's 1 % on m and Q_carried; 1 % on the radiation ratios
    (README.md)."""
    return {**_base.tolerance(p or Params()), "1": 0.01}


def expected_yaml(p=None) -> str:
    p = p or Params()
    params = {**asdict(p), **_base.derived(p)}
    return _format("radiating_channel", params, solve(p), UNITS, tolerance(p), source="analytic")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="overwrite expected.yaml")
    text = expected_yaml()
    if parser.parse_args().write:
        (HERE / "expected.yaml").write_bytes(text.encode("utf-8"))
        print(f"wrote {HERE / 'expected.yaml'}")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
