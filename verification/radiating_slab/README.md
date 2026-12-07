# Verification: radiating slab

**Tests:** the `emissivity` option of the `convective` boundary condition
(`externalWallHeatFluxTemperature`, `coefficient` mode with `emissivity`): grey-body
radiation from a wall to an ambient at T_inf, alongside convection.
**Recipe:** `cht-steady`.
**Answer known from:** an exact 1D solution with one nonlinear equation, solved by
Newton's method to machine precision (`analytic.py`).

## The problem

As `convective_slab`, but with weaker convection and radiation on the cooled face:

```
x = 0                                x = L
| heat flux q'' in      slab k        | h (T - T_inf) + eps sigma (T^4 - T_inf^4)
heated                               cooled
```

| Parameter | Value |
|---|---|
| L, k | 20 mm, 167 W/(m·K) |
| q'' on the heated face | 5000 W/m² (0.5 W) |
| h, emissivity, T_inf on the cooled face | 50 W/(m²·K), 0.9, 323.15 K |

The cooled face settles at **406.430 K**. Radiation carries 16.7 % of the heat. With
convection alone the face would be at 423.150 K, so ignoring the emissivity would
miss by about 17 K. Applying it wrongly in any way that matters for the enclosure
work (wrong T⁴ form, wrong σ, emissivity applied twice) misses by far more than the
tolerance.

σ = 5.670374419e-8 W/(m²·K⁴) here. OpenFOAM computes σ from its own fundamental
constants; any difference in the last digits moves the face temperature by well
under 1e-3 K.

## Mesh and tolerances

As `convective_slab`: 40 cells in x; temperatures **0.01 K**, heat flows
**0.0005 W**. The profile through the slab is linear, so the only error sources are
iteration convergence and the boundary condition's linearisation of T⁴, which
converges to the exact value. Set before running.

## Status

- [x] Exact solution, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run on the Mac: **VERIFIED**

### Result: cht-steady 0.1.1, OpenFOAM v2512, 5 Dec 2026

`foamtools verify verification/radiating_slab --case cases/radiating_slab`: every quantity passes,
energy-balance mismatch 0. All temperatures 7.9e-5 K low, uniformly: that's the cooled-face value, carried through the slab. The likely cause is OpenFOAM's Stefan-Boltzmann constant differing in the last digits from the CODATA value used here, as anticipated above; it's 125 times inside the tolerance.

A trimmed copy of this run is in `tests/data/radiating_slab_run`, re-checked by pytest.

(The first attempt, with cht-steady 0.1.0, stopped at start-up: with one region,
`splitMeshRegions` writes no region mesh. Fixed in 0.1.1.)
