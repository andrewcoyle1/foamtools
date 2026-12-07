# Verification: transient slab

**Tests:** `run.transient` on solids: chtMultiRegionFoam with the transient
dictionaries (Euler, PIMPLE, `Final` solvers), the adjustable time step (`maxDi`),
function objects every time step, outputs as time-step-weighted means over the
averaging window, the temperature-rate output `dTdt_<region>` and the heat stored in
the energy balance. **Recipe:** `cht-steady` (0.11.0).
**Answer known from:** an exact series solution (`analytic.py`).

## The problem

```
x = 0                                   x = L
| slab: k, rho cp, q''' from t = 0       |
adiabatic                             T = T_c          T = T_c everywhere at t = 0
```

| Parameter | Value |
|---|---|
| Slab | L = 20 mm, 10 mm x 10 mm cross-section, 100 cells, 1D (`empty` sides) |
| Material | k 1 W/(m K), rho 1000 kg/m3, cp 1000 J/(kg K): alpha = 1e-6 m2/s |
| Source | 0.2 W (q''' = 1e5 W/m3); steady rise q'''L^2/(2k) = 20 K |
| Cold face | 323.15 K, also the initial temperature |
| Run | 0 to 200 s, `maxDi` 10 (the tutorial's), averaging window 20-200 s |

The slowest mode's time constant is 4L^2/(pi^2 alpha) = 162 s, so over the window the
slab is still heating: about 44 % of the heat goes into storage on average. Each
quantity is the window mean of a series that `analytic.py` sums to 200 terms (see its
docstring). Q_cold_face + Q_stored = 0.2 W exactly.

Because every expected value is the mean of something still changing, all four are
marked `stationary: false` and `verify`'s drift test (whole window against its first
half, meant for settled results) doesn't apply. The energy balance does: heat in
= heat out + heat stored, to `energy_balance_rel` 0.001.

## Tolerances (fixed before the first run): 0.01 K and 2e-4 W

Estimated from a 1D finite-volume model of the same discretisation (100 cells,
implicit Euler, the step growing by 1.2 per step from 1e-3 s to the diffusion limit
`maxDi` 10, about 0.2 s; the hot-face value is the first cell's, as `zeroGradient`
gives): errors +2.2e-3 K (hot face), +1.6e-3 K (mean), +8.8e-6 W (heat out), -8.8e-6 W
(stored), almost all from the time step (with steps of 0.05 s: -5e-4 K, -3e-5 K). The
model's definition of the diffusion number (alpha dt / dx^2 per face) may differ from
chtMultiRegionFoam's by a factor up to 2, which at most doubles these. Tolerances
leave a margin of about 5 on temperature and 20 on heat: 0.01 K (0.05 % of the rise)
and 2e-4 W (0.1 % of the power).

What this does **not** test: fluids in transient runs (rejected from 0.11.0; see the
recipe README, Transient runs), `start_from` warm starts.

## Results

**VERIFIED, 7 Dec 2026, cht-steady 0.11.0, local v2412 (WSL), first run:**

| Quantity | Expected | Measured | Error | Tolerance |
|---|---|---|---|---|
| T_hot_face | 332.156235 K | 332.156829 K | +5.9e-4 K | 0.01 K |
| T_mean_slab | 329.463229 K | 329.463893 K | +6.6e-4 K | 0.01 K |
| Q_cold_face | 0.112854695 W | 0.112853687 W | −1.0e-6 W | 2e-4 W |
| Q_stored | 0.087145305 W | 0.087146309 W | +1.0e-6 W | 2e-4 W |

Energy balance (in = out + stored) 1.87e-8. 2019 time steps; the step settled at 0.1 s
(chtMultiRegionFoam reported a diffusion number of 0.12 there, so `maxDi` 10 wasn't
what limited it; its Di is defined differently from the model's alpha dt/dx^2). Heat
flows were written every step. Errors are below the model's estimate because the steps
were half as long as assumed. The fixture `tests/data/transient_slab_run` (block means
of the window) reproduces every printed digit. Mac (v2512): run by the user 7 Dec 2026,
not yet read back.
