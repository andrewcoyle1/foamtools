# Verification: radiating gap

**Tests:** radiation in a fluid region (`physics.radiation.model: fvDOM`): fvDOM in
transparent air, per-patch grey emissivities from the solids (`regions.<solid>.
emissivity`), the radiative flux carried across coupled walls (`qr` on the fluid
side, `qrNbr` on the solid side), `wallHeatFlux` on fluid walls including radiation,
and the energy balance with radiation. **Recipe:** `cht-steady` (0.12.0).
**Answer known from:** an exact solution (`analytic.py`).

## The problem

```
x = 0      5 mm               15 mm      20 mm
| wall A    | eps 0.8  air  eps 0.6 |  wall B |
400 K (fixed)                           300 K (fixed)
```

| Parameter | Value |
|---|---|
| Walls | 5 mm each, k 1 W/(m K) |
| Gap | 10 mm of still air (gravity off), library air: k = mu cp / Pr = 0.02837 W/(m K) |
| Emissivities | A's gap face 0.8, B's gap face 0.6 |
| 1D | 10 mm x 10 mm cross-section, `empty` sides; cells 10 / 40 / 10 |

The gap faces are two infinite grey diffuse parallel plates, so the radiative flux is
exactly sigma (T1^4 - T2^4)/(1/eps_a + 1/eps_b - 1); the air conducts in parallel
and doesn't absorb, so its profile stays linear. With the walls in series this gives
two equations in the face temperatures, solved in `analytic.py`: T1 = 396.297 K,
T2 = 303.703 K, q = 740.7 W/m2, of which radiation is 65 % (478.0 W/m2).

## Tolerances (fixed before the first run): 0.05 K and 1e-4 W

- Conduction in the walls and air: linear profiles, exact on any mesh.
- Radiation, angular discretisation: between two parallel diffuse plates the
  intensity is uniform over each hemisphere, so the flux is exact if the ray weights
  integrate cos(theta) over each solid angle exactly, which fvDOM's do (each ray's
  `dAve` is that integral). In 1D the mesh has no other effect. Expected error from
  the fvDOM iteration (tolerance 1e-3 on the rays, solved every 10 iterations) and
  the steady iteration: well under 0.1 % of q.
- So 1e-4 W (0.14 % of Q = 0.0741 W) on heat flows and 0.05 K on temperatures (a
  0.14 % error in q moves T1 by 0.005 K: the temperature tolerance is the looser one,
  kept at a size that would still catch a wrong emissivity, which moves T1 by ~0.5 K).

What this does **not** test: open boundaries radiating to the surroundings, view
factors other than parallel plates (ray effects), 3D, stl mode.

## Results

**VERIFIED, 7 Dec 2026, cht-steady 0.12.0, local v2412 (WSL), first run:**

| Quantity | Expected | Measured | Error | Tolerance |
|---|---|---|---|---|
| T_interface_A | 396.296662 K | 396.296648 K | −1.4e-5 K | 0.05 K |
| T_interface_B | 303.703338 K | 303.703352 K | +1.4e-5 K | 0.05 K |
| T_mean_air | 350 K | 349.999999 K | −1.0e-6 K | 0.05 K |
| Q_in | 0.0740667653 W | 0.0740670326 W | +2.7e-7 W | 1e-4 W |
| Q_out | 0.0740667653 W | 0.0740670300 W | +2.6e-7 W | 1e-4 W |
| Q_into_air | 0.0740667653 W | 0.0740670325 W | +2.7e-7 W | 1e-4 W |
| Q_radiation | 0.0478015606 W | 0.0478018356 W | +2.8e-7 W | 1e-4 W |

Energy balance 3.5e-8; drift 0 over the last 500 iterations (4000 iterations, 3 s).
The heat flow is 3.6e-4 % high, nearly all of it in the radiative part, as expected
from fvDOM's ray tolerance. `Q_into_air` (wallHeatFlux on the air's side of A's face)
matches `Q_in` to 1e-10 W, so wallHeatFlux on a fluid wall includes the radiative
flux qr. The fixture `tests/data/radiating_gap_run` reproduces every printed digit.
Mac (v2512): pushed by the user 7 Dec 2026, not yet read back.
