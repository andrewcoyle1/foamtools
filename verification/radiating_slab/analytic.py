"""Exact solution for the radiating-slab verification problem.

The convective slab with grey-body radiation added on the cooled face:

    x = 0                                x = L
    | heat flux q'' in      slab k        | h (T - T_inf) + eps sigma (T^4 - T_inf^4)
    heated                               cooled

The cooled-face temperature T_c solves
    q'' = h (T_c - T_inf) + eps sigma (T_c^4 - T_inf^4)
which has one positive root above T_inf, found here by Newton's method to machine
precision. Then T(heated) = T_c + q'' L / k, as before.

Run ``python analytic.py`` to print expected.yaml, ``--write`` to overwrite it.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from pathlib import Path

from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent
SIGMA = 5.670374419e-8  # W/(m2 K4), Stefan-Boltzmann constant (CODATA 2018)


@dataclass(frozen=True)
class Params:
    L: float = 0.020  # m
    k: float = 167.0  # W/(m K)
    q_in: float = 5000.0  # W/m2
    h: float = 50.0  # W/(m2 K), weaker convection so radiation matters
    emissivity: float = 0.9
    T_inf: float = 323.15  # K, ambient for both convection and radiation
    area: float = 1.0e-4  # m2


def cooled_face_temperature(p: Params) -> float:
    def residual(T: float) -> float:
        return p.h * (T - p.T_inf) + p.emissivity * SIGMA * (T**4 - p.T_inf**4) - p.q_in

    def slope(T: float) -> float:
        return p.h + 4.0 * p.emissivity * SIGMA * T**3

    T = p.T_inf + p.q_in / p.h  # convection-only guess, above the root
    for _ in range(100):
        step = residual(T) / slope(T)
        T -= step
        if abs(step) < 1e-12:
            return T
    raise RuntimeError("Newton iteration did not converge")


def solve(p: Params = Params()) -> dict[str, float]:
    T_cooled = cooled_face_temperature(p)
    T_heated = T_cooled + p.q_in * p.L / p.k
    return {
        "T_heated_face": T_heated,
        "T_cooled_face": T_cooled,
        "T_mean": 0.5 * (T_heated + T_cooled),
        "Q_in": p.q_in * p.area,
        "Q_out": p.q_in * p.area,
    }


def radiative_fraction(p: Params = Params()) -> float:
    """Share of the heat leaving by radiation (for the README; not measurable from
    wallHeatFlux, which reports the total)."""
    T = cooled_face_temperature(p)
    return p.emissivity * SIGMA * (T**4 - p.T_inf**4) / p.q_in


UNITS = {"T_heated_face": "K", "T_cooled_face": "K", "T_mean": "K", "Q_in": "W", "Q_out": "W"}
TOLERANCE = {"K": 0.01, "W": 0.0005}


def expected_yaml(p: Params = Params()) -> str:
    return _format("radiating_slab", asdict(p), solve(p), UNITS, TOLERANCE)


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
