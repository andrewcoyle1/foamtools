# Verification: reradiating walls

**Tests:** adiabatic walls of a radiating fluid (`wall` with no `T_K`, with
`emissivity`): they absorb radiation and must give it all back, here by conduction into
the air, so their net heat is zero. Also fixed-temperature fluid walls exchanging
radiation in 2D, and the energy balance. **Recipe:** `cht-steady` (0.13.0).
**Answer known from:** adiabaticity and symmetry (`analytic.py`), exact.

## The problem

```
            top: adiabatic, eps 0.5
        +---------------------+
  400 K |                     | 300 K
eps 0.8 |   still air, 20 mm  | eps 0.8
        +---------------------+
            bottom: adiabatic, eps 0.5
```

| Parameter | Value |
|---|---|
| Cavity | 20 mm x 20 mm, 2D (1 mm deep, `empty` sides), 40 x 40 cells |
| Air | library air (k = mu cp / Pr = 0.02837 W/(m K)), gravity off: it can't move |
| Walls | hot 400 K and cold 300 K, emissivity 0.8; top and bottom adiabatic, 0.5 |
| Radiation | fvDOM, transparent air, 12 rays (2D: 4 nPhi) |

Known exactly:
- **Q_top = Q_bottom = 0.** An adiabatic wall passes no net heat. What it absorbs by
  radiation (the hot wall shines on it) leaves again by conduction into the air.
- **T_top = T_bottom.** With gravity off the problem is symmetric about mid-height, and
  fvDOM's 2D ray set (directions at 15°, 45°, ... from the x axis) is symmetric too.

The heat through the hot wall has no closed form here (the adiabatic walls aren't
isothermal). For scale: conduction alone 2.84 mW, black-plate radiation alone 19.8 mW;
expected about 10 mW.

**What it catches:** up to 0.12.2 an adiabatic fluid wall had `zeroGradient` T, so it
absorbed radiation and kept it: the wall's net heat was the radiation it absorbed (an
enclosure's adiabatic mounting wall took 0.18 W of 25 W). From 0.13.0 it is
`externalWallHeatFluxTemperature` in `flux` mode with q = 0 and `qr qr`: the wall's
temperature gradient carries qr back into the air.

## Tolerances (fixed before the first run): 1e-5 W and 0.01 K

- **Q_top, Q_bottom: 1e-5 W, about 0.1 % of the heat through the hot wall.** By
  construction the boundary condition sets κ ∂T/∂n = qr on each face (v2412 source:
  refGrad = (q + qr)/κ, no relaxation by default), and `wallHeatFlux` reports
  conduction − qr from the same qr field. The residue is the steady iteration's,
  about the same relative size as radiating_gap's errors (2.8e-7 W of 0.074 W). The
  0.12.2 behaviour would read milliwatts.
- **T_top − T_bottom: 0.01 K.** Symmetric problem, symmetric mesh and rays; only
  iteration round-off separates them.
- Energy balance: 1e-3 (`run.convergence.energy_balance_rel`), as radiating_gap.

## Results

**VERIFIED 7 Dec 2026** (cht-steady 0.13.0, local v2412, WSL): settled at iteration
4002 (10 s).

| Quantity | Measured | Tolerance |
|---|---|---|
| Q_top | −1.4e-20 W | 1e-5 W |
| Q_bottom | −1.6e-20 W | 1e-5 W |
| T_top − T_bottom | 0 K | 0.01 K |
| Energy balance | 9.8e-7 (in = out = 0.0133846 W) | 1e-3 |

**The same case with 0.12.2's walls** (top and bottom `zeroGradient`, swapped into a
scratch copy): Q_top and Q_bottom −4.74e-4 W each, **47x the tolerance: FAIL**. Each
adiabatic wall absorbed 3.5 % of the heat crossing the cavity and kept it.

**Found on the way: frozen rays.** The first 0.13.0 run passed Q_top and Q_bottom
(4e-20 W) but its balance was 2.6e-3 against 1e-3: with the tutorial's ray tolerance
1e-4 almost every ray solve near the end did "No Iterations 0" at a normalised residual
of 9.4e-5, unconverged, and the radiation leaving the four walls summed to 35 µW, not
zero. With the tolerance at residual x 1e-2 (here 1e-10) the balance is 9.8e-7.

**0.13.2** (adiabatic walls damp qr, `qrRelaxation 0.002`; local v2412): VERIFIED, Q_top
and Q_bottom −2.2e-12 W, T_top − T_bottom 0, balance 3.0e-8; settled at iteration 7736
(16 s), against 3949 undamped: the walls catch up with fvDOM's qr over ~500 iterations.

Mac (v2512): not yet run.
