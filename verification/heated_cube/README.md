# Verification: heated cube (stl mode, 3D, sharp edges)

**Tests:** 3D stl meshing: surface refinement (level 1), feature-edge extraction and
explicit feature snapping on a sharp-edged STL solid whose faces cut through the
background cells; meshed volume as an output; energy conservation through a 3D
snapped solid-air interface.
**Recipe:** `cht-steady` (0.3.0).
**Answer known from:** exact geometry and energy conservation (`analytic.py`). There
is no closed-form temperature field for a cube in a box, so temperatures aren't
checked.

## The problem

A 20 mm cube generating 0.1 W, offset by a fraction of a cell on every axis so no face
lies on a background grid line, in still air inside a 60 mm box whose walls are held
at 300 K; gravity off.

| Exact | Value |
|---|---|
| Cube volume | 8.000e-06 m³ |
| Air volume | 2.080e-04 m³ |
| Heat out through the walls | 0.1 W |

## Mesh

Background 2 mm (30³), level 1 on the cube, feature edges from surfaceFeatureExtract
(included angle 150°). 5256 cube cells and 32244 air cells; maximum
non-orthogonality 31° (cube) and 36° (air). 3000 iterations.

## Tolerances

Volumes **0.1 %** of the cube volume (8e-9 m³), heat **1 %**, set before running. A
trial without feature snapping rounded the cube's edges and lost 0.53 % of its
volume, so the volume tolerance is what checks edge capture.

## Status

- [x] Exact values, STL, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run on the Mac: **VERIFIED**

### Result: cht-steady 0.3.0, OpenFOAM v2512, 6 Dec 2026

`foamtools verify verification/heated_cube --case cases/heated_cube`: cube volume
8.0000003e-06 m³ (4e-8 relative), air volume exact to the printed digits, heat out
0.0999964 W (−0.004 %), energy balance 3.6e-5, settled. 61 s on the Mac, 115 s on
Claude's local v2412, identical numbers. Cube 313.68 K at its hottest.

A trimmed copy of this run (with the checkMesh logs) is in `tests/data/heated_cube_run`.

### Parallel: cht-steady 0.6.0

`case.yaml` now runs on 4 processes (`run.parallel`). Mac (v2512), 6 Dec 2026: solver
22 s against 61 s serial (2.8x); volumes exact, heat out −0.0036 % (serial −0.004 %),
energy-balance mismatch 3.6e-5: **VERIFIED**. Fixture re-recorded from it. (Locally on
v2412, 4 processes: 69 s against 115 s serial, same results.)
