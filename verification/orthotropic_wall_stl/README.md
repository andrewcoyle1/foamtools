# Verification: orthotropic wall (stl mode, a solid with k along x, y, z)

**Tests:** an orthotropic solid (`k_W_per_mK: [kx, ky, kz]`): the solver's directional
conductivity (`constAnIso` transport, `coordinateSystem`), the coupled wall's
directional kappa (`kappaMethod directionalSolidThermo`, `alphaAni Anialpha`), and heat
flows of the orthotropic solid read from its neighbour (`wallHeatFlux` rates solids
with the isotropic |k|).
**Recipe:** `cht-steady` (0.15.0).
**Answer known from:** an exact solution, the same one as `composite_wall` with the
heater's k = k_z (`analytic.py` imports it).

## The problem

`composite_wall_stl` laid along z, with the heater's conductivity (150, 100, 15) W/(m K)
along x, y, z. Heat flows along z only, so only k_z = 15 counts: the heater's rise is
10x composite_wall_stl's. Taking |k| (180.9), kx or ky would put it 7-12x too small. A
10 mm heater (heat source, adiabatic far end) against a 20 mm aluminium spreader (k 167,
far end 323.15 K), contact resistance 1e-4 m²K/W. The cross-section is one 0.25 mm cell;
the power (0.003125 W) keeps composite_wall's heat flux.

| Exact | Value |
|---|---|
| Adiabatic face | 350.8047 K |
| Heater side of the contact | 334.1380 K |
| Spreader side of the contact | 329.1380 K |
| Jump across the contact | 5.000 K |
| Heater mean | 345.2491 K |
| Heat through the contact and out of the cold face | 0.003125 W |

## Mesh

Background 120 × 1 × 1 (0.25 mm), level 0. splitMeshRegions gives 40 heater cells and
80 spreader cells. 2000 iterations.

## Tolerances

As composite_wall_stl, set before running: temperatures **0.01 K**, heat flow **1 %**.
Face values are exact on any mesh (quadratic in the heater, linear in the spreader). The
heater's cell-centred mean is off by the midpoint rule's q h²/(24 k), 10x
composite_wall_stl's for k 15 instead of 150.

## What this found

- The first run, on composite_wall_stl's 0.5 mm cells, failed on the heater mean only:
  +13.9 mK against 10 mK, exactly q h²/(24 k) for 20 cells (every face within 6e-7 K).
  Halving the cell (0.25 mm, 40 heater cells) brought it to 3.47 mK, a quarter, as h²
  says. The tolerance was not changed.
- With isotropic kappa at the coupled wall (`kappaMethod solidThermo`, a scratch copy of
  the verified case, solver only): every temperature 33-121 K off and the heat out 12x
  too large. The directional kappa at the contact is what makes it right.
- No v2412 tutorial has an anisotropic solid: the `coordinateSystem` entry (cartesian,
  origin 0, rotation none) was checked by running it (the solver prints "Adding
  coordinateSystems" and reads it without a warning).

## Status

- [x] Exact solution, STLs, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run locally (WSL, v2412): **VERIFIED**
- [x] Run on the Mac (v2512), 9 Dec 2026, 0.15.0: **VERIFIED**, the WSL run's digits (faces
  within 6e-7 K, heater mean +3.5e-3 K, heat −4e-11 W, balance 1.28e-8)

### Result: cht-steady 0.15.0, OpenFOAM v2412 (WSL), 8 Dec 2026

`foamtools verify verification/orthotropic_wall_stl --case ...`: adiabatic face −6e-7 K,
both sides of the contact and the cold face exact to the printed digits, contact jump
5.000000 K, heater mean +3.47e-3 K, spreader mean exact, heat −4e-11 W (tolerance
3.1e-5 W), energy-balance mismatch 1.3e-8, settled.

A trimmed copy of this run is in `tests/data/orthotropic_wall_stl_run`.
