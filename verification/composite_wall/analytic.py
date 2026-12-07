"""Exact solution for the composite-wall verification problem.

1D steady conduction through two solid regions joined by a contact resistance:

    x = 0                  x = L_A                      x = L_A + L_B
    | heater (A)            |  R''  | spreader (B)              |
    | k_A, q''' uniform     |       | k_B, no source            |
    adiabatic             interface                        T = T0

All heat generated in A crosses the interface and leaves through the cold face:
    q''  = q''' L_A                                     (heat flux, W/m2)
    T(B, cold face)      = T0
    T(B, interface side) = T0 + q'' L_B / k_B
    T(A, interface side) = T(B, interface side) + q'' R''
    T(A, x)              = T(A, interface side) + q'''/(2 k_A) (L_A^2 - x^2)
so the adiabatic face (x = 0) is the hottest point, and the volume averages are
    mean T(A) = T(A, interface side) + q''' L_A^2 / (3 k_A)
    mean T(B) = T0 + q'' L_B / (2 k_B)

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
    L_A: float = 0.010  # m, heater thickness
    k_A: float = 150.0  # W/(m K), silicon-like
    q_vol: float = 5.0e6  # W/m3, uniform volumetric source in A
    R_contact: float = 1.0e-4  # m2 K/W, e.g. 0.8 mm filler at 8 W/(m K)
    L_B: float = 0.020  # m, spreader thickness
    k_B: float = 167.0  # W/(m K), 6061-T6-like
    T0: float = 323.15  # K, fixed temperature on B's outer face
    area: float = 1.0e-4  # m2, cross-section (10 mm x 10 mm), for heat flows in W


def solve(p: Params = Params()) -> dict[str, float]:
    """Exact values of every quantity the case reports (K and W)."""
    q_flux = p.q_vol * p.L_A
    T_B_interface = p.T0 + q_flux * p.L_B / p.k_B
    T_A_interface = T_B_interface + q_flux * p.R_contact
    rise_A = p.q_vol * p.L_A**2 / (2.0 * p.k_A)
    return {
        "T_adiabatic_face": T_A_interface + rise_A,
        "T_A_interface": T_A_interface,
        "T_B_interface": T_B_interface,
        "T_cold_face": p.T0,
        "T_mean_A": T_A_interface + p.q_vol * p.L_A**2 / (3.0 * p.k_A),
        "T_mean_B": p.T0 + q_flux * p.L_B / (2.0 * p.k_B),
        "contact_jump": q_flux * p.R_contact,
        "Q_source": p.q_vol * p.L_A * p.area,
        "Q_cold_face": q_flux * p.area,
    }


# Tolerances and their justification are in README.md ("Tolerances").
TOLERANCE = {"K": 0.01, "W": 0.005}
UNITS = {
    "T_adiabatic_face": "K",
    "T_A_interface": "K",
    "T_B_interface": "K",
    "T_cold_face": "K",
    "T_mean_A": "K",
    "T_mean_B": "K",
    "contact_jump": "K",
    "Q_source": "W",
    "Q_cold_face": "W",
}


def expected_yaml(p: Params = Params()) -> str:
    """The text of expected.yaml, formatted deterministically."""
    return _format("composite_wall", asdict(p), solve(p), UNITS, TOLERANCE)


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
