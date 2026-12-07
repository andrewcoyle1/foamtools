"""Reference values for conjugate_cavity_stl: the conjugate cavity in stl mode.

The same problem as ``verification/conjugate_cavity`` (Kaminski & Prakash 1986, thick
conducting wall on a buoyant square air cavity, Ra = 7e4, Kr = 1, Nu 2.08), with the
same parameters, read from that problem's analytic.py so the two can't drift apart.
Here the wall is an STL solid (a box) and the mesh comes from snappyHexMesh. It tests
what the blocks version can't: a solid touching domain faces in stl mode (the hot
face is a domain face that only the wall touches; the adiabatic top and bottom touch
both regions), buoyant flow in stl mode, and a snapped solid-fluid interface.

The wall box runs past the domain on every side except its inner face, so inside the
domain the STL is just the interface plane. Its result is also compared with the
blocks version's (2.0873), which used nearly the same cells.

Run ``python analytic.py`` to print expected.yaml, ``--write`` to write it,
measure.yaml and geometry/wall.stl.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

from foamtools.geometry.stl import write_stl

HERE = Path(__file__).resolve().parent


def _blocks_problem():
    path = HERE.parent / "conjugate_cavity" / "analytic.py"
    spec = importlib.util.spec_from_file_location("conjugate_cavity_analytic", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


kp = _blocks_problem()
Params = kp.Params
OVERHANG = 0.002  # m, how far the wall box runs past the domain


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


def wall_box(p=None):
    p = p or Params()
    w, o = p.D * p.H, OVERHANG
    return box((-o, -o, -0.01), (w, p.H + o, 0.01))


def expected_yaml(p=None) -> str:
    p = p or Params()
    text = kp.expected_yaml(p)
    return text.replace("problem: conjugate_cavity\n", "problem: conjugate_cavity_stl\n", 1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write expected/measure/STL")
    text = expected_yaml()
    if parser.parse_args().write:
        (HERE / "expected.yaml").write_bytes(text.encode("utf-8"))
        (HERE / "measure.yaml").write_bytes(kp.measure_yaml().encode("utf-8"))
        write_stl(HERE / "geometry" / "wall.stl", "wall", wall_box())
        print(f"wrote {HERE / 'expected.yaml'}, measure.yaml and geometry/wall.stl")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
