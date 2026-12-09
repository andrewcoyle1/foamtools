"""Exact solution for orthotropic_radiating_gap: radiating_gap with orthotropic walls
facing the gap.

The 1D problem of ``verification/radiating_gap`` (wall A, a still transparent air gap
with grey radiation across it, wall B; exact solution in that problem's analytic.py,
reused here), with each wall cut in two along x: an isotropic outer half that holds the
fixed temperature (an orthotropic solid may not own a heat-carrying boundary) and an
orthotropic inner half facing the gap, k along x unchanged (1 W/(m K)) and very
different along y and z. Heat flows along x only, so the exact answer is radiating_gap's.
It checks what a circuit board (k 55/55/2) beside radiating internal air needs: the
coupled wall between an orthotropic solid and a radiating fluid (directional kappa,
n . K . n, beside the fluid's qr), and the orthotropic solid's heat flows read from the
air's side. Taking |k| for the inner halves would put the gap faces 1.7 K off
(tolerance 0.05 K; `python analytic.py --control`).

Run ``python analytic.py`` to print expected.yaml, ``--write`` to overwrite it.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from dataclasses import asdict, replace
from pathlib import Path

from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent
K_A_INNER = (1.0, 40.0, 0.25)  # W/(m K) along x, y, z: heat flows along x
K_B_INNER = (1.0, 0.1, 25.0)


def _parent():
    path = HERE.parent / "radiating_gap" / "analytic.py"
    spec = importlib.util.spec_from_file_location("radiating_gap_analytic", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


rg = _parent()
Params = rg.Params


def solve(p=None) -> dict[str, float]:
    return rg.solve(p or Params())


def isotropic_control(p=None) -> dict[str, float]:
    """The answer if the inner halves conducted with |k| along x (the wrong kappa at the
    gap faces and through them): each wall is then t/2 at 1 plus t/2 at |k|."""
    p = p or Params()

    def mag(k):
        return sum(x * x for x in k) ** 0.5

    t_a = p.t_a / 2 + p.t_a / 2 / mag(K_A_INNER)  # thickness / k, as t / k_eff with k 1
    t_b = p.t_b / 2 + p.t_b / 2 / mag(K_B_INNER)
    return rg.solve(replace(p, t_a=t_a, t_b=t_b))


def expected_yaml(p=None) -> str:
    p = p or Params()
    params_out = {**asdict(p), "k_a_inner_xyz": list(K_A_INNER), "k_b_inner_xyz": list(K_B_INNER)}
    return _format("orthotropic_radiating_gap", params_out, solve(p), rg.UNITS, rg.TOLERANCE)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="overwrite expected.yaml")
    parser.add_argument("--control", action="store_true", help="print the |k| answer")
    args = parser.parse_args()
    if args.control:
        for k, v in isotropic_control().items():
            print(f"{k}: {v:.7g} (exact {solve()[k]:.7g})")
        return
    text = expected_yaml()
    if args.write:
        (HERE / "expected.yaml").write_bytes(text.encode("utf-8"))
        print(f"wrote {HERE / 'expected.yaml'}")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
