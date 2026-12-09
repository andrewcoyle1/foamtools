# Verification: convective faces

**Tests:** heat transfer coefficients (cht-steady 0.22.0), Flow Simulation's outer wall
with a heat transfer coefficient (Flow Simulation help, "Specify Wall Conditions":
Q = h (T_f − T_w) A, installed help `UG_HTML/main/t/ct.html`; "Specify Wall
Parameters", `UG_HTML/main/t/3z.html`): a `convective` stl domain face on a fluid (the
air, `kappaMethod fluidThermo`) and on a solid (`solidThermo`), and a solid's face group
with `h_W_per_m2K` and `T_ambient_K`, whose faces then lose heat to the outside fluid
and touch nothing in the model (adiabatic on the other side). That each face loses
q = h (T − T_a), that the group's heat leaves the model (and is counted in the energy
balance), and that its neighbour sees an adiabatic face. **Recipe:** `cht-steady`
(0.22.0). **Answer known from:** an exact solution (`analytic.py`).

## The problem

A 2D case in stl mode (one 0.1 mm cell deep in z, `empty`), 10 mm across, 3 mm high,
gravity −y:

```
y = 3 mm  +--------------------------------------+  top: h 100 to 310 K (cap)
          |  cap      k 5, 0.5 mW                 |
y = 2 mm  +-- slab's group `cooled`: h 30 to 300 K (slab side), adiabatic (cap side)
          |  slab     k 10, 1 mW                  |
y = 1 mm  +--------------------------------------+
          |  air      (still, warmer above)       |
y = 0     +--------------------------------------+  bottom: h 50 to 300 K (air)
          x = 0                               10 mm
```

The ends are adiabatic, so every layer is 1D. The slab's STL holds named solids
`cooled` (its top) and `rest`. The cap's heat (500 W/m²) can only leave through the top:
its face sits at 310 + 500/100 = 315 K. The slab's (1000 W/m²) splits between `cooled`
(637.3 W/m², face 321.245 K) and the air below (362.7 W/m², bottom face 307.253 K); the
air conducts it (k = μ c_p / Pr = 0.025894 W/(m K)) and, being warmer above, stays still.

## Tolerances (set in analytic.py before the first run)

- **0.01 K**: the slab's and cap's profiles are parabolas, solved exactly at cell
  centres, but a boundary face lies half a cell from its centre, so their cell values sit
  g dx²/8k off (1.25e-4 K and 1.25e-4 K); maxima are taken at the hottest cell centre.
- **1e-6 W** (1e-3 of the slab's power) for every heat flow.

## Control

The same case with the slab's `cooled` group plain (`cooled: {}`: coupled to the cap),
run in WSL: the cap's mean 321.43 K, **6.39 K high (639 x the tolerance)**, with 0.63 mW
(633 x) from the slab into the cap and 1.13 mW out of the top.

## Run

```
foamtools build verification/convective_faces/case.yaml
foamtools push cases\convective_faces
foamtools run cases\convective_faces --watch
foamtools pull cases\convective_faces
foamtools verify verification/convective_faces --case cases/convective_faces
```

3000 cells, 12000 iterations: about 21 s.

## Result

**9 Dec 2026, cht-steady 0.22.0, local v2412 (WSL): VERIFIED.**

| quantity | expected | measured | error | tolerance |
|---|---|---|---|---|
| T_mean_slab | 321.259942 K | 321.260108 K | +1.66e-4 K | 0.01 K |
| T_max_slab | 321.265043 K | 321.265168 K | +1.25e-4 K | 0.01 K |
| T_mean_cap | 315.033333 K | 315.0335 K | +1.67e-4 K | 0.01 K |
| T_max_cap | 315.049875 K | 315.05 K | +1.25e-4 K | 0.01 K |
| T_mean_air | 314.255815 K | 314.255815 K | −4e-7 K | 0.01 K |
| T_cooled | 321.244741 K | 321.244741 K | −2e-7 K | 0.01 K |
| T_bottom | 307.253155 K | 307.253155 K | −3e-7 K | 0.01 K |
| T_top | 315 K | 315 K | 0 | 0.01 K |
| Q_up | 6.37342e-4 W | 6.37342e-4 W | −1e-13 W | 1e-6 W |
| Q_down | 3.62658e-4 W | 3.62658e-4 W | +1e-13 W | 1e-6 W |
| Q_bottom | 3.62658e-4 W | 3.62658e-4 W | +1e-13 W | 1e-6 W |
| Q_top | 5e-4 W | 5e-4 W | 0 | 1e-6 W |
| Q_cap_slab | 0 | 0 | 0 | 1e-6 W |

Energy balance mismatch 0 (limit 1e-3). The temperature errors are the predicted
half-cell offsets. Fixture: `tests/data/convective_faces_run`.

Mac (v2512): not yet run; the commands above.

## Keywords

`externalWallHeatFluxTemperature` with `mode coefficient`, `h`, `Ta`: v2412 tutorials
`heatTransfer/chtMultiRegionFoam/windshieldCondensation/0.orig/windshield/T` and
`reverseBurner/0.orig/solid/T` (`kappaMethod solidThermo`); `kappaMethod fluidThermo`
with mode coefficient: the Usage example in v2412's
`externalWallHeatFluxTemperatureFvPatchScalarField.H` (no tutorial uses it on a fluid).
Not checked against v2512 (no Mac tonight).
