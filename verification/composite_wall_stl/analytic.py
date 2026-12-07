"""Exact solution for composite_wall_stl: the composite wall in stl mode.

The same 1D problem as ``verification/composite_wall`` (a heated slab and a spreader
joined by a contact resistance; exact solution in that problem's analytic.py, reused
here), built from two touching STL solids with no air at all. It checks what an
enclosure's chip-on-heatsink stack needs and the blocks version can't: contact
resistance between STL solids, two STL surfaces that coincide at the interface (as
CAD exports of touching parts do), and a solids-only stl case.

The cross-section is one 0.5 mm background cell (y and z thin, empty), so the
geometry is 1D like the blocks version. Temperatures don't depend on the
cross-section; heat flows scale with it, and the source power is set to give the same
q''' = 5e6 W/m3.

Run ``python analytic.py`` to print expected.yaml, ``--write`` to write it and the
two STLs.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from dataclasses import replace
from pathlib import Path

from foamtools.geometry.stl import write_stl
from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent
CELL = 0.0005  # m, background cell = cross-section side
OVERHANG = 0.002  # m, how far the boxes run past the domain (except the interface)


def _blocks_problem():
    path = HERE.parent / "composite_wall" / "analytic.py"
    spec = importlib.util.spec_from_file_location("composite_wall_analytic", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cw = _blocks_problem()


def params():
    return replace(cw.Params(), area=CELL * CELL)


def power(p=None) -> float:
    p = p or params()
    return p.q_vol * p.L_A * p.area


def tolerances(p=None) -> dict[str, float]:
    # K as composite_wall (0.01 K); W scaled with the cross-section (1 % of the heat).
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
    """The two boxes. They share the plane x = L_A exactly (coincident faces); every
    other face runs OVERHANG past the domain."""
    p = p or params()
    o, a, b = OVERHANG, p.L_A, p.L_A + p.L_B
    heater = box((-o, -o, -o), (a, CELL + o, CELL + o))
    spreader = box((a, -o, -o), (b + o, CELL + o, CELL + o))
    return heater, spreader


def expected_yaml(p=None) -> str:
    p = p or params()
    from dataclasses import asdict

    params_out = {**asdict(p), "cell": CELL, "power": power(p)}
    return _format("composite_wall_stl", params_out, cw.solve(p), cw.UNITS, tolerances(p))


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
