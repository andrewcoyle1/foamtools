"""Exact solution for two_resistor_stack: Flow Simulation's two-resistor component
(cht-steady 0.21.0) between a board and a lid, beside a filler.

A 2D case in stl mode (x across, y up, one cell deep in z):

    y = 3 mm  +--------------------------------------+  T_top (fixed)
              |  lid      k_p (high)                 |
    y = 2 mm  +-- top ------+------------------------+
              |  chip  k_j  |  filler   k_f          |
              |  (junction) |                        |
    y = 1 mm  +-- bottom ---+------------------------+
              |  board    k_p (high)                 |
    y = 0     +--------------------------------------+  T_bot (fixed)
              x = 0        4 mm                    10 mm

The chip is a two-resistor component: its top face group reaches the lid through
theta_jc, its bottom face group the board through theta_jb, and its side against the
filler is adiabatic (its x- side lies on the adiabatic domain face). It generates P
uniformly. The plates conduct so well (k_p) that they are isothermal across: then the
chip column and the filler column are each 1D, and this is their exact solution, with
the plates as 1D layers. The resistances are given per package, in K/W, and spread
over each group's STL area A_stl (the group reaches past the domain in x and z, as an
STL face on a domain face must): R'' = theta x A_stl.

Chip column (s from the chip's bottom face, t its thickness, g = P/V uniform):
T(s) = A + B s - g s^2 / (2 k_j), with heat leaving the bottom face through
R_down = R''_jb + t_b/k_p to T_bot and the top through R_up = R''_jc + t_l/k_p to T_top.

``python analytic.py`` prints expected.yaml, ``--write`` overwrites it, ``--geometry``
writes the STLs (the chip's with its named solids top, bottom and rest).
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from pathlib import Path

from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Params:
    width: float = 0.010  # m, the domain in x
    chip_w: float = 0.004  # m, the chip from x = 0
    t_b: float = 0.001  # m, board
    t_c: float = 0.001  # m, chip and filler
    t_l: float = 0.001  # m, lid
    k_p: float = 1.0e4  # W/(m K), board and lid (isothermal across)
    k_j: float = 1000.0  # W/(m K), the junction (a high-conductivity body)
    k_f: float = 1.0  # W/(m K), filler
    R_jc: float = 1.0e-3  # m2 K/W, theta_jc x A_stl
    R_jb: float = 3.0e-3  # m2 K/W, theta_jb x A_stl
    q: float = 2.0e4  # W/m2, the chip's power per footprint area
    T_top: float = 310.0  # K, y+
    T_bot: float = 300.0  # K, y-
    cell: float = 1.0e-4  # m, background cell; the domain's depth in z
    overhang: float = 0.001  # m, the STLs past the domain in x
    z_lo: float = -2.0e-4  # m, the STLs in z (past the one-cell domain)
    z_hi: float = 3.0e-4

    @property
    def a_chip(self) -> float:  # m2, the chip's meshed footprint
        return self.chip_w * self.cell

    @property
    def a_filler(self) -> float:
        return (self.width - self.chip_w) * self.cell

    @property
    def a_stl(self) -> float:  # m2, the top (and bottom) group's STL area
        return (self.chip_w + self.overhang) * (self.z_hi - self.z_lo)

    @property
    def power(self) -> float:
        return self.q * self.a_chip

    @property
    def theta_jc(self) -> float:
        return self.R_jc / self.a_stl

    @property
    def theta_jb(self) -> float:
        return self.R_jb / self.a_stl


def solve(p: Params = Params()) -> dict[str, float]:
    t, k = p.t_c, p.k_j
    g = p.q / t
    R_down = p.R_jb + p.t_b / p.k_p
    R_up = p.R_jc + p.t_l / p.k_p
    # k B = (A - T_bot)/R_down ; -k (B - g t/k) = (A + B t - g t^2/(2k) - T_top)/R_up
    # unknowns A, B:  A - k R_down B = T_bot
    #                 A + (t + k R_up) B = T_top + g t^2/(2k) + g t R_up
    rhs1 = p.T_bot
    rhs2 = p.T_top + g * t * t / (2 * k) + g * t * R_up
    B = (rhs2 - rhs1) / (t + k * R_up + k * R_down)
    A = rhs1 + k * R_down * B
    T_mean = A + B * t / 2 - g * t * t / (6 * k)
    s_star = min(max(k * B / g, 0.0), t)
    T_max = A + B * s_star - g * s_star**2 / (2 * k)
    f_down = (A - p.T_bot) / R_down  # W/m2 out of the chip's bottom
    Q_bottom = f_down * p.a_chip
    Q_top = p.power - Q_bottom
    # filler column: heat down from the lid to the board
    f_fill = (p.T_top - p.T_bot) / (p.t_b / p.k_p + p.t_c / p.k_f + p.t_l / p.k_p)
    T_mean_filler = p.T_bot + f_fill * (p.t_b / p.k_p + p.t_c / (2 * p.k_f))
    Q_fill = f_fill * p.a_filler
    return {
        "Tj_max": T_max,
        "Tj_mean": T_mean,
        "T_mean_filler": T_mean_filler,
        "Q_top": Q_top,  # out of the chip through its top group, into the lid
        "Q_bottom": Q_bottom,  # out through its bottom group, into the board
        "Q_side": 0.0,  # through its side against the filler: adiabatic
        "Q_in_top": Q_fill - Q_top,  # into the case through y+
        "Q_out_bottom": Q_bottom + Q_fill,  # out of the case through y-
    }


# K: 0.01, set before running. Linear profiles but in the chip (a parabola, which the
# 1D finite volume solves exactly at cell centres; its maximum lies between centres by
# g dx^2 / (8 k_j) = 2.5e-5 K); the plates aren't exactly isothermal across (their own
# drop is f t/k_p ~ 1e-3 K): ten times that. W: 1e-3 of the chip's power (8e-6 W) for
# the split and the side; the plates' cross flow is a far smaller share.
TOLERANCE = {"K": 0.01, "W": 8.0e-6}
UNITS = {k: "K" if k.startswith("T") else "W" for k in solve()}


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
    """STLs reaching past the domain on every side but where two bodies meet (an STL
    face on a domain face takes that boundary's faces: CLAUDE.md Lessons)."""
    from foamtools.geometry.stl import write_stl, write_stl_groups

    out = HERE / "geometry"
    out.mkdir(exist_ok=True)
    x0, x1, z0, z1 = -p.overhang, p.width + p.overhang, p.z_lo, p.z_hi
    y1, y2 = p.t_b, p.t_b + p.t_c

    def whole(b):
        return [t for f in b.values() for t in f]

    write_stl(out / "board.stl", "board", whole(box((x0, -p.overhang, z0), (x1, y1, z1))))
    write_stl(out / "lid.stl", "lid", whole(box((x0, y2, z0), (x1, y2 + p.t_l + p.overhang, z1))))
    write_stl(out / "filler.stl", "filler", whole(box((p.chip_w, y1, z0), (x1, y2, z1))))
    c = box((x0, y1, z0), (p.chip_w, y2, z1))
    write_stl_groups(out / "chip.stl", [
        ("top", c["y+"]),
        ("bottom", c["y-"]),
        ("rest", [t for f in ("x-", "x+", "z-", "z+") for t in c[f]]),
    ])  # fmt: skip
    print(f"wrote {out}")


def expected_yaml(p: Params = Params()) -> str:
    params = {
        **asdict(p),
        "a_chip": p.a_chip,
        "a_stl": p.a_stl,
        "power": p.power,
        "theta_jc": p.theta_jc,
        "theta_jb": p.theta_jb,
    }
    return _format("two_resistor_stack", params, solve(p), UNITS, TOLERANCE)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="overwrite expected.yaml")
    parser.add_argument("--geometry", action="store_true", help="write the STLs")
    args = parser.parse_args()
    if args.geometry:
        write_geometry()
        return
    text = expected_yaml()
    if args.write:
        (HERE / "expected.yaml").write_bytes(text.encode("utf-8"))
        print(f"wrote {HERE / 'expected.yaml'}")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
