# Verification: composite wall (stl mode, two touching STL solids)

**Tests:** contact resistance between two STL solids that share a face; a case with
solids only (no fluid region, so snappyHexMesh seeds only the solids); a volumetric
heat source in an STL solid; domain-face conditions on STL solids.
**Recipe:** `cht-steady` (0.4.0).
**Answer known from:** an exact solution, the same one as `composite_wall`
(`analytic.py` imports it; a test checks the values match).

## The problem

`composite_wall` rebuilt from two STL boxes: a silicon heater (10 mm, k 150, heat
source 0.0125 W) against an aluminium spreader (20 mm, k 167), with a contact
resistance of 1e-4 m²K/W between them. The heater's far end is adiabatic; the
spreader's far end is held at 323.15 K. The cross-section is one 0.5 mm cell.

Both STLs overhang the domain by 2 mm on the sides, so the solids fill the slab, and
they share the plane x = 10 mm exactly: that coincident face is what this problem tests.

| Exact | Value |
|---|---|
| Adiabatic face | 335.8047 K |
| Heater side of the contact | 334.1380 K |
| Spreader side of the contact | 329.1380 K |
| Jump across the contact | 5.000 K |
| Heat through the contact and out of the cold face | 0.0125 W |

## Mesh

Background 60 × 1 × 1 (0.5 mm), level 0. splitMeshRegions gives 20 heater cells and
40 spreader cells, joined by `heater_to_spreader` / `spreader_to_heater`.
2000 iterations.

## Tolerances

Temperatures **0.01 K**, heat flow **1 %**, set before running. The temperature is
quadratic in the heater and linear in the spreader, so face values are exact on this
mesh; the heater's cell-centred mean is off by about 1.4 mK (midpoint rule).

## What this found

The first local run failed checkMesh and lost 3.2 % of the heater's volume. Patch
smoothing (`nSmoothPatch 3`) moved points out of the one-cell slab beside the
coincident STL surfaces. 3D cases were exact with or without smoothing, so cht-steady
0.4.0 turns it off in 2D only. That changed the meshes of the other 2D stl cases,
which were re-run locally: all still verify, most a little closer to exact.

## Status

- [x] Exact solution, STLs, `expected.yaml`, `case.yaml`, `measure.yaml`
- [x] Run on the Mac: **VERIFIED**

### Result: cht-steady 0.4.0, OpenFOAM v2512, 6 Dec 2026

`foamtools verify verification/composite_wall_stl --case cases/composite_wall_stl`:
every face temperature exact to the printed digits, contact jump 5.000000 K, heat
flow error −1e-10 W, energy-balance mismatch 8.0e-9, settled. Region volumes exact.
Identical on Claude's local v2412, where it was developed.

A trimmed copy of this run is in `tests/data/composite_wall_stl_run`.
