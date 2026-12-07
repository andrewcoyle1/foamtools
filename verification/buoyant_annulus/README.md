# Verification: buoyant annulus (stl mode, 2D)

**Tests:** heat carried by moving air along curved, snapped walls: buoyant flow in an
annulus between STL surfaces.
**Recipe:** `cht-steady` (0.3.0).
**Answer known from:** published numerical solutions.

## The problem

Laminar natural convection of air between horizontal concentric cylinders, inner hot
and outer cold: Kuehn & Goldstein (1976), *J. Fluid Mech.* 74, 695-719, gap
L = r_o − r_i with L/D_i = 0.8, Pr = 0.7, Ra_L = 1e4 (gap width, inner-outer ΔT).
The result is the equivalent conductivity K_eq = Q / Q_cond, the heat flow over pure
conduction's 2π k ΔT / ln(r_o/r_i).

| Source (via Yuan et al. 2015, Numer. Heat Transfer A, Table 3) | inner | outer |
|---|---|---|
| Kuehn & Goldstein, numerical | 2.010 | 2.005 |
| Yuan et al. | 1.978 | 1.979 |

The two codes differ by 1.6 %. In steady state inner and outer must be equal (the
same heat crosses both), so K&G's own inner/outer gap is their discretisation.
**Reference 1.993** (the mean of the four values).

| Parameter | Value |
|---|---|
| r_i, r_o | 25 mm, 65 mm (L = 40 mm) |
| ΔT | 1.641 K about 300 K (from Ra in `analytic.py`) |
| Air | ideal gas at 1 bar, mu 1.8e-5 Pa·s, Pr 0.7, cp 1007 J/(kg·K) |
| STLs | 360-sided polygons from `analytic.py` |

## Mesh

2D slab, background 0.8 mm (175 × 175 × 1), level 0: 17660 cells across the annulus,
50 across the gap; maximum non-orthogonality 19.8°. 5000 iterations.

## Tolerances

K_eq **± 0.05** (2.5 %), set before running: it covers both published codes (1.978 to
2.010) with about 1 % to spare.

## Status

- [x] Reference values, STLs, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run on the Mac: **VERIFIED**

### Result: cht-steady 0.3.0, OpenFOAM v2512, 6 Dec 2026

`foamtools verify verification/buoyant_annulus --case cases/buoyant_annulus`:
K_eq 1.97931 (inner) and 1.97931 (outer): within 0.07 % of Yuan et al. and 1.5 % below
Kuehn & Goldstein; −0.69 % from the reference midpoint. Inner and outer agree to
2e-6, energy balance 2.1e-6, settled. 70 s; identical on local v2412.

### Result: cht-steady 0.4.0, OpenFOAM v2512, 6 Dec 2026

0.4.0 turned off patch smoothing in 2D, which changes this mesh slightly. Re-run:
K_eq 1.97969 on both walls (0.3.0: 1.97931), energy-balance mismatch 1.9e-6, settled. Identical on Claude's local v2412.

A trimmed copy of the 0.4.0 run is in `tests/data/buoyant_annulus_run`.

### Stopping once settled: cht-steady 0.5.0

`case.yaml` now has `stop_when_settled` (T 1e-3 K, Q 1.1e-6 W = 0.005 in K_eq, a tenth
of the tolerance over one write interval). The slowest problem on the Mac, so the one
where the watcher gets to stop it. Locally (v2412) it stopped at 3821 of 5000
iterations: K_eq 1.9796 (inner) and 1.9801 (outer) against 1.9797 for the full run,
drift within 0.1 x tolerance, energy-balance mismatch 2.6e-4: VERIFIED.

Mac (v2512), 6 Dec 2026, built with 0.5.0: the watcher (checking every 10 s) found
every output settled at iteration 4626 and the solver wrote and stopped at 4628 (it
re-read controlDict within one iteration), 66 s. K_eq 1.97969 (inner) and 1.97972
(outer), against 1.97969 for the full 5000 iterations; drift within 0.1 x tolerance;
energy-balance mismatch 1.5e-5: **VERIFIED**. A first try with a 20 s check interval
missed: the run settled at about 3730, 3 s after a check, and reached 5000 before the
next. Fixture re-recorded from the stopped run.

### Parallel: cht-steady 0.6.0

`case.yaml` now also runs on 4 processes, testing parallel together with the settle
watcher. Mac (v2512), 6 Dec 2026: the watcher stopped it at 4055 of 5000 iterations,
solver 24 s against 66 s serial; K_eq 1.97969 (inner) and 1.97992 (outer); drift within
0.1 x tolerance; energy-balance mismatch 1.2e-4: **VERIFIED**. Fixture re-recorded.
