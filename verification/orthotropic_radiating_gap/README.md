# Verification: orthotropic radiating gap

**Tests:** an orthotropic solid (`k_W_per_mK: [kx, ky, kz]`) coupled to a radiating
fluid: the solid side's `directionalSolidThermo` kappa (n . K . n) on a
`turbulentTemperatureRadCoupledMixed` wall beside the fluid's `qr`, and the
orthotropic solid's heat flows read from the air's side. A circuit board (k 55/55/2)
beside an enclosure's radiating internal air needs exactly this; `orthotropic_wall_stl`
covers only solid-solid contact. **Recipe:** `cht-steady` (0.15.0).
**Answer known from:** an exact solution: `radiating_gap`'s (`analytic.py` reuses it).

## The problem

`radiating_gap` with each wall cut in two along x:

```
x = 0     2.5 mm    5 mm               15 mm    17.5 mm    20 mm
| A out  | A inner  | eps 0.8  air  eps 0.6 | B inner | B out |
400 K (fixed)                                                 300 K (fixed)
```

| Part | k (W/(m K)) along x, y, z |
|---|---|
| A out, B out (hold the fixed temperatures) | 1, isotropic |
| A inner (gap face eps 0.8) | 1, 40, 0.25 |
| B inner (gap face eps 0.6) | 1, 0.1, 25 |

Heat flows along x only (1D: `empty` sides), so only k_x matters and the answer is
`radiating_gap`'s: T1 = 396.297 K, T2 = 303.703 K, Q = 0.07407 W. The outer halves are
there because an orthotropic solid may not own a heat-carrying boundary (wallHeatFlux
rates solids with |k|; the recipe reads their heat flows from the neighbours). Touching
blocks are in perfect contact, so cutting a wall changes nothing.

**Control:** with |k| (40.0 and 25.0) in the inner halves the gap faces would be at
398.030 / 301.999 K, 1.7 K off (`python analytic.py --control`): 35x the tolerance.

## Tolerances: radiating_gap's, 0.05 K and 1e-4 W

Unchanged from `radiating_gap` (its README gives the reasons): the profiles are linear
in every layer, the walls' extra interface is exact, and the radiative part is exact
for parallel plates up to fvDOM's ray tolerance.

What this does **not** test: an orthotropic solid whose k varies across the coupled
wall's face (3D), open faces, stl mode (orthotropic_wall_stl covers stl contact).

## Results

**VERIFIED, 8 Dec 2026, cht-steady 0.15.0, local v2412 (WSL), first run:**

| Quantity | Expected | Measured | Error | Tolerance |
|---|---|---|---|---|
| T_interface_A | 396.296662 K | 396.296648 K | −1.4e-5 K | 0.05 K |
| T_interface_B | 303.703338 K | 303.703352 K | +1.4e-5 K | 0.05 K |
| T_mean_air | 350 K | 349.999999 K | −1.0e-6 K | 0.05 K |
| Q_in | 0.0740667653 W | 0.0740670326 W | +2.7e-7 W | 1e-4 W |
| Q_out | 0.0740667653 W | 0.0740670301 W | +2.6e-7 W | 1e-4 W |
| Q_into_air | 0.0740667653 W | 0.0740670325 W | +2.7e-7 W | 1e-4 W |
| Q_radiation | 0.0478015606 W | 0.0478018356 W | +2.8e-7 W | 1e-4 W |

Energy balance 3.4e-8; drift 0 over the last 500 iterations (4000 iterations, 4 s).
The same digits as `radiating_gap` (isotropic walls). The ray solves stall at a
normalised residual with 5 iterations each, as in `radiating_gap`'s own run; the
answer is exact all the same. Fixture: `tests/data/orthotropic_radiating_gap_run`.
**Mac (v2512), 9 Dec 2026, 0.15.0: VERIFIED, identical to the WSL run in every printed digit.**
