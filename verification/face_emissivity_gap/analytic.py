"""Exact solution for face_emissivity_gap: radiating_gap built from STL bodies whose
faces carry their own emissivities (face groups, cht-steady 0.16.0).

The 1D problem of ``verification/radiating_gap`` (wall A, a still transparent air gap
with grey diffuse radiation across it, wall B) in stl mode, 0.25 mm deep and wide:

    x = 0      2.5 mm        5 mm               15 mm          20 mm
    | wall_a_out | R'' | wall_a  eps 0.8 | air | eps 0.6  wall_b |
    T_hot (fixed)                                          T_cold (fixed)

Wall A is cut in two at 2.5 mm, with a contact resistance R'' between the halves.
Every emissivity that matters comes from a face group (a named solid in the STL):

- wall_a: region emissivity 0.3, face groups ``gap_face`` (its gap face) at 0.8 and
  ``back`` (the face on wall_a_out, solid to solid: no radiation) at 0.05. The gap face
  must take 0.8, not the region's 0.3; the contact resistance must hold on the
  face-group patches, which carry all of A's interfaces.
- wall_b: region emissivity 0.6, face group ``outer`` (its face on the domain's x+
  face, a fixed-temperature boundary) at 0.05. Its gap face, in no group, must take the
  region's 0.6, not the group's.

So the answer is radiating_gap's with wall A's resistance t_a/k_a + R'' (an equivalent
k_a), and the two contact faces at T_hot - q t_a/(2 k_a) and that minus q R''.
Controls (``python analytic.py --control``): A's gap face at the region's 0.3, B's gap
face at the group's 0.05, or no contact resistance; each moves the answer by many
times the tolerances.

Run ``python analytic.py`` to print expected.yaml, ``--write`` to overwrite it.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent


def _parent():
    path = HERE.parent / "radiating_gap" / "analytic.py"
    spec = importlib.util.spec_from_file_location("radiating_gap_analytic_fe", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


rg = _parent()


@dataclass(frozen=True)
class Params:
    t_a: float = 0.005  # m, wall A (both halves)
    k_a: float = 1.0  # W/(m K)
    R: float = 1.0e-3  # m2 K/W, contact resistance between A's halves
    L: float = 0.010  # m, air gap
    t_b: float = 0.005  # m, wall B
    k_b: float = 1.0  # W/(m K)
    eps_a: float = 0.8  # A's gap face (its face group gap_face)
    eps_b: float = 0.6  # B's gap face (wall_b's region emissivity)
    mu: float = 2.0e-5  # Pa s, foamtools library air
    cp: float = 1007.0  # J/(kg K)
    Pr: float = 0.71
    T_hot: float = 400.0  # K
    T_cold: float = 300.0  # K
    area: float = 6.25e-8  # m2, cross-section (0.25 mm x 0.25 mm: one cell)

    @property
    def k_air(self) -> float:
        return self.mu * self.cp / self.Pr


def _gap_problem(p: Params):
    """radiating_gap's parameters with wall A's resistance t_a/k_a + R."""
    k_eq = p.t_a / (p.t_a / p.k_a + p.R)
    return rg.Params(
        t_a=p.t_a, k_a=k_eq, L=p.L, t_b=p.t_b, k_b=p.k_b, eps_a=p.eps_a, eps_b=p.eps_b,
        mu=p.mu, cp=p.cp, Pr=p.Pr, T_hot=p.T_hot, T_cold=p.T_cold, area=p.area,
    )  # fmt: skip


def solve(p: Params = Params()) -> dict[str, float]:
    gap = rg.solve(_gap_problem(p))
    q = gap["Q_in"] / p.area
    T_out = p.T_hot - q * (p.t_a / 2) / p.k_a  # wall_a_out's face on wall_a
    return {
        "T_contact_out": T_out,
        "T_contact_in": T_out - q * p.R,
        **gap,
        # face groups' own outputs (cht-steady 0.18.0): wall_a's gap face is all of its
        # face on the air, its back face all of its face on wall_a_out
        "T_gap_face_mean": gap["T_interface_A"],
        "T_gap_face_max": gap["T_interface_A"],
        "Q_gap_face": gap["Q_in"],
        "T_back_mean": T_out - q * p.R,
        "Q_back": gap["Q_in"],
    }


TOLERANCE = {"K": 0.05, "W": 6.25e-8}  # radiating_gap's, the W one scaled by the area
UNITS = {
    "T_contact_out": "K",
    "T_contact_in": "K",
    **rg.UNITS,
    "T_gap_face_mean": "K",
    "T_gap_face_max": "K",
    "Q_gap_face": "W",
    "T_back_mean": "K",
    "Q_back": "W",
}


def controls() -> dict[str, dict[str, float]]:
    """What a face group lost or applied to the wrong faces would give."""
    p = Params()
    return {
        "A's gap face at the region's 0.3": solve(replace(p, eps_a=0.3)),
        "B's gap face at the group's 0.05": solve(replace(p, eps_b=0.05)),
        "no contact resistance": solve(replace(p, R=0.0)),
    }


def expected_yaml(p: Params = Params()) -> str:
    return _format("face_emissivity_gap", asdict(p), solve(p), UNITS, TOLERANCE)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="overwrite expected.yaml")
    parser.add_argument("--control", action="store_true", help="print the controls' answers")
    args = parser.parse_args()
    if args.control:
        exact = solve()
        for name, got in controls().items():
            print(name)
            for k, v in got.items():
                off, tol = v - exact[k], TOLERANCE[UNITS[k]]
                print(f"  {k}: {v:.7g} (off {off:+.3g}, {abs(off) / tol:.0f} x tol)")
        return
    text = expected_yaml()
    if args.write:
        (HERE / "expected.yaml").write_bytes(text.encode("utf-8"))
        print(f"wrote {HERE / 'expected.yaml'}")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
