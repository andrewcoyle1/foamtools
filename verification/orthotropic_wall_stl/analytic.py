"""Exact solution for orthotropic_wall_stl: composite_wall_stl along z, the heater
orthotropic.

The 1D composite wall of ``verification/composite_wall`` (a heated slab against a
spreader, a contact resistance between them; exact solution in that problem's
analytic.py, reused here), built as ``composite_wall_stl`` from two touching STL boxes
but laid along z, with the heater's conductivity (150, 100, 15) W/(m K) along x, y, z.
Heat flows along z only, so the exact answer uses k_z = 15. It checks what a circuit
board (k 55/55/2) needs: the solver's directional conductivity, the coupled wall's
directional kappa (n . K . n at the contact), and heat flows of the orthotropic solid
read from its neighbour (wallHeatFlux rates solids isotropically). Taking |k| (180.9),
or the x or y value, would put the heater's rise 7-12x too small.

Run ``python analytic.py`` to print expected.yaml, ``--write`` to write it and the
two STLs.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from dataclasses import asdict, replace
from pathlib import Path

from foamtools.geometry.stl import write_stl
from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent
CELL = 0.00025  # m, background cell = cross-section side (20 cells along the heater)
OVERHANG = 0.002  # m, how far the boxes run past the domain (except the interface)
K_HEATER = (150.0, 100.0, 15.0)  # W/(m K) along x, y, z: heat flows along z


def _blocks_problem():
    path = HERE.parent / "composite_wall" / "analytic.py"
    spec = importlib.util.spec_from_file_location("composite_wall_analytic", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cw = _blocks_problem()


def params():
    return replace(cw.Params(), area=CELL * CELL, k_A=K_HEATER[2])


def power(p=None) -> float:
    p = p or params()
    return p.q_vol * p.L_A * p.area


def tolerances(p=None) -> dict[str, float]:
    # K as composite_wall (0.01 K); W 1 % of the heat, as composite_wall_stl.
    p = p or params()
    return {"K": cw.TOLERANCE["K"], "W": round(0.01 * power(p), 12)}


def box(lo, hi):
    """Closed axis-aligned box, 12 outward-facing triangles."""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]  # fmt: skip
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (3, 7, 6, 2), (0, 4, 7, 3), (1, 2, 6, 5)]
    tris = []
    for a, b, c, d in quads:
        tris.append((v[a], v[b], v[c]))
        tris.append((v[a], v[c], v[d]))
    return tris


def heater_and_spreader(p=None):
    """The two boxes, along z. They share the plane z = L_A exactly; every other face
    runs OVERHANG past the domain."""
    p = p or params()
    o, a, b = OVERHANG, p.L_A, p.L_A + p.L_B
    heater = box((-o, -o, -o), (CELL + o, CELL + o, a))
    spreader = box((-o, -o, a), (CELL + o, CELL + o, b + o))
    return heater, spreader


def expected_yaml(p=None) -> str:
    p = p or params()
    params_out = {**asdict(p), "k_heater_xyz": list(K_HEATER), "cell": CELL, "power": power(p)}
    return _format("orthotropic_wall_stl", params_out, cw.solve(p), cw.UNITS, tolerances(p))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true")
    text = expected_yaml()
    if parser.parse_args().write:
        (HERE / "expected.yaml").write_bytes(text.encode("utf-8"))
        heater, spreader = heater_and_spreader()
        write_stl(HERE / "geometry" / "heater.stl", "heater", heater)
        write_stl(HERE / "geometry" / "spreader.stl", "spreader", spreader)
        print("wrote expected.yaml and geometry/heater.stl, spreader.stl")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
