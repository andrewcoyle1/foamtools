"""Exact solution for the heated-rod verification problem (stl mode, STL solid).

A long solid rod of radius R with uniform heat generation, inside still air, inside a
cold cylinder of radius r_o; gravity off, so the air only conducts. Per unit length
q' = P / depth:

    air  (R < r < r_o):  T(r) = T_c + q' ln(r_o / r) / (2 pi k_air)
    rod  (r < R):        T(r) = T(R) + q' (1 - (r/R)^2) / (4 pi k_rod)

so the interface is at T_c + q' ln(r_o/R) / (2 pi k_air) and the centre is
q' / (4 pi k_rod) hotter. The rod is a closed STL (a solid region, its interior point
found automatically), the cold cylinder an STL surface, and the mesh a 2D slab. It
checks STL solid regions: cellZones from snappyHexMesh, the split, a heat source in a
snapped solid, and the curved solid-air coupled interface.

The rod conducts poorly (k 0.1 W/(m K)) so its own temperature rise, 1.6 K, is large
enough to check; the air takes 10.7 K.

Run ``python analytic.py`` to print expected.yaml, ``--write`` to write it and the
two STLs in geometry/.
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
    R: float = 0.010  # m, rod radius
    r_o: float = 0.026  # m, cold cylinder
    depth: float = 0.0005  # m, slab depth = background cell size
    k_rod: float = 0.1  # W/(m K)
    q_per_m: float = 2.0  # W/m generated in the rod
    T_c: float = 300.0  # K
    mu: float = 2.0e-5  # Pa s, foamtools library air
    cp: float = 1007.0  # J/(kg K)
    Pr: float = 0.71

    @property
    def k_air(self) -> float:
        return self.mu * self.cp / self.Pr

    @property
    def power(self) -> float:
        return self.q_per_m * self.depth


def solve(p: Params = Params()) -> dict[str, float]:
    T_R = p.T_c + p.q_per_m * math.log(p.r_o / p.R) / (2 * math.pi * p.k_air)
    T_centre = T_R + p.q_per_m / (4 * math.pi * p.k_rod)
    # area means: rod T(R) + q'/(8 pi k_rod); air as in annulus_conduction
    T_mean_rod = T_R + p.q_per_m / (8 * math.pi * p.k_rod)
    a, b = p.R, p.r_o
    integral = -math.pi * a * a * math.log(b / a) + math.pi * (b * b - a * a) / 2
    mean_ln = integral / (math.pi * (b * b - a * a))
    T_mean_air = p.T_c + p.q_per_m * mean_ln / (2 * math.pi * p.k_air)
    return {
        "T_centre": T_centre,
        "T_interface_rod": T_R,
        "T_interface_air": T_R,
        "T_mean_rod": T_mean_rod,
        "T_mean_air": T_mean_air,
        "Q_out": p.power,
    }


UNITS = {
    "T_centre": "K",
    "T_interface_rod": "K",
    "T_interface_air": "K",
    "T_mean_rod": "K",
    "T_mean_air": "K",
    "Q_out": "W",
}


def tolerances(p: Params = Params()) -> dict[str, float]:
    # 0.05 K on temperatures, 1 % on heat flow. Justified in README.md.
    return {"K": 0.05, "W": round(0.01 * p.power, 12)}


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
    params = {**asdict(p), "k_air": p.k_air, "power": p.power, "n_segments": N_SEGMENTS}
    return _format("heated_rod", params, solve(p), UNITS, tolerances(p))


def write_geometry(p: Params = Params()) -> None:
    z0, z1 = -0.01, 0.01  # past the slab on both sides
    write_stl(HERE / "geometry" / "rod.stl", "rod", cylinder(p.R, z0, z1))
    write_stl(HERE / "geometry" / "outer.stl", "outer", cylinder(p.r_o, z0, z1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write expected.yaml and STLs")
    text = expected_yaml()
    if parser.parse_args().write:
        (HERE / "expected.yaml").write_bytes(text.encode("utf-8"))
        write_geometry()
        print(f"wrote {HERE / 'expected.yaml'} and geometry/rod.stl, outer.stl")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
