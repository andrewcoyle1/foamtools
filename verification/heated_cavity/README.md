# Verification: heated cavity

**Tests:** laminar buoyant fluid regions: the fluid thermophysics, gravity and
`p_rgh`, no-slip walls, fixed-temperature and adiabatic walls on a fluid, and heat
flow measured with `wallHeatFlux` in a fluid region.
**Recipe:** `cht-steady` (0.2.0, first version with fluid regions).
**Answer known from:** a published benchmark, not an exact solution.

## The problem

```
          adiabatic (y+)
       +-----------------+
 hot   |                 |  cold      gravity -y
 T_h   |       air       |  T_c       square, side L
 (x-)  |                 |  (x+)
       +-----------------+
          adiabatic (y-)
```

Natural convection of air in a square cavity at Rayleigh number 1e4, Pr = 0.71.
Reference: G. de Vahl Davis (1983), "Natural convection of air in a square cavity: a
benchmark numerical solution", *Int. J. Numer. Meth. Fluids* 3, 249-264,
doi:10.1002/fld.1650030305. Average Nusselt number on the hot wall **2.243**.
Later, finer solutions agree to 0.1 % (Hortmann et al. 1990: 2.2448).

| Parameter | Value |
|---|---|
| L | 50 mm, one cubic cell deep (0.625 mm), `empty` front and back |
| Air | ideal gas, M 28.96, mu 1.8e-5 Pa·s, Pr 0.71, cp 1007 J/(kg·K), p 1 bar |
| T_mean | 300 K |
| ΔT | 0.8282 K (computed in `analytic.py` to give Ra = 1e4 exactly) |
| Gravity | (0, -9.81, 0) m/s² |

`analytic.py` derives ΔT from Ra, writes `expected.yaml`, and writes `measure.yaml`
with the factor that turns heat flow into Nusselt number:
Nu = Q / (k ΔT D), with k = mu·cp/Pr and D the depth. A test checks `case.yaml`
against `analytic.py`, and another recomputes Ra.

## Differences from the benchmark's model

- The benchmark is Boussinesq; here air is an ideal gas at a fixed reference
  pressure (`incompressiblePerfectGas`: density from temperature only) with constant
  mu and cp. ΔT/T is 0.3 %, so density varies by 0.3 % across the cavity, and the
  non-Boussinesq effect on Nu is of order 0.1 %.
- The benchmark is 2D; here the mesh is one cell deep with `empty` front and back,
  which is how OpenFOAM does 2D.

## Mesh and schemes

80 × 80 uniform cells. Convection of U and h with second-order `linearUpwind` (the
tutorials use first-order `upwind`, whose numerical diffusion would bias Nu).

## Tolerances

Nu **± 0.045** (2 % of 2.243) on both walls, set before running. Uniform 80 × 80
meshes with second-order schemes usually land within 0.5 % of the benchmark at
Ra = 1e4; the benchmark itself is uncertain to about 0.1 %; the ideal-gas model adds
about 0.1 %. 2 % leaves room for those and still catches real errors: a wrong
gravity direction or sign gives Nu ≈ 1 (conduction only), a missing buoyancy term
the same, a wrong conductivity scales Nu directly, and first-order upwind typically
costs a few percent at this mesh. Energy balance (hot-wall inflow against cold-wall
outflow) within 0.5 %, as for every case.

## Status

- [x] Reference values, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run on the Mac: **VERIFIED**

### Result: cht-steady 0.2.0, OpenFOAM v2512, 5 Dec 2026

`foamtools verify verification/heated_cavity --case cases/heated_cavity`:
Nu 2.2482 on both walls, +0.23 % against de Vahl Davis (2.243) and +0.15 % against
Hortmann et al. (2.2448). Energy-balance mismatch 1.8e-5. Run time 17 s.

Nu (hot wall) against iteration, from a run writing every 250 iterations:
1.89 (250), 1.42 (500), 1.74 (1000), 2.28 (1500), 2.31 (1750), 2.25 (2500),
2.2476 (3000), 2.2482 (3500 onwards, unchanged to 5 digits). The approach is not
monotonic, so a run stopped early can look wrong in either direction. All residuals
were below 1e-6 from iteration 3260, but `residualControl` didn't stop the run (see
the recipe's known issues).

A trimmed copy of this run is in `tests/data/heated_cavity_run`, re-checked by pytest.

### The first attempt: `perfectGas`

A pre-release of 0.2.0 used `perfectGas` (density from absolute pressure and
temperature), as the tutorial does. It gave the same Nu (2.24823 at 4000
iterations), but the `p_rgh` solver hit its 1000-iteration cap on 4517 of 4822
steps and the run took 23 minutes instead of 17 s. The buoyancy-driven pressure
differences here are about 1e-3 Pa on 1e5 Pa absolute, which double precision
doesn't resolve well; with gauge pressure the solver needs at most 9 iterations.

### Stopping once settled: cht-steady 0.5.0

`case.yaml` now has `stop_when_settled` (T 1e-4 K, Q 5.9e-8 W, a tenth of the Nu
tolerance over one write interval). Locally (v2412) the watcher stopped the run at 3091
of 5000 iterations: Nu 2.2477 and 2.2479 against 2.2482 fully converged, drift within
0.1 x tolerance, energy-balance mismatch 6.1e-5: VERIFIED. On the Mac the
whole run takes about 17 s, less than the watcher needs (it checks every 10 s and
OpenFOAM re-reads controlDict about 5 s after a change), so there it runs to 5000.

Mac (v2512), 6 Dec 2026, built with 0.5.0: ran to 5000 as expected, Nu 2.24821 and
2.24826, energy-balance mismatch 1.8e-5: **VERIFIED**. Fixture re-recorded from it.
