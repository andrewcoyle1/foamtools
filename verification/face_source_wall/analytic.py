"""Exact solution for face_source_wall: a surface heat source on a face group
(cht-steady 0.17.0), between two conducting walls.

A 1D composite wall in stl mode, 0.05 mm deep and wide (one cell):

    x = 0           8 mm                         20 mm
    | wall_a  k_a  heater| wall_b  k_b                |
    T_hot (fixed)        q (W/m2)             T_cold (fixed)

wall_a's face against wall_b is a face group ``heater`` (a named solid in its STL) with
``power_W`` = q x area. With R_a = L_a/k_a and R_b = L_b/k_b (per unit area), the face
between the walls sits at

    T_i = (T_hot/R_a + T_cold/R_b + q) / (1/R_a + 1/R_b)

and the heat leaving through each end follows. foamtools puts the power into the
cells of wall_a beside the face (one cell, dx thick): the face then sits
q R_b (dx/2) / (k_a (R_a + R_b)) below T_i (about 0.01 K here; ``--layer`` prints it),
a fifth of the tolerance. Controls (``--control``): no source, or the same power
spread through wall_a as a volume source; each moves T_i by 30 to 60 times the
tolerance.

``python analytic.py`` prints expected.yaml, ``--write`` overwrites it,
``--geometry`` writes the STLs (wall_a's with its named solids heater and rest).
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Params:
    L_a: float = 0.008  # m, wall_a
    k_a: float = 1.0  # W/(m K)
    L_b: float = 0.012  # m, wall_b
    k_b: float = 10.0  # W/(m K)
    q: float = 3000.0  # W/m2 on wall_a's face against wall_b
    T_hot: float = 310.0  # K, x = 0
    T_cold: float = 300.0  # K, x = L_a + L_b
    cell: float = 5.0e-5  # m, the background cell (and the cross-section's side)
    spread: bool = False  # control: the power through wall_a instead (a volume source)

    @property
    def area(self) -> float:
        return self.cell * self.cell

    @property
    def power(self) -> float:
        return self.q * self.area


def solve(p: Params = Params()) -> dict[str, float]:
    Ra, Rb = p.L_a / p.k_a, p.L_b / p.k_b
    if not p.spread:
        Ti = (p.T_hot / Ra + p.T_cold / Rb + p.q) / (1 / Ra + 1 / Rb)
        mean_a = (p.T_hot + Ti) / 2
    else:  # uniform volume source g = q/L_a in wall_a: its heat leaves both ways
        g = p.q / p.L_a
        # flux along +x f(x) = f0 + g x, so T(x) = T_hot - (f0 x + g x^2 / 2) / k_a; at
        # x = L_a the flux f0 + q goes on into B: (T_i - T_cold) / R_b
        f0 = (p.T_hot - p.T_cold - p.q * (Rb + p.L_a / (2 * p.k_a))) / (Ra + Rb)
        Ti = p.T_hot - (f0 * p.L_a + g * p.L_a**2 / 2) / p.k_a
        mean_a = p.T_hot - (f0 * p.L_a / 2 + g * p.L_a**2 / 6) / p.k_a
    q_in = (p.T_hot - Ti) / Ra if not p.spread else f0
    q_out = (Ti - p.T_cold) / Rb
    return _with_face_goals(
        {
            "T_interface_A": Ti,
            "T_interface_B": Ti,
            "T_mean_A": mean_a,
            "T_mean_B": (Ti + p.T_cold) / 2,
            "Q_in": q_in * p.area,
            "Q_out": q_out * p.area,
            "Q_source": (q_out - q_in) * p.area,
        }
    )


def _with_face_goals(v: dict[str, float]) -> dict[str, float]:
    """The heater group's own outputs (cht-steady 0.18.0): it is the whole face between
    the walls, so its mean and maximum are T_i and the heat through it is what goes on
    into wall_b."""
    return {**v, "T_heater_mean": v["T_interface_A"], "T_heater_max": v["T_interface_A"],
            "Q_heater": v["Q_out"]}  # fmt: skip


def shifted(p: Params = Params(), depth: float | None = None) -> dict[str, float]:
    """The same quantities with the power generated on a plane ``depth`` inside wall_a
    (default half a cell: the centre of the cell foamtools heats), not on its face."""
    d = p.cell / 2 if depth is None else depth
    Ra, Rb = (p.L_a - d) / p.k_a, d / p.k_a + p.L_b / p.k_b  # either side of the plane
    Ts = (p.T_hot / Ra + p.T_cold / Rb + p.q) / (1 / Ra + 1 / Rb)
    Ti = Ts - (Ts - p.T_cold) * (d / p.k_a) / Rb
    q_in, q_out = (p.T_hot - Ts) / Ra, (Ts - p.T_cold) / Rb
    return _with_face_goals(
        {
            "T_interface_A": Ti,
            "T_interface_B": Ti,
            "T_mean_A": ((p.T_hot + Ts) * (p.L_a - d) + (Ts + Ti) * d) / (2 * p.L_a),
            "T_mean_B": (Ti + p.T_cold) / 2,
            "Q_in": q_in * p.area,
            "Q_out": q_out * p.area,
            "Q_source": (q_out - q_in) * p.area,
        }
    )


def layer_offset(p: Params = Params()) -> float:
    """How far below T_i the face sits with the power in one cell of wall_a."""
    return shifted(p)["T_interface_A"] - solve(p)["T_interface_A"]


# K: 0.05, five times the face's half-cell offset (0.0098 K). Q_in, Q_out: the
# half-cell shift moves 2.04e-8 W of the split from wall_a's end to wall_b's; first set
# at 7.5e-9 (1e-3 of the source), which left that shift out: the WSL run missed by it
# exactly (README). Now five times it, 1.0e-7 W. Q_source, the heat generated, has no
# such shift: 1e-3 of the source.
TOLERANCE = {"K": 0.05, "W": 7.5e-9, "Q_in": 1.0e-7, "Q_out": 1.0e-7, "Q_heater": 1.0e-7}
UNITS = {k: "K" if k.startswith("T") else "W" for k in solve()}


def controls() -> dict[str, dict[str, float]]:
    p = Params()
    return {
        "no source": solve(replace(p, q=0.0)),
        "the power spread through wall_a": solve(replace(p, spread=True)),
    }


def box(lo, hi):
    """A box's 12 triangles, outward, by face: x-, x+, y-, y+, z-, z+."""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    c = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]  # fmt: skip
    quads = {
        "x-": (0, 4, 7, 3), "x+": (1, 2, 6, 5), "y-": (0, 1, 5, 4),
        "y+": (3, 7, 6, 2), "z-": (0, 3, 2, 1), "z+": (4, 5, 6, 7),
    }  # fmt: skip
    return {f: [(c[a], c[b], c[d]), (c[a], c[d], c[e])] for f, (a, b, d, e) in quads.items()}


