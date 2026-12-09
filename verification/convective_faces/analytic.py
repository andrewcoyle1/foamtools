"""Exact solution for convective_faces: heat transfer coefficients (Flow Simulation's
outer wall with a heat transfer coefficient; cht-steady 0.22.0) on a fluid's and a
solid's domain face and on a solid's face group.

A 2D case in stl mode (x across, y up, one cell deep in z, gravity -y):

    y = 3 mm  +--------------------------------------+  top: h3 to T3 (convective)
              |  cap      k_c, heat g_c               |
    y = 2 mm  +-- slab's face group `cooled` --------+  h2 to T2 on the slab's side,
              |  slab     k_s, heat g_s               |  adiabatic on the cap's
    y = 1 mm  +--------------------------------------+
              |  air      (still: warmer above)       |
    y = 0     +--------------------------------------+  bottom: h1 to T1 (convective)
              x = 0                               10 mm

The ends (x-, x+) are adiabatic, so every layer is 1D. The slab's top face group loses
heat to an outside fluid at T2 through h2 and touches nothing in the model: the cap
above it sees an adiabatic face. So the cap's heat leaves only through the top, and
the slab's both up through `cooled` and down through the air (conduction: the air is
stably stratified, so it stays still) and the bottom face.

Slab (s up from its bottom face, thickness t_s, g_s uniform): T = A + B s - g s^2/(2k);
down: k B = (A - T1) / (t_a/k_a + 1/h1); up: g t - k B = (T(t) - T2) h2.
Cap (bottom adiabatic): T = T_f + g_c (t_c^2 - s^2) / (2 k_c), T_f = T3 + g_c t_c/h3.

``python analytic.py`` prints expected.yaml, ``--write`` overwrites it, ``--geometry``
writes the STLs (the slab's with its named solids cooled and rest).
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
    t_a: float = 0.001  # m, air
    t_s: float = 0.001  # m, slab
    t_c: float = 0.001  # m, cap
    # air (the material's mu cp / Pr, constant)
    mu: float = 1.8e-5  # Pa s
    cp_a: float = 1007.0  # J/(kg K)
    Pr: float = 0.7
    k_s: float = 10.0  # W/(m K), slab
    k_c: float = 5.0  # W/(m K), cap
    q_s: float = 1000.0  # W/m2, the slab's heat per footprint area
    q_c: float = 500.0  # W/m2, the cap's
    h1: float = 50.0  # W/(m2 K), bottom (air side)
    T1: float = 300.0  # K
    h2: float = 30.0  # W/(m2 K), the slab's face group
    T2: float = 300.0  # K
    h3: float = 100.0  # W/(m2 K), top (cap side)
    T3: float = 310.0  # K
    cell: float = 1.0e-4  # m, background cell; the domain's depth in z
    overhang: float = 0.001  # m, the STLs past the domain
    z_lo: float = -2.0e-4  # m, the STLs in z (past the one-cell domain)
    z_hi: float = 3.0e-4

    @property
    def k_a(self) -> float:
        return self.mu * self.cp_a / self.Pr

    @property
    def area(self) -> float:  # m2, a layer's meshed footprint
        return self.width * self.cell

    @property
    def power_slab(self) -> float:
        return self.q_s * self.area

    @property
    def power_cap(self) -> float:
        return self.q_c * self.area


def centres(t: float, cell: float) -> list[float]:
    n = round(t / cell)
    return [(i + 0.5) * cell for i in range(n)]


def solve(p: Params = Params()) -> dict[str, float]:
    k, t = p.k_s, p.t_s
    g = p.q_s / t
    R_dn = p.t_a / p.k_a + 1 / p.h1
    B = (p.T2 - p.T1 + g * t * t / (2 * k) + g * t / p.h2) / (k * R_dn + t + k / p.h2)
    A = p.T1 + k * B * R_dn
    q_dn = k * B  # W/m2 down out of the slab
    q_up = p.q_s - q_dn  # W/m2 up through `cooled`

    def T_slab(s: float) -> float:
        return A + B * s - g * s * s / (2 * k)

    gc = p.q_c / p.t_c
    T_cap_face = p.T3 + p.q_c / p.h3

    def T_cap(s: float) -> float:
        return T_cap_face + gc * (p.t_c**2 - s * s) / (2 * p.k_c)

    T_bottom = p.T1 + q_dn / p.h1
    return {
        # region means (exact) and maxima (the hottest cell centre)
        "T_mean_slab": A + B * t / 2 - g * t * t / (6 * k),
        "T_max_slab": max(T_slab(s) for s in centres(t, p.cell)),
        "T_mean_cap": T_cap_face + gc * p.t_c**2 / (3 * p.k_c),
        "T_max_cap": max(T_cap(s) for s in centres(p.t_c, p.cell)),
        "T_mean_air": T_bottom + q_dn * p.t_a / (2 * p.k_a),
        # face temperatures
        "T_cooled": T_slab(t),  # = T2 + q_up / h2
        "T_bottom": T_bottom,
        "T_top": T_cap_face,
        # heat flows, W
        "Q_up": q_up * p.area,  # out of the slab through `cooled`
        "Q_down": q_dn * p.area,  # out of the slab into the air
        "Q_bottom": q_dn * p.area,  # out of the air through the bottom face
        "Q_top": p.power_cap,  # out of the cap through the top face
        "Q_cap_slab": 0.0,  # between cap and slab: none (the group is adiabatic there)
    }


# K: 0.01, set before running. The profiles are linear (air) or parabolic (slab, cap);
# the 1D finite volume solves a parabola exactly at cell centres, but a boundary face
# is half a cell from its centre: the slab's and cap's cell values sit g dx^2 / (8 k)
# off (1.3e-4 and 1.3e-4 K); the still air's own motion should be nil. W: 1e-3 of
# the slab's power (1e-6 W).
TOLERANCE = {"K": 0.01, "W": 1.0e-6}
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
    """STLs reaching past the domain on every side but where two bodies meet or a
    body meets the air (an STL face on a domain face takes that boundary's faces:
    CLAUDE.md Lessons)."""
    from foamtools.geometry.stl import write_stl, write_stl_groups

    out = HERE / "geometry"
    out.mkdir(exist_ok=True)
    x0, x1, z0, z1 = -p.overhang, p.width + p.overhang, p.z_lo, p.z_hi
    y1, y2 = p.t_a, p.t_a + p.t_s
    cap = box((x0, y2, z0), (x1, y2 + p.t_c + p.overhang, z1))
    write_stl(out / "cap.stl", "cap", [t for f in cap.values() for t in f])
    s = box((x0, y1, z0), (x1, y2, z1))
    write_stl_groups(out / "slab.stl", [
        ("cooled", s["y+"]),
        ("rest", [t for f in ("x-", "x+", "y-", "z-", "z+") for t in s[f]]),
    ])  # fmt: skip
    print(f"wrote {out}")


def expected_yaml(p: Params = Params()) -> str:
    params = {
        **asdict(p),
        "k_a": p.k_a,
        "area": p.area,
        "power_slab": p.power_slab,
        "power_cap": p.power_cap,
    }
    return _format("convective_faces", params, solve(p), UNITS, TOLERANCE)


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
