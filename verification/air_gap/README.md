# Verification: air gap

**Tests:** heat crossing solid-to-air and air-to-solid coupled walls
(`turbulentTemperatureRadCoupledMixed`, `kappaMethod solidThermo` on the solid side
and `fluidThermo` on the air side); `wallHeatFlux` on coupled patches of a fluid
region; the energy balance across three regions; a library material (`air`).
**Recipe:** `cht-steady` (0.2.0).
**Answer known from:** an exact 1D solution (`analytic.py`).

## The problem

```
x = 0        4 mm             14 mm         20 mm
| wall A      |   still air    |   wall B    | convection: h, T_inf
T_hot fixed
```

| Parameter | Value |
|---|---|
| Wall A | 4 mm, k 0.02 W/(m·K) |
| Air gap | 10 mm, library air: mu 2.0e-5 Pa·s, cp 1007 J/(kg·K), Pr 0.71, so k = 0.02837 W/(m·K) |
| Wall B | 6 mm, k 0.05 W/(m·K) |
| Outer faces | wall A at 340 K; wall B convective, h 20 W/(m²·K), T_inf 300 K |
| Gravity | **off**, so the air conducts and cannot convect |
| Cross-section | 10 mm × 10 mm, one cell, `empty` sides |

The resistances add in series: q = 55.4 W/m², and the temperature drops are 11.1 K
through wall A, 19.5 K across the air, 6.6 K through wall B and 2.8 K to ambient.
The walls are deliberately poor conductors, close to the air: with a metal wall
almost all the drop would sit in the air, the interface temperatures would be pinned
to the outer temperatures, and a coupling that used the wrong conductivity on the
air side would go unnoticed. Here each interface temperature is set by the ratio of
the conductances on its two sides.

What this does **not** test: heat carried by moving air across a coupled wall. That
needs a buoyant conjugate benchmark (Kaminski & Prakash 1986 is the standard one);
it comes next.

## Mesh

8, 40 and 12 cells through wall A, the air and wall B; one cell across.
12000 iterations (see the first attempt below for why so many).

## Tolerances

Temperatures **0.01 K**, heat flows **5e-6 W** (0.1 % of 5.5e-3 W). Every profile
is linear, which second-order finite volumes and the coupled condition reproduce
exactly, so any error is iteration convergence. Set before running.

## Status

- [x] Exact solution, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run on the Mac: **VERIFIED**

### Result: cht-steady 0.2.0, OpenFOAM v2512, 5 Dec 2026

`foamtools verify verification/air_gap --case cases/air_gap`: every quantity passes.
Temperatures within 0.0005 K, heat flows within 0.01 %, energy-balance mismatch
7.4e-5. The heat flows were unchanged to six figures from iteration 9000, so the
small remaining offset (air in 5.53589 mW, air out 5.53630 mW) is not convergence;
it is far inside tolerance. Run time under 3 s.

A trimmed copy of this run is in `tests/data/air_gap_run`, re-checked by pytest.

### The first attempt: 3000 iterations, not converged

At 3000 iterations every temperature was about 0.03 K high and the air gave out
0.6 % more heat than it took in, so verify failed (energy balance 6.6e-3 against
1e-3). The heat flows were still closing in: the gap between them shrank by about
64 % every 500 iterations, and extrapolating each series to its limit gave 5.5361 mW,
the exact value, for both. The residuals were already about 1e-5.

The cause: the fluid energy equation is under-relaxed (factor 0.7, from the
tutorial, needed when the air moves). In air that only conducts, that relaxation
acts like a slow pseudo-time-step, and the smooth error across the whole stack
decays very slowly. The coupling itself was right; the run was too short.
Lesson for real cases: still air in narrow gaps converges slowly, small residuals
don't prove convergence, and the energy balance is the check that catches it.

### Stopping once settled: cht-steady 0.5.0

`case.yaml` now has `stop_when_settled` (T 1e-3 K, Q 5e-7 W, a tenth of the tolerances
over one write interval). This is the creeping case, the test that settling doesn't stop
a run still moving: from a full local run, every watched output settles at iteration
5657 of 12000, by which point each had reached its final value to all printed digits.
The run is too short on either machine for the watcher to stop it before the end.

Mac (v2512), 6 Dec 2026, built with 0.5.0: 12000 iterations in 4 s, results identical
to the 0.2.0 run, energy-balance mismatch 7.4e-5: **VERIFIED**. Fixture re-recorded.
