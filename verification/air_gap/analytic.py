"""Exact solution for the air-gap verification problem.

1D steady conduction through wall A, a still air gap, and wall B, with gravity off
so the air cannot move:

    x = 0         t_a          t_a + L            t_a + L + t_b
    | wall A k_a   |   air k_air   |   wall B k_b   | convection: h, T_inf
    T_hot (fixed)

With no flow, every layer conducts and the resistances add in series:
    q = (T_hot - T_inf) / (t_a/k_a + L/k_air + t_b/k_b + 1/h)
and every profile is linear. The air's conductivity is k_air = mu cp / Pr (constant
transport). The walls' conductances are chosen close to the air's, so the two
solid-air interface temperatures depend directly on each side's conductivity: a
coupling that used the wrong kappa on either side would move them.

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
    t_a: float = 0.004  # m, wall A thickness
    k_a: float = 0.02  # W/(m K)
    L: float = 0.010  # m, air gap
    t_b: float = 0.006  # m, wall B thickness
    k_b: float = 0.05  # W/(m K)
    mu: float = 2.0e-5  # Pa s, foamtools library air
    cp: float = 1007.0  # J/(kg K)
    Pr: float = 0.71
    T_hot: float = 340.0  # K, outer face of wall A
    h: float = 20.0  # W/(m2 K), outer face of wall B
    T_inf: float = 300.0  # K
    area: float = 1.0e-4  # m2, cross-section (10 mm x 10 mm)

    @property
    def k_air(self) -> float:
        return self.mu * self.cp / self.Pr


def solve(p: Params = Params()) -> dict[str, float]:
    R_a, R_air, R_b, R_h = p.t_a / p.k_a, p.L / p.k_air, p.t_b / p.k_b, 1.0 / p.h
    q = (p.T_hot - p.T_inf) / (R_a + R_air + R_b + R_h)
    T_ab = p.T_hot - q * R_a  # wall A / air
    T_ba = T_ab - q * R_air  # air / wall B
    T_out = T_ba - q * R_b  # wall B outer face
    Q = q * p.area
    return {
        "T_interface_A_solid": T_ab,
        "T_interface_A_air": T_ab,
        "T_interface_B_air": T_ba,
        "T_interface_B_solid": T_ba,
        "T_cooled_face": T_out,
        "T_mean_air": 0.5 * (T_ab + T_ba),
        "Q_in": Q,
        "Q_into_air": Q,
        "Q_out_of_air": Q,
        "Q_out": Q,
    }


UNITS = {
    "T_interface_A_solid": "K",
    "T_interface_A_air": "K",
    "T_interface_B_air": "K",
    "T_interface_B_solid": "K",
    "T_cooled_face": "K",
    "T_mean_air": "K",
    "Q_in": "W",
    "Q_into_air": "W",
    "Q_out_of_air": "W",
    "Q_out": "W",
}
TOLERANCE = {"K": 0.01, "W": 5.0e-6}  # justified in README.md


def expected_yaml(p: Params = Params()) -> str:
    params = {**asdict(p), "k_air": p.k_air}
    return _format("air_gap", params, solve(p), UNITS, TOLERANCE)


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
