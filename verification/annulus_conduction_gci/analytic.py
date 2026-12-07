"""Exact answer for the annulus-conduction mesh study (stl mode, three meshes).

The physics of ../annulus_conduction (still air between concentric cylinders,
Q' = 2 pi k (T_h - T_c) / ln(r_o / r_i)), reused from its analytic.py, on a coarser
base mesh so the discretisation error is well above iteration noise:

    background 1.0 mm (offset 0), refinement ratio 1.5, offsets 0 1 2
    -> 1.0, 0.667, 0.444 mm.

The slab is one *base* cell deep (1.0 mm) and stays one cell deep on every mesh. The
cylinders are 720-sided polygons (the parent uses 180), so the polygon's fixed offset
from a true circle, which no mesh refinement removes, is 16 times smaller than the
parent's bound of 0.02 % (under 0.0013 %).

Run ``python analytic.py`` to print expected.yaml, ``--write`` to write it and the
STLs in geometry/.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from foamtools.geometry.stl import write_stl
from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent
N_SEGMENTS = 720
RATIO = 1.5
OFFSETS = (0, 1, 2)


def _parent():
    """../annulus_conduction/analytic.py, loaded by path (it isn't a package)."""
    name = "_annulus_conduction_parent"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, HERE.parent / "annulus_conduction" / "analytic.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@dataclass(frozen=True)
class Params:
    r_i: float = 0.010  # m, as the parent
    r_o: float = 0.026  # m
    depth: float = 0.001  # m, slab depth = base background cell size
    T_h: float = 310.0  # K
    T_c: float = 300.0  # K
    mu: float = 2.0e-5  # Pa s, foamtools library air
    cp: float = 1007.0  # J/(kg K)
    Pr: float = 0.71
    cell: float = 0.001  # m, background cell size at offset 0

    @property
    def k(self) -> float:
        return self.mu * self.cp / self.Pr


def solve(p: Params = Params()) -> dict[str, float]:
    parent = _parent()
    fields = {f: getattr(p, f) for f in asdict(parent.Params())}
    return {"Q_in": parent.solve(parent.Params(**fields))["Q_in"]}


UNITS = {"Q_in": "W"}


def tolerances(p: Params = Params()) -> dict[str, float]:
    # 0.25 % of Q on every mesh; drift allowed by verify is a tenth of that. README.md.
    return {"W": round(0.0025 * solve(p)["Q_in"], 12)}


def expected_yaml(p: Params = Params()) -> str:
    params = {**asdict(p), "k": p.k, "n_segments": N_SEGMENTS, "ratio": RATIO,
              "offsets": list(OFFSETS)}  # fmt: skip
    return _format("annulus_conduction_gci", params, solve(p), UNITS, tolerances(p))


def write_geometry(p: Params = Params()) -> None:
    z0, z1 = -0.01, 0.01  # past the slab on both sides, as the parent
    cyl = _parent().cylinder
    (HERE / "geometry").mkdir(exist_ok=True)
    write_stl(HERE / "geometry" / "inner.stl", "inner", cyl(p.r_i, z0, z1, N_SEGMENTS))
    write_stl(HERE / "geometry" / "outer.stl", "outer", cyl(p.r_o, z0, z1, N_SEGMENTS))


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
