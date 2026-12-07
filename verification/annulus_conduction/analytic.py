"""Exact solution for the annulus-conduction verification problem (stl mode).

Still air between two long concentric cylinders, inner hot and outer cold, gravity
off so the air only conducts. Per unit length the heat flow is exact:

    Q' = 2 pi k (T_h - T_c) / ln(r_o / r_i)
    T(r) = T_c + (T_h - T_c) ln(r_o / r) / ln(r_o / r_i)

The cylinders are STL surfaces (``geometry.surfaces``) and the mesh is made by
snappyHexMesh in a 2D slab one background cell deep, so what this checks is the STL
path: surface snapping on curved geometry, patches from surfaces, and heat flow
through them. The radius ratio 2.6 is Kuehn & Goldstein's (1976), whose buoyant
version of this annulus is the next benchmark.

The STLs are polygons of N_SEGMENTS sides. The chord sag, r(1 - cos(pi/N)), shifts the
effective radius by 1.5e-4 r and Q by under 0.02 %, far inside the tolerance.

Run ``python analytic.py`` to print expected.yaml, ``--write`` to write it and the
two STL files in geometry/.
"""

from __future__ import annotations

import argparse
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from foamtools.geometry.stl import write_stl
from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent
N_SEGMENTS = 180


@dataclass(frozen=True)
class Params:
    r_i: float = 0.010  # m
    r_o: float = 0.026  # m (r_o / r_i = 2.6, Kuehn & Goldstein)
    depth: float = 0.0005  # m, slab depth = background cell size
    T_h: float = 310.0  # K
    T_c: float = 300.0  # K
    mu: float = 2.0e-5  # Pa s, foamtools library air
    cp: float = 1007.0  # J/(kg K)
    Pr: float = 0.71

    @property
    def k(self) -> float:
        return self.mu * self.cp / self.Pr


def solve(p: Params = Params()) -> dict[str, float]:
    ln = math.log(p.r_o / p.r_i)
    Q = 2 * math.pi * p.k * (p.T_h - p.T_c) * p.depth / ln
    # area-weighted mean of T(r) over the annulus
    a, b = p.r_i, p.r_o
    # integral of ln(b/r) 2 pi r dr from a to b; antiderivative pi r^2 ln(b/r) + pi r^2/2
    integral = -math.pi * a * a * math.log(b / a) + math.pi * (b * b - a * a) / 2
    mean_ln = integral / (math.pi * (b * b - a * a))
    T_mean = p.T_c + (p.T_h - p.T_c) * mean_ln / ln
    return {"Q_in": Q, "Q_out": Q, "T_mean_air": T_mean}


UNITS = {"Q_in": "W", "Q_out": "W", "T_mean_air": "K"}


def tolerances(p: Params = Params()) -> dict[str, float]:
    # 1 % of the heat flow; 0.05 K on the mean temperature. Justified in README.md.
    return {"W": round(0.01 * solve(p)["Q_in"], 9), "K": 0.05}


def cylinder(r: float, z0: float, z1: float, n: int = N_SEGMENTS):
    """Closed cylinder (side and caps) along z, outward-facing triangles."""
    tris = []
    for i in range(n):
        a0, a1 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
        p0 = (r * math.cos(a0), r * math.sin(a0))
        p1 = (r * math.cos(a1), r * math.sin(a1))
        tris.append(((p0[0], p0[1], z0), (p1[0], p1[1], z0), (p1[0], p1[1], z1)))
        tris.append(((p0[0], p0[1], z0), (p1[0], p1[1], z1), (p0[0], p0[1], z1)))
        tris.append(((0.0, 0.0, z0), (p1[0], p1[1], z0), (p0[0], p0[1], z0)))
        tris.append(((0.0, 0.0, z1), (p0[0], p0[1], z1), (p1[0], p1[1], z1)))
    return tris


def expected_yaml(p: Params = Params()) -> str:
    params = {**asdict(p), "k": p.k, "n_segments": N_SEGMENTS}
    return _format("annulus_conduction", params, solve(p), UNITS, tolerances(p))


def write_geometry(p: Params = Params()) -> None:
    # The cylinders run past the slab on both sides so snappyHexMesh cuts them cleanly.
    z0, z1 = -0.01, 0.01
    write_stl(HERE / "geometry" / "inner.stl", "inner", cylinder(p.r_i, z0, z1))
    write_stl(HERE / "geometry" / "outer.stl", "outer", cylinder(p.r_o, z0, z1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write expected.yaml and STLs")
    text = expected_yaml()
    if parser.parse_args().write:
        (HERE / "expected.yaml").write_bytes(text.encode("utf-8"))
        write_geometry()
        print(f"wrote {HERE / 'expected.yaml'} and geometry/inner.stl, outer.stl")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
