"""Exact solution for the convective-slab verification problem.

1D steady conduction through one solid slab, no internal source:

    x = 0                                x = L
    | heat flux q'' in      slab k        | convection: h, T_inf
    heated                               cooled

All of q'' crosses the slab and leaves by convection, so
    T(cooled face) = T_inf + q'' / h
    T(heated face) = T(cooled face) + q'' L / k
and the profile is linear, so the mean temperature is the average of the two faces.

Run ``python analytic.py`` to print expected.yaml, ``--write`` to overwrite it.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from pathlib import Path

from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Params:
    L: float = 0.020  # m, slab thickness
    k: float = 167.0  # W/(m K), 6061-T6-like
    q_in: float = 5000.0  # W/m2, imposed on the heated face
    h: float = 500.0  # W/(m2 K), on the cooled face
    T_inf: float = 323.15  # K, ambient for the convective face
    area: float = 1.0e-4  # m2, cross-section (10 mm x 10 mm)


def solve(p: Params = Params()) -> dict[str, float]:
    T_cooled = p.T_inf + p.q_in / p.h
    T_heated = T_cooled + p.q_in * p.L / p.k
    return {
        "T_heated_face": T_heated,
        "T_cooled_face": T_cooled,
        "T_mean": 0.5 * (T_heated + T_cooled),
        "Q_in": p.q_in * p.area,
        "Q_out": p.q_in * p.area,
    }


UNITS = {"T_heated_face": "K", "T_cooled_face": "K", "T_mean": "K", "Q_in": "W", "Q_out": "W"}
TOLERANCE = {"K": 0.01, "W": 0.0005}


def expected_yaml(p: Params = Params()) -> str:
    return _format("convective_slab", asdict(p), solve(p), UNITS, TOLERANCE)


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
