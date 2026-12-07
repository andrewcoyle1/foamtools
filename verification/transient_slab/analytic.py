"""Exact solution for the transient-slab verification problem.

1D transient conduction in a slab heated from t = 0 by a uniform source:

    x = 0                                  x = L
    | slab: k, rho, cp, q''' from t = 0     |
    adiabatic                            T = T_c        initially T = T_c everywhere

With theta = T - T_c, alpha = k/(rho cp), lambda_n = (2n - 1) pi / (2 L),
s_n = sin(lambda_n L) = (-1)^(n+1) (separation of variables):

    theta(x, t) = q''' (L^2 - x^2) / (2 k) + sum_n b_n cos(lambda_n x) exp(-alpha lambda_n^2 t)
    b_n = -2 q''' s_n / (k L lambda_n^3)

so, per unit area,
    theta(0, t)      = q''' L^2/(2k) + sum b_n e_n(t)
    mean theta(t)    = q''' L^2/(3k) + sum b_n s_n/(lambda_n L) e_n(t)
    heat out at x=L  = q''' L (1 - sum 2/(L^2 lambda_n^2) e_n(t))
with e_n(t) = exp(-alpha lambda_n^2 t). The case reports each as its mean over the
averaging window [t_a, t_b] (cht-steady run.transient), so the expected values are
those means, using mean(e_n) = (e_n(t_a) - e_n(t_b)) / (alpha lambda_n^2 (t_b - t_a)).
The heat stored is rho cp V (mean theta(t_b) - mean theta(t_a)) / (t_b - t_a).

Run ``python analytic.py`` to print expected.yaml, ``--write`` to overwrite it.
"""

from __future__ import annotations

import argparse
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent
TERMS = 200  # series terms: the 200th decays as exp(-1.2e3) by t_a, far below 1e-12


@dataclass(frozen=True)
class Params:
    L: float = 0.02  # m, slab thickness
    k: float = 1.0  # W/(m K)
    rho: float = 1000.0  # kg/m3
    cp: float = 1000.0  # J/(kg K): alpha = 1e-6 m2/s, slowest time constant 162 s
    q_vol: float = 1.0e5  # W/m3: steady rise q''' L^2/(2k) = 20 K
    T_c: float = 323.15  # K, fixed face and initial temperature
    area: float = 1.0e-4  # m2, cross-section (10 mm x 10 mm), for heat flows in W
    t_a: float = 20.0  # s, averaging window start
    t_b: float = 200.0  # s, window end (run end)


def _mean_decay(p: Params, lam: float) -> float:
    """Mean of exp(-alpha lam^2 t) over [t_a, t_b]."""
    rate = p.k / (p.rho * p.cp) * lam**2
    return (math.exp(-rate * p.t_a) - math.exp(-rate * p.t_b)) / (rate * (p.t_b - p.t_a))


def theta_mean(p: Params, t: float) -> float:
    """Volume-mean temperature rise at time t."""
    alpha = p.k / (p.rho * p.cp)
    total = p.q_vol * p.L**2 / (3 * p.k)
    for n in range(1, TERMS + 1):
        lam, s = (2 * n - 1) * math.pi / (2 * p.L), (-1) ** (n + 1)
        b = -2 * p.q_vol * s / (p.k * p.L * lam**3)
        total += b * s / (lam * p.L) * math.exp(-alpha * lam**2 * t)
    return total


def solve(p: Params = Params()) -> dict[str, float]:
    """Exact window means of every quantity the case reports (K and W)."""
    hot = p.q_vol * p.L**2 / (2 * p.k)
    mean = p.q_vol * p.L**2 / (3 * p.k)
    out = 1.0
    for n in range(1, TERMS + 1):
        lam, s = (2 * n - 1) * math.pi / (2 * p.L), (-1) ** (n + 1)
        b = -2 * p.q_vol * s / (p.k * p.L * lam**3)
        e = _mean_decay(p, lam)
        hot += b * e
        mean += b * s / (lam * p.L) * e
        out -= 2 / (p.L**2 * lam**2) * e
    heat_capacity = p.rho * p.cp * p.L * p.area  # J/K
    return {
        "T_hot_face": p.T_c + hot,
        "T_mean_slab": p.T_c + mean,
        "Q_cold_face": p.q_vol * p.L * p.area * out,
        "Q_stored": heat_capacity * (theta_mean(p, p.t_b) - theta_mean(p, p.t_a)) / (p.t_b - p.t_a),
    }


# Tolerances and their justification are in README.md ("Tolerances").
TOLERANCE = {"K": 0.01, "W": 2.0e-4}
UNITS = {"T_hot_face": "K", "T_mean_slab": "K", "Q_cold_face": "W", "Q_stored": "W"}


def expected_yaml(p: Params = Params()) -> str:
    """The text of expected.yaml, formatted deterministically."""
    # every quantity is a mean of something still changing (the slab heats up)
    changing = frozenset(UNITS)
    return _format("transient_slab", asdict(p), solve(p), UNITS, TOLERANCE, changing=changing)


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