def write_geometry(p: Params = Params()) -> None:
    """STLs reaching past the domain on every side but between the two walls (an STL
    face on a domain face takes that boundary's faces: CLAUDE.md Lessons)."""
    from foamtools.geometry.stl import write_stl, write_stl_groups

    out = HERE / "geometry"
    out.mkdir(exist_ok=True)
    side = (-2 * p.cell, 3 * p.cell)
    a = box((-0.001, side[0], side[0]), (p.L_a, side[1], side[1]))
    write_stl_groups(out / "wall_a.stl", [
        ("heater", a["x+"]),
        ("rest", [t for f in ("x-", "y-", "y+", "z-", "z+") for t in a[f]]),
    ])  # fmt: skip
    b = box((p.L_a, side[0], side[0]), (p.L_a + p.L_b + 0.001, side[1], side[1]))
    write_stl(out / "wall_b.stl", "wall_b", [t for f in b.values() for t in f])
    print(f"wrote {out}")


def expected_yaml(p: Params = Params()) -> str:
    params = {**asdict(p), "area": p.area, "power": p.power}
    params.pop("spread")
    return _format("face_source_wall", params, solve(p), UNITS, TOLERANCE)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="overwrite expected.yaml")
    parser.add_argument("--control", action="store_true", help="print the controls' answers")
    parser.add_argument("--layer", action="store_true", help="print the half-cell shift's offsets")
    parser.add_argument("--geometry", action="store_true", help="write the STLs")
    args = parser.parse_args()
    if args.geometry:
        write_geometry()
        return
    if args.layer:
        exact, got = solve(), shifted()
        for k, v in got.items():
            tol = TOLERANCE.get(k, TOLERANCE[UNITS[k]])
            print(f"  {k}: {v:.10g} (off {v - exact[k]:+.4g}, tolerance {tol})")
        return
    if args.control:
        exact = solve()
        for name, got in controls().items():
            print(name)
            for k, v in got.items():
                off, tol = v - exact[k], TOLERANCE.get(k, TOLERANCE[UNITS[k]])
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
