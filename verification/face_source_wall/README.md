# Verification: face source wall

**Tests:** surface heat sources (cht-steady 0.17.0): a face group's `power_W` (a group
of faces of an STL body, a named solid in its ASCII STL) generated at those faces. That
topoSet finds the solid's cells beside the group's patch after the split and makes them
a cellZone; that the region's fvOptions heats that zone with the whole power; that the
heat leaves both ways as conduction sets it; and that the energy balance counts it as
heat in. **Recipe:** `cht-steady` (0.17.0). **Answer known from:** an exact solution
(`analytic.py`).

## The problem

Two conducting walls in stl mode, 0.05 mm square (one background cell, `empty`
sides), between fixed temperatures:

```
x = 0           8 mm                         20 mm
| wall_a  k 1  heater| wall_b  k 10               |
310 K (fixed)      3000 W/m2               300 K (fixed)
```

wall_a's STL holds two named solids, `heater` (its face against wall_b) and `rest`;
`regions.wall_a.faces.heater.power_W` is 7.5e-6 W (3000 W/m² on 2.5e-9 m²). With
R_a = L_a/k_a and R_b = L_b/k_b, the face between the walls sits at

    T_i = (T_hot/R_a + T_cold/R_b + q) / (1/R_a + 1/R_b) = 304.4348 K

1.74e-6 W enters wall_a from its 310 K end, 9.24e-6 W leaves through wall_b's 300 K
end. The walls differ tenfold in k so that most of the heat goes one way and a source
on the wrong side, or spread, is plain to see.

**Controls** (`python analytic.py --control`): no source puts the interface 3.13 K low
(63 x the tolerance) and the heat through wall_b's end 65 x off; the same power spread
through wall_a (a volume source instead of a surface one) the interface 1.57 K low
(31 x) and the split 33 x off.

## What the method does to the answer

foamtools generates the power in wall_a's cells beside the face (one cell here), not
on the face: in the discrete solution the source sits at the cell's centre, half a
cell (25 µm) inside wall_a. `python analytic.py --layer` gives the exact solution for
that source plane:

| quantity | exact (on the face) | half a cell inside | shift |
|---|---|---|---|
| T_interface_A, _B | 304.434783 K | 304.425000 K | −9.8e-3 K |
| T_mean_A | 307.217391 K | 307.249883 K | +3.2e-2 K |
| T_mean_B | 302.217391 K | 302.212500 K | −4.9e-3 K |
| Q_in | 1.73913043e-6 W | 1.71875000e-6 W | −2.04e-8 W |
| Q_out | 9.23913044e-6 W | 9.21875000e-6 W | −2.04e-8 W |
| Q_source | 7.5e-6 W | 7.5e-6 W | 0 |

It scales with q dx / 2k on the solid's side: small for metals at usual cell sizes,
large for a low-k solid with coarse cells (recipe README, stl mode item 9).

## Tolerances

- **0.05 K**, set before running: five times the interface's half-cell shift
  (9.8e-3 K). Otherwise linear profiles, solved exactly by the 1D mesh.
- **Q_source 7.5e-9 W** (1e-3 of the source), set before running: the power the case
  generates, read as what leaves through both ends; no shift.
- **Q_in and Q_out 1.0e-7 W, set after the first run.** They were first set at
  7.5e-9 W, which left out the half-cell shift of the split (2.04e-8 W): the run missed
  by exactly that, −2.038e-8 W on both, and failed. That shift is the method's, known
  and predicted (table above), so the tolerance is now five times it, as for the
  temperatures. The controls stay 33 to 65 times outside it.

## Run

```
foamtools build verification/face_source_wall/case.yaml
foamtools push cases\face_source_wall
foamtools run cases\face_source_wall --watch
foamtools pull cases\face_source_wall
foamtools verify verification/face_source_wall --case cases/face_source_wall
```

400 background cells, 4000 iterations: about 3 s.

## Result

**WSL (v2412), 9 Dec 2026, 0.17.0: VERIFIED.**

| quantity | exact | measured | error | tolerance |
|---|---|---|---|---|
| T_interface_A | 304.434783 K | 304.425 K | −9.8e-3 K | 0.05 K |
| T_interface_B | 304.434783 K | 304.425 K | −9.8e-3 K | 0.05 K |
| T_mean_A | 307.217391 K | 307.25 K | +3.3e-2 K | 0.05 K |
| T_mean_B | 302.217391 K | 302.2125 K | −4.9e-3 K | 0.05 K |
| Q_in | 1.73913043e-6 W | 1.71874996e-6 W | −2.04e-8 W | 1e-7 W |
| Q_out | 9.23913044e-6 W | 9.21875001e-6 W | −2.04e-8 W | 1e-7 W |
| Q_source | 7.5e-6 W | 7.50000005e-6 W | +5e-14 W | 7.5e-9 W |

Energy balance 5.4e-9; drift 0. Every error is the half-cell shift above, to the
printed digits. topoSet: `wall_a_heater_wall_a_to_wall_b` 1 face, its owner cell, a
cellZone of 1 cell; the solver selected `wall_a_heater_heat` on it. Tried by hand on
the built case: a patch name with no patch (a neighbour the group doesn't touch) is
only a topoSet warning, and a zone left with no cells trips the Allrun's check.
Fixture: `tests/data/face_source_wall_run`.

**Mac (v2512), 9 Dec 2026, 0.17.0: VERIFIED**, the WSL run's digits in every quantity
(interface −9.783e-3 K, split −2.038e-8 W, generated +5e-14 W, balance 5.42e-9);
4000 iterations in 1 s.
