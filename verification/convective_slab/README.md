# Verification: convective slab

**Tests:** the `heat_flux` and `convective` boundary conditions
(`externalWallHeatFluxTemperature` in `flux` and `coefficient` modes), and the energy
balance when heat enters through a boundary instead of a source.
**Recipe:** `cht-steady`.
**Answer known from:** an exact 1D solution (`analytic.py`).

## The problem

```
x = 0                                x = L
| heat flux q'' in      slab k        | convection: h, T_inf
heated                               cooled
```

| Parameter | Value |
|---|---|
| L, k | 20 mm, 167 W/(m·K) |
| q'' on the heated face | 5000 W/m² (0.5 W over 10 mm × 10 mm) |
| h, T_inf on the cooled face | 500 W/(m²·K), 323.15 K |
| Cross-section | 10 mm × 10 mm, 1 cell, `empty` sides |

All the heat crosses the slab, so T(cooled) = T_inf + q''/h = **333.150 K** and
T(heated) = T(cooled) + q''L/k = **333.749 K**. The convective face carries the
larger part of the temperature difference (10 K against 0.6 K through the slab), so
an error in how the convective condition is applied shows up directly.

## Mesh

40 cells in x (Δx = 0.5 mm), one cell in y and z.

## Tolerances

Temperatures **0.01 K**, heat flows **0.0005 W** (0.1 % of 0.5 W). The profile is
linear, which second-order finite volumes reproduce exactly, and both boundary
conditions are exact for a linear profile once converged. So any error comes from
iteration convergence, which at 2000 iterations on 40 cells is far below these
tolerances. Set before running.

## Status

- [x] Exact solution, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run on the Mac: **VERIFIED**

### Result: cht-steady 0.1.1, OpenFOAM v2512, 5 Dec 2026

`foamtools verify verification/convective_slab --case cases/convective_slab`: every quantity passes,
energy-balance mismatch 0. Both faces exact to 1e-6 K: the profile is linear and both boundary conditions are exact for it, as expected.

A trimmed copy of this run is in `tests/data/convective_slab_run`, re-checked by pytest.

(The first attempt, with cht-steady 0.1.0, stopped at start-up: with one region,
`splitMeshRegions` writes no region mesh. Fixed in 0.1.1.)
