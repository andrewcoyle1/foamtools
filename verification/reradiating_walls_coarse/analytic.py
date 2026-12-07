"""Known answers for the reradiating-walls-coarse verification problem.

A 2D square cavity of still, transparent air (gravity off), radiation on:

            top: adiabatic, eps_tb
        +---------------------+
   hot  |                     |  cold
  T_hot |        air          | T_cold
  eps_hc|                     | eps_hc
        +---------------------+
            bottom: adiabatic, eps_tb

An adiabatic wall passes no net heat, whatever it absorbs: the radiation it absorbs
must leave again, here by conduction into the air (it has no other path). So the net
heat through the top and through the bottom is exactly zero. With gravity off the
problem is symmetric about mid-height, so the top and bottom walls have the same mean
temperature. Those three values are exact; the heat through the hot wall isn't known
in closed form (the walls aren't isothermal), so it's only bounded, in README.md.

The same problem as reradiating_walls, 10x larger in 10 x 10 cells and with emissive
adiabatic walls: the answer doesn't depend on the mesh, and coarse cells beside those
walls are what made the lagged radiation coupling unstable (README.md).

Run ``python analytic.py`` to print expected.yaml, ``--write`` to overwrite it.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from pathlib import Path

from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent
SIGMA = 5.670374419e-8  # W/(m2 K4), CODATA 2018 (OpenFOAM's physicoChemical::sigma)


@dataclass(frozen=True)
class Params:
    W: float = 0.2  # m, cavity width and height
    depth: float = 0.001  # m, the 2D slab
    T_hot: float = 400.0  # K
    T_cold: float = 300.0  # K
    eps_hc: float = 0.8  # hot and cold walls
    eps_tb: float = 0.9  # top and bottom (adiabatic)
    mu: float = 2.0e-5  # Pa s, foamtools library air
    cp: float = 1007.0  # J/(kg K)
    Pr: float = 0.71

    @property
    def k_air(self) -> float:
        return self.mu * self.cp / self.Pr


def heat_scale(p: Params = Params()) -> tuple[float, float]:
    """(conduction alone, black-plate radiation alone) across the cavity, W: the size of
    the heat through the hot wall, for the tolerances (README.md)."""
    area = p.W * p.depth
    conduction = p.k_air * (p.T_hot - p.T_cold) / p.W * area
    radiation = SIGMA * (p.T_hot**4 - p.T_cold**4) * area
    return conduction, radiation


def solve(p: Params = Params()) -> dict[str, float]:
    return {"Q_top": 0.0, "Q_bottom": 0.0, "T_top_minus_bottom": 0.0}


# Tolerances and their justification are in README.md ("Tolerances").
TOLERANCE = {"K": 0.01, "W": 1.0e-4}
UNITS = {"Q_top": "W", "Q_bottom": "W", "T_top_minus_bottom": "K"}


def expected_yaml(p: Params = Params()) -> str:
    """The text of expected.yaml, formatted deterministically."""
    return _format("reradiating_walls_coarse", asdict(p), solve(p), UNITS, TOLERANCE)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="overwrite expected.yaml")
    args = parser.parse_args()
    text = expected_yaml()
    if args.write:
        (HERE / "expected.yaml").write_bytes(text.encode("utf-8"))
        print(f"wrote {HERE / 'expected.yaml'}")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
