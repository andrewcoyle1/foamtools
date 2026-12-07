"""Exact solution for the radiating-gap verification problem.

1D steady heat flow through wall A, a transparent air gap and wall B, with gravity off
(the air can't move) and grey diffuse radiation across the gap:

    x = 0        t_a              t_a + L            t_a + L + t_b
    | wall A k_a  | eps_a  air  eps_b |  wall B k_b    |
    T_hot (fixed)                                     T_cold (fixed)

The gap faces are two infinite grey parallel plates, so the net radiative flux between
them is exactly
    q_rad = sigma (T1^4 - T2^4) / (1/eps_a + 1/eps_b - 1)
and the air, which neither absorbs nor emits, conducts in parallel:
    q_cond = k_air (T1 - T2) / L,   k_air = mu cp / Pr.
With T1, T2 the gap-side faces of A and B, the flux q is the same through every layer:
    q = k_a (T_hot - T1) / t_a = q_cond + q_rad = k_b (T2 - T_cold) / t_b,
two equations in T1 and T2, solved by Newton's method to round-off. The air's profile
is linear (no radiation source in transparent air), so its mean is (T1 + T2)/2.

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
    t_a: float = 0.005  # m, wall A thickness
    k_a: float = 1.0  # W/(m K)
    L: float = 0.010  # m, air gap
    t_b: float = 0.005  # m, wall B thickness
    k_b: float = 1.0  # W/(m K)
    eps_a: float = 0.8  # emissivity of A's gap face
    eps_b: float = 0.6  # emissivity of B's gap face
    mu: float = 2.0e-5  # Pa s, foamtools library air
    cp: float = 1007.0  # J/(kg K)
    Pr: float = 0.71
    T_hot: float = 400.0  # K, outer face of wall A
    T_cold: float = 300.0  # K, outer face of wall B
    area: float = 1.0e-4  # m2, cross-section (10 mm x 10 mm)

    @property
    def k_air(self) -> float:
        return self.mu * self.cp / self.Pr


def _radiative(p: Params, T1: float, T2: float) -> float:
    return SIGMA * (T1**4 - T2**4) / (1 / p.eps_a + 1 / p.eps_b - 1)


def interface_temperatures(p: Params = Params()) -> tuple[float, float]:
    """(T1, T2) from Newton's method on the two flux balances."""
    T1, T2 = p.T_hot - 10.0, p.T_cold + 10.0
    F = 1 / (1 / p.eps_a + 1 / p.eps_b - 1)
    for _ in range(100):
        q_gap = p.k_air * (T1 - T2) / p.L + _radiative(p, T1, T2)
        r1 = p.k_a * (p.T_hot - T1) / p.t_a - q_gap
        r2 = q_gap - p.k_b * (T2 - p.T_cold) / p.t_b
        d1 = p.k_air / p.L + 4 * SIGMA * F * T1**3  # d q_gap / d T1
        d2 = -p.k_air / p.L - 4 * SIGMA * F * T2**3  # d q_gap / d T2
        # Jacobian of (r1, r2) in (T1, T2)
        a, b = -p.k_a / p.t_a - d1, -d2
        c, d = d1, d2 - p.k_b / p.t_b
        det = a * d - b * c
        dT1 = (-r1 * d + b * r2) / det
        dT2 = (-a * r2 + c * r1) / det
        T1, T2 = T1 + dT1, T2 + dT2
        if abs(dT1) + abs(dT2) < 1e-13:
            break
    return T1, T2


def solve(p: Params = Params()) -> dict[str, float]:
    T1, T2 = interface_temperatures(p)
    q = p.k_a * (p.T_hot - T1) / p.t_a
    return {
        "T_interface_A": T1,
        "T_interface_B": T2,
        "T_mean_air": 0.5 * (T1 + T2),
        "Q_in": q * p.area,
        "Q_out": q * p.area,
        "Q_radiation": _radiative(p, T1, T2) * p.area,
        "Q_into_air": q * p.area,
    }


# Tolerances and their justification are in README.md ("Tolerances").
TOLERANCE = {"K": 0.05, "W": 1.0e-4}
UNITS = {
    "T_interface_A": "K",
    "T_interface_B": "K",
    "T_mean_air": "K",
    "Q_in": "W",
    "Q_out": "W",
    "Q_radiation": "W",
    "Q_into_air": "W",
}


def expected_yaml(p: Params = Params()) -> str:
    """The text of expected.yaml, formatted deterministically."""
    return _format("radiating_gap", asdict(p), solve(p), UNITS, TOLERANCE)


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
