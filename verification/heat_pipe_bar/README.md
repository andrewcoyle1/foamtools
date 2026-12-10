# Verification: heat pipe bar (a heat pipe as Flow Simulation models one)

**Tests:** a solid at Flow Simulation's heat-pipe conductivity (k 50000 W/(m K)) between
solids of k 200 (a 250x contrast at the coupled walls), with the heat pipe's Effective
Thermal Resistance as a contact resistance on its heat-in face; three STL solids in a
line, solids only.
**Recipe:** `cht-steady` (0.25.0; no recipe change: the add-in renders a heat pipe as a
material and a contact resistance).
**Answer known from:** an exact 1D solution (`analytic.py`).

## The problem

Flow Simulation's help, "Heat Pipes" (`UG_HTML/main/t/5x.html`): the heat pipe "is
considered as a solid component of highly conductive material", with ΔT = Q·R,
R = R_wall + R_cont, R_cont "the specified Effective Thermal Resistance applied to the
heat in surface", R_wall = L/(A·k), k = 50000 W/(m·K); its side walls are ordinary walls.
"Create a Heat Pipe" (`t/9c.html`): one component, its Heat in Faces and Heat out Faces,
the Effective Thermal Resistance applied to the heat-in faces only.

Here, along z with a 1 mm × 1 mm cross-section (one background cell; the sides empty):
an aluminium heater (10 mm, k 200, 0.5 W generated, its far end adiabatic), the heat-in
contact (2 K/W, so R'' = 2 K/W × 1 mm² = 2e-6 m²K/W), a 100 mm heat pipe (k 50000:
R_wall = 2 K/W), and an aluminium sink (5 mm, k 200) held at 323.15 K at its far end.
The pipe and the sink touch with no resistance (Flow Simulation applies none at the
heat-out faces).

| Exact | Value |
|---|---|
| Adiabatic face | 350.15 K |
| Heater side of the heat-in contact | 337.65 K |
| Pipe, heat-in face | 336.65 K |
| Pipe, heat-out face = sink's | 335.65 K |
| Contact jump (Q R_cont) | 1.000 K |
| Pipe drop (Q L/(A k)) | 1.000 K |
| Heat generated, out of the cold face | 0.5 W |

A copper bar (k 400) in the pipe's place would drop 250 K; a pipe whose contact were
lost would be 1 K cooler at the heater.

## Mesh

Background 1 × 1 × 115 (1 mm), level 0: 10 heater, 100 pipe and 5 sink cells.
3000 iterations.

## Tolerances (set before running)

Temperatures **0.01 K** (as composite_wall: 1 % of the pipe's own 1 K drop and of the
contact's 1 K jump), heat **1 %** of 0.5 W (5e-3 W), as composite_wall_stl. The field is
quadratic in the heater and linear elsewhere, so face values are exact on this mesh;
the risk is the coupled solve with a 250x conductivity contrast not settling.

## Status

- [x] Exact solution, STLs, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run in WSL (v2412): **VERIFIED**
- [ ] Run on the Mac (v2512)

### Result: cht-steady 0.25.0, OpenFOAM v2412 (WSL), 10 Dec 2026

`foamtools verify verification/heat_pipe_bar --case <run>`: every temperature exact to
the printed digits (error 0 at 1e-7 K against 0.01 K): adiabatic face 350.15 K, both
sides of the heat-in contact 337.65 / 336.65 K, the pipe's heat-out face 335.65 K; the
contact jump and the pipe's drop 1.000000 K each; heat out of the cold face −1e-9 W
(tolerance 5e-3 W); energy-balance mismatch 2.0e-9; settled. The 250x contrast cost
nothing: the run took 2 s. A trimmed copy is in `tests/data/heat_pipe_bar_run`.

On the Mac:

```
foamtools build verification/heat_pipe_bar/case.yaml
foamtools push cases/heat_pipe_bar ; foamtools run cases/heat_pipe_bar --watch ; foamtools pull cases/heat_pipe_bar
foamtools verify verification/heat_pipe_bar --case cases/heat_pipe_bar
```
