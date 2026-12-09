"""Exact solution for whitebody_gap: radiating_gap with wall B's gap face a white body.

The 1D problem of ``verification/radiating_gap`` (wall A, a still transparent air gap
with grey diffuse radiation across it, wall B), with B's gap face at emissivity 0: a
white body, Flow Simulation's "Whitebody wall", which the SOLIDWORKS add-in offers as a
pre-defined radiative surface. Between two infinite grey plates the net radiative flux
is sigma (T1^4 - T2^4) eps_a eps_b / (eps_a + eps_b - eps_a eps_b), which is 0 when
eps_b = 0: B reflects everything A emits back to A, which absorbs it. So the heat crosses
the gap by conduction alone, and the answer is three conductors in series:

    q = (T_hot - T_cold) / (t_a / k_a + L / k_air + t_b / k_b),
    T1 = T_hot - q t_a / k_a,   T2 = T_cold + q t_b / k_b.

It checks that emissivity 0 reaches the case as 0 (not dropped for a default, not
rejected), and that fvDOM's grey diffuse wall at emissivity 0 reflects all it receives.
Controls (``python analytic.py --control``): B taken as a black body (eps 1) would put
the gap faces 3.47 K off and the heat 0.069 W (2.5x), radiating_gap's 0.6 2.32 K and
0.046 W: 46-69 times the tolerances.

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


def _parent():
    path = HERE.parent / "radiating_gap" / "analytic.py"
    spec = importlib.util.spec_from_file_location("radiating_gap_analytic_wb", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


rg = _parent()


def params():
    """radiating_gap's parameters with B's gap face white."""
    return replace(rg.Params(), eps_b=0.0)


def solve(p=None) -> dict[str, float]:
    p = p or params()
    assert p.eps_b == 0.0
    q = (p.T_hot - p.T_cold) / (p.t_a / p.k_a + p.L / p.k_air + p.t_b / p.k_b)
    T1 = p.T_hot - q * p.t_a / p.k_a
    T2 = p.T_cold + q * p.t_b / p.k_b
    return {
        "T_interface_A": T1,
        "T_interface_B": T2,
        "T_mean_air": 0.5 * (T1 + T2),
        "Q_in": q * p.area,
        "Q_out": q * p.area,
        "Q_radiation": 0.0,
        "Q_into_air": q * p.area,
    }


def controls() -> dict[str, dict[str, float]]:
    """What B's face at another emissivity would give (radiating_gap's exact solution)."""
    return {f"eps_b {e}": rg.solve(replace(params(), eps_b=e)) for e in (1.0, rg.Params().eps_b)}


def expected_yaml(p=None) -> str:
    p = p or params()
    return _format("whitebody_gap", asdict(p), solve(p), rg.UNITS, rg.TOLERANCE)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="overwrite expected.yaml")
    parser.add_argument("--control", action="store_true", help="print the eps_b 1 and 0.6 answers")
    args = parser.parse_args()
    if args.control:
        exact = solve()
        for name, got in controls().items():
            print(name)
            for k, v in got.items():
                print(f"  {k}: {v:.7g} (exact {exact[k]:.7g}, off {v - exact[k]:+.3g})")
        return
    text = expected_yaml()
    if args.write:
        (HERE / "expected.yaml").write_bytes(text.encode("utf-8"))
        print(f"wrote {HERE / 'expected.yaml'}")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
