"""Exact checks for the heated-cube verification problem (stl mode, 3D, sharp edges).

A 20 mm cube (STL solid) generating P, in still air inside a 60 mm box whose walls
are held cold; gravity off. There's no closed-form temperature field for a cube in a
box, so this problem checks what is exact:

    meshed cube volume = 20^3 mm^3,  meshed air volume = 60^3 - 20^3 mm^3
    heat out through the walls = P (steady state, no other sink)

The cube is offset so none of its faces lie on background grid lines: every face cuts
through cells and every edge and corner must be snapped to. Without feature-edge
snapping snappyHexMesh rounds the edges off (a trial lost 0.53 % of the volume); with
it the volume is exact. So the volume tolerance, 0.1 %, is what checks edge capture.
It is also the first 3D stl case: surface refinement (level 1 on the cube) and
explicit feature snapping.

Run ``python analytic.py`` to print expected.yaml, ``--write`` to write it and
geometry/cube.stl.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from pathlib import Path

from foamtools.geometry.stl import write_stl
from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Params:
    side: float = 0.020  # m, cube
    lo: tuple[float, float, float] = (-0.0097, -0.0093, -0.0091)  # m, cube corner (offset)
    box: float = 0.060  # m, domain, centred on the origin
    power: float = 0.1  # W


def box_tris(lo, hi):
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


def cube(p: Params = Params()):
    hi = tuple(c + p.side for c in p.lo)
    return box_tris(p.lo, hi)


def solve(p: Params = Params()) -> dict[str, float]:
    return {
        "V_cube": p.side**3,
        "V_air": p.box**3 - p.side**3,
        "Q_out": p.power,
    }


UNITS = {"V_cube": "m3", "V_air": "m3", "Q_out": "W"}


def tolerances(p: Params = Params()) -> dict[str, float]:
    # 0.1 % of the cube volume on both volumes; 1 % on the heat. See README.md.
    return {"m3": round(1e-3 * p.side**3, 15), "W": round(0.01 * p.power, 12)}


def expected_yaml(p: Params = Params()) -> str:
    return _format("heated_cube", asdict(p), solve(p), UNITS, tolerances(p))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write expected.yaml and STL")
    text = expected_yaml()
    if parser.parse_args().write:
        (HERE / "expected.yaml").write_bytes(text.encode("utf-8"))
        write_stl(HERE / "geometry" / "cube.stl", "cube", cube())
        print(f"wrote {HERE / 'expected.yaml'} and geometry/cube.stl")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
