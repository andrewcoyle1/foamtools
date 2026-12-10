"""Reference values and case parameters for the forced-channel (mass-flow) problem.

forced_channel with a mass-flow inlet (Flow Simulation's Inlet Mass Flow) instead of a
velocity inlet, a different flow and warmer plates: the same exact solution, from
forced_channel/analytic.py.

Run ``python analytic.py`` to print expected.yaml, ``--write`` to write it and
measure.yaml.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location(
    "forced_channel_analytic", HERE.parent / "forced_channel" / "analytic.py"
)
base = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
sys.modules.setdefault("forced_channel_analytic", base)
_spec.loader.exec_module(base)  # type: ignore[union-attr]

PARAMS = base.Params(U_in=0.0, m_in=2.0e-7, T_w=320.0)
measure_yaml = base.measure_yaml


def expected_yaml() -> str:
    return base.expected_yaml("forced_channel_mass", PARAMS)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write expected/measure.yaml")
    if parser.parse_args().write:
        base.write(HERE, "forced_channel_mass", PARAMS)
    else:
        print(expected_yaml(), end="")


if __name__ == "__main__":
    main()
