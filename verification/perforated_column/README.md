# Verification: perforated column

**Tests:** `perforated_plate` on an open face (Flow Simulation's Perforated Plate on an
Environment Pressure opening): a porous baffle (`createBaffles`, p_rgh
`porousBafflePressure`) one cell inside the face. **Recipe:** `cht-steady` (0.25.0). **Answer known from:**
the momentum balance (exact).

## The problem

A 1D column of air (1 mm × 1 mm × 1 m, 200 cells along; the four sides empty), air blown
in at U = 2 m/s and 310 K, out through an open face at ambient pressure (310 K, so no heat
flows), no gravity. The outlet carries a perforated plate of loss coefficient ζ = 2.5
(Flow Simulation's Complex holes), a baffle 5 mm (one cell) inside it. The velocity is U
everywhere (continuity in 1D) and only the plate drops the pressure:

    dp = ζ ρ U²/2 = 5.6179 Pa

## Tolerances (fixed before the first run)

1e-4 of each value (dp 5.6e-4 Pa, m 1e-4 of the inlet's): the answer is exact up to the
linear solvers (tolerance 1e-10 here, residual 1e-8).

## Run

```
foamtools build verification/perforated_column/case.yaml
foamtools push cases\perforated_column
foamtools run cases\perforated_column --watch
foamtools pull cases\perforated_column
foamtools verify verification/perforated_column --case cases/perforated_column
```

## Result

First run (WSL, v2412, 10 Dec 2026), the plate as one cell layer of explicit porosity
(fvOptions `explicitPorositySource`, f = ζ/t along the column): **NOT VERIFIED**, dp 4.3766
Pa (−22 %). The face fluxes were right (m exact), but the cell-centred velocity in and
before the plate cell swung by up to 8 % (1.84 to 2.22 m/s: the flux interpolation across a
jump in the resistance), so the resistance (quadratic in the cell velocity) and the momentum
leaving through the outlet came out wrong. Hence the baffle: its jump enters the face flux
itself.

Second run (WSL, v2412, 10 Dec 2026), a porous baffle: **VERIFIED**.

| quantity | expected | measured | error | tolerance |
|---|---|---|---|---|
| m (kg/s) | 2.24715316e-06 | 2.24715115e-06 | −2.0e-12 | 2.25e-10 |
| dp (Pa) | 5.61788291 | 5.61787787 | −5.0e-06 | 5.6e-04 |

Energy balance 1.2e-9. createBaffles warns "Setting field on boundary faces to zero": the
new cyclic faces' values, which a cyclic patch works out itself.
