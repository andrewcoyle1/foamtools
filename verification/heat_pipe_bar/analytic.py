"""Exact solution for heat_pipe_bar: a heat pipe as Flow Simulation models one.

Flow Simulation's Heat Pipe (its help "Heat Pipes", UG_HTML/main/t/5x.html) is "a solid
component of highly conductive material", k = 50000 W/(m K), with an Effective Thermal
Resistance R_cont (K/W) "applied to the heat in surface": dT = Q (R_wall + R_cont),
R_wall = L / (A k). The foamtools add-in renders it that way (the body's material at
k 50000, a contact resistance R_cont x A between it and the body at its heat-in faces).
This problem checks a run of such a case: a heater (uniform generation, its far end
adiabatic), the heat-in contact, a 100 mm heat pipe, and a sink held at T0 at its far
end, in a line along z, one 1 mm cell across. Heat flows along z only:

    T_cold_face      = T0
    T_sink_interface = T0 + Q L_S / (k_S A)      (sink, pipe touch: no resistance)
    T_pipe_out       = T_sink_interface
    T_pipe_in        = T_pipe_out + Q L_P / (k_P A)
    T_heater_iface   = T_pipe_in + Q R_cont
    T_adiabatic_face = T_heater_iface + Q L_H / (2 k_H A)

with Q = q L_H A. The point is the conductivity contrast (50000 against 200 in the
neighbours): the pipe's own drop is Q R_wall = 1 K, the contact's 1 K, the sink's 12.5 K.
Run ``python analytic.py`` to print expected.yaml, ``--write`` to write it and the STLs.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from pathlib import Path

from foamtools.geometry.stl import write_stl
from foamtools.verification import expected_yaml as _format

HERE = Path(__file__).resolve().parent
OVERHANG = 0.002  # m, how far the boxes run past the domain (except where they touch)


@dataclass(frozen=True)
class Params:
    cell: float = 0.001  # m, the cross-section's side (one background cell)
    L_H: float = 0.01  # m, heater
    L_P: float = 0.1  # m, heat pipe
    L_S: float = 0.005  # m, sink
    k_H: float = 200.0  # W/(m K)
    k_P: float = 50000.0  # W/(m K): Flow Simulation's heat pipe
    k_S: float = 200.0
    Q: float = 0.5  # W generated in the heater
    R_cont: float = 2.0  # K/W, the Effective Thermal Resistance at the heat-in face
    T0: float = 323.15  # K, the sink's far end

    @property
    def area(self) -> float:
        return self.cell * self.cell


UNITS = {
    "T_adiabatic_face": "K",
    "T_heater_interface": "K",
    "T_pipe_in": "K",
    "T_pipe_out": "K",
    "T_sink_interface": "K",
    "T_cold_face": "K",
    "T_mean_pipe": "K",
    "contact_jump": "K",
    "pipe_drop": "K",
    "Q_source": "W",
    "Q_cold_face": "W",
}


def solve(p: Params = Params()) -> dict[str, float]:
    a = p.area
    sink = p.T0 + p.Q * p.L_S / (p.k_S * a)
    pipe_in = sink + p.Q * p.L_P / (p.k_P * a)
    heater = pipe_in + p.Q * p.R_cont
    hot = heater + p.Q * p.L_H / (2 * p.k_H * a)
    return {
        "T_adiabatic_face": hot,
        "T_heater_interface": heater,
        "T_pipe_in": pipe_in,
        "T_pipe_out": sink,
        "T_sink_interface": sink,
        "T_cold_face": p.T0,
        "T_mean_pipe": 0.5 * (pipe_in + sink),
        "contact_jump": heater - pipe_in,
        "pipe_drop": pipe_in - sink,
        "Q_source": p.Q,
        "Q_cold_face": p.Q,
    }


def tolerances(p: Params = Params()) -> dict[str, float]:
    # Set before running (README): 0.01 K as composite_wall (1 % of the pipe's own
    # 1 K drop and of the contact's 1 K jump); heat 1 % of Q, as composite_wall_stl.
    return {"K": 0.01, "W": round(0.01 * p.Q, 12)}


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


def bodies(p: Params = Params()):
    """Heater, pipe, sink along z: touching at z = L_H and L_H + L_P exactly; every
    other face OVERHANG past the domain."""
    o, c = OVERHANG, p.cell
    z1, z2, z3 = p.L_H, p.L_H + p.L_P, p.L_H + p.L_P + p.L_S
    return {
        "heater": box((-o, -o, -o), (c + o, c + o, z1)),
        "pipe": box((-o, -o, z1), (c + o, c + o, z2)),
        "sink": box((-o, -o, z2), (c + o, c + o, z3 + o)),
    }


def expected_yaml(p: Params = Params()) -> str:
    params_out = {**asdict(p), "area": p.area}
    return _format("heat_pipe_bar", params_out, solve(p), UNITS, tolerances(p))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true")
    text = expected_yaml()
    if parser.parse_args().write:
        (HERE / "expected.yaml").write_bytes(text.encode("utf-8"))
        for name, tris in bodies().items():
            write_stl(HERE / "geometry" / f"{name}.stl", name, tris)
        print("wrote expected.yaml and geometry/heater.stl, pipe.stl, sink.stl")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
