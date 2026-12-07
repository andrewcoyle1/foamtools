# Verification: composite wall with a contact resistance

**Tests:** steady conduction in two solid regions, a uniform volumetric heat source,
a contact resistance on a solid–solid interface, a fixed-temperature wall, an
adiabatic wall, and the energy balance.
**Recipe:** `cht-steady` (once it exists).
**Answer known from:** an exact 1D solution (`analytic.py`).

## The problem

```
x = 0                  x = L_A                      x = L_A + L_B
| heater (A)            |  R''  | spreader (B)              |
| k_A, q''' uniform     |       | k_B, no source            |
adiabatic             interface                        T = T0
```

| Parameter | Value | Note |
|---|---|---|
| L_A, k_A | 10 mm, 150 W/(m·K) | silicon-like heater |
| q''' | 5.0e6 W/m³ | uniform in A, gives 5 W |
| R'' | 1.0e-4 m²·K/W | the same value as a 0.8 mm filler at 8 W/(m·K) |
| L_B, k_B | 20 mm, 167 W/(m·K) | 6061-T6-like spreader |
| T0 | 323.15 K | fixed on B's outer face |
| Cross-section | 10 mm × 10 mm | 1 cell, `empty` sides, so the case is 1D |

All the heat made in A crosses the interface, so the heat flux is fixed at
q'' = q''' L_A = 5e4 W/m², and every temperature follows in closed form (see the
docstring in `analytic.py`). The values the case must reproduce are in
`expected.yaml`, which `analytic.py --write` generates. Never edit it by hand.

The temperature jump across the interface is exactly **5.000 K**. That's the number
that catches the most likely implementation mistake: applying the contact resistance
on both sides of the coupled interface when the solver expects it once (or the
reverse) doubles or loses the jump. Check how the v2512 CHT tutorial specifies
`thicknessLayers` / `kappaLayers` before building the recipe, and let this case
confirm it.

## Mesh

Built with blockMesh only, no STL: two blocks in x, each its own cellZone, then
`splitMeshRegions -cellZones`. So the `cht-steady` recipe needs a geometry mode for
blockMesh-defined zones as well as for STL bodies.

| Region | Cells in x | Δx |
|---|---|---|
| heater (A) | 20 | 0.5 mm |
| spreader (B) | 40 | 0.5 mm |

One cell in y and z, with `empty` patches front, back, top and bottom.

## How each quantity is measured

`measure.yaml` holds the exact expressions `foamtools verify` uses; this table says
the same in words.

| Quantity | Measured as |
|---|---|
| `T_adiabatic_face` | area-average T on A's x = 0 patch |
| `T_A_interface`, `T_B_interface` | area-average T on each side of the interface patch pair |
| `T_cold_face` | area-average T on B's outer patch (equals the BC, a sanity check) |
| `T_mean_A`, `T_mean_B` | volume-average T in each region |
| `contact_jump` | `T_A_interface − T_B_interface` |
| `Q_source` | the source's integrated heat (from the source definition) |
| `Q_cold_face` | wall heat flow through B's outer patch, as a positive number leaving |

The energy balance is `Q_cold_face` against `Q_source`.

## Tolerances

Temperatures: **0.01 K**. Heat flows: **0.005 W** (0.1 % of 5 W).

Justification, for second-order finite volumes on this mesh:
- B's profile is linear, so B's values should be exact up to solver tolerance.
- A's profile is a parabola. The adiabatic face value equals the first cell's value,
  which is low by q'''(Δx/2)²/(2k_A) ≈ 1.0e-3 K. The mean over cell centres is low
  by q'''Δx²/(24k_A) ≈ 3.5e-4 K.
- 0.01 K is about ten times the largest expected discretisation error, leaving room
  for the solver's convergence tolerance. A result outside it means a real error,
  most likely in the contact resistance, the source or a boundary condition.

These tolerances were set before any run. Don't loosen them to make a run pass;
find the cause.

## Status

- [x] Exact solution and `expected.yaml`
- [x] `case.yaml` (validated against the `cht-steady` schema; a test checks it matches `analytic.py`)
- [x] Run on the Mac: **VERIFIED**

### Result: cht-steady 0.1.0, OpenFOAM v2512, 5 Dec 2026

Mesh as above (20 + 40 cells). 2000 iterations; residuals below 1e-8 from
iteration 24. `foamtools verify verification/composite_wall --case cases/composite_wall`:

| Quantity | Expected | Measured | Error | Tolerance |
|---|---|---|---|---|
| T_adiabatic_face | 335.804691 K | 335.804691 K | 0.000000 | 0.01 |
| T_A_interface | 334.138024 K | 334.138024 K | 0.000000 | 0.01 |
| T_B_interface | 329.138024 K | 329.138024 K | 0.000000 | 0.01 |
| T_cold_face | 323.150000 K | 323.150000 K | 0.000000 | 0.01 |
| T_mean_A | 335.249135 K | 335.250524 K | +0.001389 | 0.01 |
| T_mean_B | 326.144012 K | 326.144012 K | 0.000000 | 0.01 |
| contact_jump | 5.000000 K | 5.000000 K | 0.000000 | 0.01 |
| Q_source | 5.000000 W | 5.000000 W | 0.000000 | 0.005 |
| Q_cold_face | 5.000000 W | 5.000000 W | -3e-8 | 0.005 |

Energy balance mismatch 6e-9. The contact resistance is applied once (jump exactly
5 K) with `thicknessLayers`/`kappaLayers` set identically on both sides, as in the
v2512 tutorial.

The only non-zero temperature error is the heater's mean, +1.4e-3 K. That's the
second-order discretisation of the parabolic profile: the cell-centre values sit
slightly above the exact curve, which is also why the adiabatic face value comes
out exact. It's larger than the 3.5e-4 K estimated above, which assumed exact
cell-centre values, but seven times inside the tolerance. The linear spreader is
exact, as expected.

A trimmed copy of this run's output files is in `tests/data/composite_wall_run`, so
`pytest` re-checks the comparison on every change.
